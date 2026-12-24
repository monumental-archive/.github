"""Table tests for audit:mutants' TypeScript leg (#1358).

The leg (`belt mutants-typescript`) is called in process in a planted
git tree, with StrykerJS as a stub at `node_modules/.bin/stryker`,
where the leg runs the repository's own copy. No row runs StrykerJS:
the first real run is the audit job's. The report the stub writes has
the shape of StrykerJS 10.1.1's real output (mutation-testing-report-
schema 1.0: per mutant `mutatorName`, `replacement`, `status`,
`statusReason`, `coveredBy`, `location`, and the report's
`testFiles`), and one row judges a real report itself, recorded in
`testdata/stryker-10.1.1-report.json` (`testdata/SOURCE.md` gives its
recipe, #2638).

The stub logs its arguments, may change a tracked file (as an
interrupted in-place run would leave it), copies the planted report to
`reports/mutation/mutation.json` and exits with the planted status.
Every row asserts the exact output, so a row cannot pass by stopping
somewhere else.
"""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import findings, launcher, mutants_typescript
from belt.skipped import Skip
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:mutants"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


LABEL = "audit:mutants: typescript"
MARK = "// Stryker disable next-line <Mutator>: <reason>"
RED_TAIL = (
    f"{LABEL}: red — delete code a survivor proves redundant, kill each"
    " survivor with an assertion, add a test for each mutant no test"
    " reaches, or record an equivalent mutant at its"
    f" site: {MARK}"
)


STRYKER_STUB = """#!/usr/bin/env bash
printf 'stryker %s\\n' "$*" >> "${PLANT_LOG}"
[[ -z ${PLANT_DIRTY:-} ]] || printf 'mutated\\n' >> "${PLANT_DIRTY}"
[[ -z ${PLANT_OUTPUT:-} ]] || printf '%s\\n' "${PLANT_OUTPUT}"
[[ -z ${PLANT_ERROR:-} ]] || printf '%s\\n' "${PLANT_ERROR}" >&2
[[ -z ${PLANT_UNTREE:-} ]] || rm -rf .git
if [[ -n ${PLANT_EMPTY:-} ]]; then
  mkdir -p reports/mutation
  : > reports/mutation/mutation.json
fi
if [[ -s ${PLANT_REPORT} ]]; then
  mkdir -p reports/mutation
  cp "${PLANT_REPORT}" reports/mutation/mutation.json
fi
exit "${PLANT_STATUS:-0}"
"""

CONFIG: dict[str, object] = {
    "testRunner": "vitest",
    "plugins": ["@stryker-mutator/vitest-runner"],
    "mutate": ["src/**/*.ts"],
}
SOURCE = "export const add = (a: number, b: number): number => a + b;\n"
CALL = (
    "stryker run stryker.config.json --inPlace --mutate src/add.ts"
    " --reporters json,progress-append-only"
)
# The share line every run of the planted one-file tree prints first.
SHARED = f"{LABEL}: shard 1/1: 1 of 1 files"
# The line under a survivor whose report names no test that ran.
NONE_RAN = "    tests ran: none recorded"
# StrykerJS 10.1.1's own report over a recorded project
# (tests/testdata/SOURCE.md): 8 mutants, two of them survivors.
RECORDED = Path(__file__).parents[1] / "testdata" / "stryker-10.1.1-report.json"


def mutant(
    status: str,
    line: int,
    *,
    mutator: str = "ArithmeticOperator",
    replacement: str = "a - b",
    reason: str | None = None,
) -> dict[str, object]:
    """Spell one mutant as StrykerJS 10.1.1's JSON report does.

    Returns:
        The mutant object.

    """
    found: dict[str, object] = {
        "id": str(line),
        "mutatorName": mutator,
        "replacement": replacement,
        "status": status,
        "static": False,
        "coveredBy": [],
        "location": {
            "start": {"line": line, "column": 54},
            "end": {"line": line, "column": 59},
        },
    }
    if reason is not None:
        found["statusReason"] = reason
    return found


def report(*mutants: dict[str, object]) -> dict[str, object]:
    """Wrap mutants in a report of one file, `src/add.ts`.

    Returns:
        The report object.

    """
    return {
        "schemaVersion": "1.0",
        "thresholds": {"high": 80, "low": 60, "break": None},
        "files": {
            "src/add.ts": {
                "language": "typescript",
                "source": SOURCE,
                "mutants": list(mutants),
            }
        },
    }


KILLED = (mutant("Killed", 1), mutant("Timeout", 2, mutator="BlockStatement"))


class Done(NamedTuple):
    """One run of the leg: its status and what it printed."""

    returncode: int
    stdout: str
    stderr: str


class Planted:
    """A planted tree and a stub StrykerJS; the rows are in the classes below."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        *,
        env: support.Env,
    ) -> None:
        """Plant a git tree, the stub and its answers, and work in it."""
        self.make_env = env
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.log = self.tmp / "log"
        self.log.touch()
        self.planted = self.tmp / "report.json"
        self.planted.touch()
        self.summary = self.tmp / "summary"
        for name, value in {
            "PLANT_LOG": str(self.log),
            "PLANT_REPORT": str(self.planted),
            "MUTANTS_SUMMARY_DIR": str(self.summary),
            "CI": "true",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)
        self.git("init", "-q")
        self.track(".gitignore", "node_modules/\nreports/\n")
        self.track("src/add.ts", SOURCE)

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.make_env(), check=True)

    def track(self, path: str, text: str) -> None:
        """Write a file into the planted tree and track it."""
        target = self.tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git("add", "-f", path)

    def install(self) -> None:
        """Put the stub where the repository's StrykerJS would be."""
        stub = self.tree / "node_modules" / ".bin" / "stryker"
        stub.parent.mkdir(parents=True)
        stub.write_text(STRYKER_STUB)
        stub.chmod(0o755)

    def plant(self, *mutants: dict[str, object], config: object = None) -> None:
        """Adopt, install the stub, commit, and plant the report."""
        self.track("stryker.config.json", json.dumps(config or CONFIG))
        self.install()
        self.git("commit", "-q", "-m", "plant")
        self.planted.write_text(json.dumps(report(*mutants)))

    def run_leg(self, *argv: str, **env: str) -> tuple[Done, list[str]]:
        """Run the leg in the planted tree, in this process.

        Returns:
            Its status and output, and the stub's call log.

        """
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        status = launcher.ended(lambda: mutants_typescript.main([*argv]))
        out, err = self.capfd.readouterr()
        return Done(status, out, err), self.log.read_text().splitlines()

    def counts(self) -> str:
        """Read the counts the leg wrote for the totals job.

        Returns:
            typescript.tsv's text.

        """
        return (self.summary / "typescript.tsv").read_text()


@pytest.fixture
def planted_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, capfd, env=env)


def test_no_config_skips_clean_by_name(
    planted_state: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """No stryker.config.json: exit 0, named, nothing called, skipped counted."""
    out = flushed()
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    line = f"{LABEL}: no stryker.config.json tracked, skipped\n"
    assert (out.at, out.getvalue()) == ([line], line)
    assert not done.stderr
    assert log == []
    assert planted_state.counts() == "1/1\tskipped\n"


def test_the_adopting_config_or_the_skip(planted_state: Planted) -> None:
    """The first step (#2895): the tracked config, or its skip."""
    assert mutants_typescript.adoption() == Skip("no stryker.config.json tracked")
    planted_state.track("stryker.config.json", "{}")
    assert mutants_typescript.adoption() == "stryker.config.json"


def test_a_stray_config_alone_is_refused_by_the_first_step(
    planted_state: Planted,
) -> None:
    """Another StrykerJS config and no `stryker.config.json`: each refused (#2895)."""
    planted_state.track("stryker.conf.js", "")
    planted_state.track(".stryker.conf.json", "{}")
    with pytest.RaisesGroup(stray(".stryker.conf.json"), stray("stryker.conf.js")):
        mutants_typescript.adoption()


def stray(item: str) -> pytest.RaisesExc[findings.RefusedError]:
    """Expect one stray config's refusal: its words, the leg's subject.

    Returns:
        The matcher.

    """
    said = (
        f"a StrykerJS config the leg cannot read: {item}",
        ("the leg reads stryker.config.json only; move the config there",),
        "typescript",
    )
    return pytest.RaisesExc(
        findings.RefusedError,
        check=lambda refused: (str(refused), refused.detail, refused.subject) == said,
    )


def test_an_untracked_config_is_not_adoption(planted_state: Planted) -> None:
    """A config on disk that git does not track adopts nothing."""
    (planted_state.tree / "stryker.config.json").write_text(json.dumps(CONFIG))
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    assert "skipped" in done.stdout
    assert log == []


def test_a_config_in_another_form_is_red_never_skipped(planted_state: Planted) -> None:
    """A tracked stryker.config.mjs is adoption the leg cannot read: red."""
    planted_state.track("stryker.config.mjs", "export default {};\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        f"{LABEL}: a StrykerJS config the leg cannot read: stryker.config.mjs",
        "  the leg reads stryker.config.json only; move the config there",
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_a_workstation_is_refused_by_name(planted_state: Planted) -> None:
    """No CI: adopted, the leg refuses before anything runs."""
    planted_state.plant(*KILLED)
    planted_state.monkeypatch.delenv("CI")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: CI is unset — mutants run in place with the tree's own"
            " environment,"
        ),
        ("  so this leg runs on a runner only (repo-mutants.yml), never a workstation"),
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_stryker_missing_is_red_by_name(planted_state: Planted) -> None:
    """Adopted with no StrykerJS installed: red, naming what to add."""
    planted_state.track("stryker.config.json", json.dumps(CONFIG))
    planted_state.git("commit", "-q", "-m", "plant")
    done, _log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: stryker.config.json is tracked but"
            " node_modules/.bin/stryker"
            " is missing — add"
        ),
        (
            "  @stryker-mutator/core and its runner plugin to devDependencies,"
            " and install"
        ),
    ]
    assert done.stderr.splitlines() == want


def test_a_workstation_and_a_dirty_tree_are_both_said(planted_state: Planted) -> None:
    """Two refusals before the run: both named, red once (#2500)."""
    planted_state.plant(*KILLED)
    planted_state.monkeypatch.delenv("CI")
    (planted_state.tree / "src/add.ts").write_text("// edited\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: CI is unset — mutants run in place with the tree's own"
            " environment,"
        ),
        ("  so this leg runs on a runner only (repo-mutants.yml), never a workstation"),
        f"{LABEL}: uncommitted:  M src/add.ts",
        ("  the leg mutates tracked files in place; it runs on a clean tree only"),
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_another_config_form_and_a_refusal_are_both_said(
    planted_state: Planted,
) -> None:
    """A config the leg cannot read does not hide a refusal (#2500)."""
    planted_state.track("stryker.config.mjs", "export default {};\n")
    planted_state.plant(*KILLED)
    planted_state.monkeypatch.delenv("CI")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        f"{LABEL}: a StrykerJS config the leg cannot read: stryker.config.mjs",
        "  the leg reads stryker.config.json only; move the config there",
        (
            f"{LABEL}: CI is unset — mutants run in place with the tree's own"
            " environment,"
        ),
        ("  so this leg runs on a runner only (repo-mutants.yml), never a workstation"),
    ]
    assert done.stderr.splitlines() == want
    assert log == []


@pytest.mark.parametrize(("shard", "file"), [("1/2", "add"), ("2/2", "sub")])
def test_a_shard_mutates_its_share_and_reports_its_shard(
    planted_state: Planted, shard: str, file: str
) -> None:
    """Shards 1/2 and 2/2 of two files name the first and the last (#2199)."""
    planted_state.track("src/sub.ts", SOURCE)
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD=shard)
    assert done.returncode == 0, done.stderr
    want = [
        f"{LABEL}: shard {shard}: 1 of 2 files",
        (
            f"{LABEL}: 2 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    want = [
        (
            f"stryker run stryker.config.json --inPlace --mutate src/{file}.ts"
            " --reporters json,progress-append-only"
        )
    ]
    assert log == want
    assert planted_state.counts() == f"{shard}\t2\t2\t0\t0\tshard\n"


def test_an_empty_share_runs_nothing_and_counts_zero(planted_state: Planted) -> None:
    """More shards than files: the spare shard is a zero row, green."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD="2/3")
    assert done.returncode == 0, done.stderr
    want = [
        f"{LABEL}: shard 2/3: 0 of 1 files",
        f"{LABEL}: shard 2/3: no file to mutate, nothing run",
    ]
    assert done.stdout.splitlines() == want
    assert log == []
    assert planted_state.counts() == "2/3\t0\t0\t0\t0\tshard\n"


def test_a_shard_of_several_may_hold_no_mutant(planted_state: Planted) -> None:
    """Files with nothing to mutate, in one shard of several: zero, green."""
    planted_state.plant()
    done, _ = planted_state.run_leg(MUTANTS_SHARD="1/2")
    assert done.returncode == 0, done.stderr
    assert planted_state.counts() == "1/2\t0\t0\t0\t0\tshard\n"


# What a change adds, judged in the gate (#2977): the leg under its gate
# task, on a change committed on origin/main's tip, the lines git's own.
GATE = "test:typescript-mutants"
GATED = f"{GATE}: typescript"
LIMITS = "--timeoutFactor 0 --timeoutMS 300000"
FIVE = "".join(f"export const n{n} = {n} + 1;\n" for n in range(1, 6))


@pytest.fixture
def gated(planted_state: Planted, as_task: Callable[[str], None]) -> Planted:
    """Plant an adopting tree of two files as origin/main, no event named.

    Returns:
        The row's Planted.

    """
    as_task(GATE)
    planted_state.monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    planted_state.track("src/five.ts", FIVE)
    planted_state.plant(*KILLED)
    planted_state.git("update-ref", "refs/remotes/origin/main", "HEAD")
    return planted_state


def changing(gated: Planted, files: dict[str, str]) -> None:
    """Commit one change of some files."""
    for path, text in files.items():
        gated.track(path, text)
    gated.git("commit", "-q", "-m", "change")


def mutating(selection: str, limits: str = LIMITS) -> str:
    """Spell the stub's log of a gate run.

    Returns:
        The call.

    """
    return (
        f"stryker run stryker.config.json --inPlace --mutate {selection} {limits}"
        " --reporters json,progress-append-only"
    )


def test_the_gate_hands_stryker_the_lines_the_change_adds(gated: Planted) -> None:
    """One range per run of added lines, from a real diff, under the fixed timeout.

    A changed file `mutate` does not name, and an untouched one, are not
    shared out.
    """
    five = FIVE.replace("n2 = 2", "n2 = 20").replace("n4 = 4", "n4 = 40")
    five = five.replace("n5 = 5", "n5 = 50")
    changing(gated, {"src/five.ts": five, "test/five.ts": "x\n"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert log == [mutating("src/five.ts:2-2,src/five.ts:4-5")]
    first, shared, _ = done.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert shared == f"{GATED}: shard 1/1: 1 of 1 files"


def test_a_gate_shard_takes_its_share_of_the_changed_files(gated: Planted) -> None:
    """The second of two changed files is the second shard's, its name escaped."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n", "src/[id].ts": SOURCE})
    done, log = gated.run_leg("gate", MUTANTS_SHARD="1/2")
    assert done.returncode == 0, done.stderr
    assert log == [mutating("src/\\[id\\].ts:1-1")]


def test_a_change_adding_no_line_to_mutate_runs_nothing(gated: Planted) -> None:
    """Only a file outside `mutate`: green, StrykerJS never started."""
    changing(gated, {"README.md": "words\n"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == [
        f"{GATED}: shard 1/1: 0 of 0 files",
        f"{GATED}: shard 1/1: no file to mutate, nothing run",
    ]
    assert log == []


def test_a_changed_line_may_hold_no_mutant(gated: Planted) -> None:
    """A whole run of a comment's line: an empty report is no red."""
    gated.planted.write_text(json.dumps(report()))
    changing(gated, {"src/add.ts": f"// why\n{SOURCE}"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert log == [mutating("src/add.ts:1-1")]


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("stryker.config.json", json.dumps(CONFIG, indent=1)),
        ("pnpm-lock.yaml", "packages:\n  '@stryker-mutator/core@10.2.0':\n"),
    ],
    ids=["adoption", "tool"],
)
def test_a_change_to_the_leg_itself_mutates_no_file(
    gated: Planted, path: str, text: str
) -> None:
    """Its lines are in no file of `mutate`: StrykerJS is never started (#3059)."""
    changing(gated, {path: text})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    first, *rest = done.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert rest == [
        f"{GATED}: shard 1/1: 0 of 0 files",
        f"{GATED}: shard 1/1: no file to mutate, nothing run",
    ]
    assert log == []


@pytest.mark.parametrize(
    ("files", "want"),
    [
        ({"src/five.ts": f"{FIVE}\n"}, 8),
        ({"test/five.ts": "x\n"}, 0),
        ({"src/five.ts": FIVE.replace("export const n2 = 2 + 1;\n", "")}, 0),
        ({"stryker.config.json": json.dumps(CONFIG, indent=1)}, 0),
    ],
    ids=["a-line-to-mutate", "outside-mutate", "a-line-lost", "adoption"],
)
def test_the_runners_a_change_needs(
    gated: Planted, files: dict[str, str], want: int
) -> None:
    """The count where a file of `mutate` gained a line, else none (#3059)."""
    changing(gated, files)
    assert mutants_typescript.runners("refs/remotes/origin/main", 8) == want


def test_a_tree_without_typescript_mutation_needs_no_runner(gated: Planted) -> None:
    """Not adopted: none, whatever the change adds."""
    changing(gated, {"src/five.ts": f"{FIVE}\n"})
    gated.git("rm", "-q", "stryker.config.json")
    assert mutants_typescript.runners("refs/remotes/origin/main", 8) == 0


@pytest.mark.parametrize(
    ("config", "said"),
    [
        ("{", "Expecting property name enclosed in double quotes"),
        ('{"mutate": ["none/*.ts"]}', "`mutate` matches no tracked file"),
    ],
    ids=["undecodable", "matches-nothing"],
)
def test_a_list_the_plan_cannot_read_is_refused_as_the_legs(
    gated: Planted, config: str, said: str
) -> None:
    """No count is guessed: the refusal names the leg, as the leg's own does."""
    changing(gated, {"stryker.config.json": config})
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.runners("refs/remotes/origin/main", 8)
    assert said in str(raised.value)
    assert raised.value.subject == "typescript"


@pytest.fixture
def _free(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the tree's filesystem a byte under 2048 MiB free."""
    usage = shutil.disk_usage(".")._replace(free=2048 * 2**20 - 1)
    monkeypatch.setattr(shutil, "disk_usage", {".": usage}.__getitem__)


@pytest.mark.usefixtures("_free")
def test_a_progress_line_is_copied_with_the_free_disk(planted_state: Planted) -> None:
    """Each progress line says the disk's free space; no other line does (#2994)."""
    planted_state.plant(*KILLED)
    progress = (
        "Mutation testing 50% (elapsed: ~1m, remaining: ~1m)"
        " 5/10 tested (1 survived, 0 timed out)"
    )
    other = "INFO Instrumenter Instrumented 1 source file(s) with 10 mutant(s)"
    done, _ = planted_state.run_leg(PLANT_OUTPUT=f"{other}\n{progress}")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:3] == [
        other,
        f"{progress}, disk free: 2047 MiB",
    ]


# A `docker` that answers with its arguments, or refuses them.
DOCKER_STUB = """#!/bin/sh
echo "answer: $*"
exit "${PLANT_STATUS:-0}"
"""


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put the stub `docker` on the path, alone: never the machine's own.

    Returns:
        The stub.

    """
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir()
    stub.write_text(DOCKER_STUB)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(stub.parent))
    return stub


@pytest.mark.usefixtures("_free", "docker")
def test_the_disk_and_what_docker_holds_are_said(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Three headings, each over its reading (#2994)."""
    assert launcher.ended(lambda: mutants_typescript.main(["disk"])) == 0
    out, err = capfd.readouterr()
    assert out.splitlines() == [
        "::group::disk",
        "disk free: 2047 MiB",
        "::endgroup::",
        "::group::docker system df -v",
        "answer: system df -v",
        "::endgroup::",
        "::group::docker ps --size",
        "answer: ps --size",
        "::endgroup::",
    ]
    assert not err


@pytest.mark.usefixtures("_free")
def test_without_docker_the_free_disk_is_said_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `docker` on the path: the free space, and nothing of Docker's."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert launcher.ended(lambda: mutants_typescript.main(["disk"])) == 0
    out, err = capfd.readouterr()
    assert out == "::group::disk\ndisk free: 2047 MiB\n::endgroup::\n"
    assert not err


@pytest.mark.usefixtures("_free", "docker")
def test_a_docker_that_refuses_is_said_and_ends_clean(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each reading `docker` refuses is said under its heading: exit 0."""
    monkeypatch.setenv("PLANT_STATUS", "3")
    assert launcher.ended(lambda: mutants_typescript.main(["disk"])) == 0
    out, err = capfd.readouterr()
    df, ps = (
        subprocess.CalledProcessError(3, asked)
        for asked in (["docker", "system", "df", "-v"], ["docker", "ps", "--size"])
    )
    assert out.splitlines()[3:] == [
        "::group::docker system df -v",
        "answer: system df -v",
        f"not read: {df}",
        "::endgroup::",
        "::group::docker ps --size",
        "answer: ps --size",
        f"not read: {ps}",
        "::endgroup::",
    ]
    assert not err


def test_a_docker_that_cannot_start_is_said_and_ends_clean(
    docker: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `docker` the system cannot run is said in the system's words: exit 0."""
    docker.write_text("#!/nonexistent/interpreter\n")
    assert launcher.ended(lambda: mutants_typescript.main(["disk"])) == 0
    out, err = capfd.readouterr()
    refused = "not read: [Errno 2] No such file or directory: 'docker'"
    assert out.splitlines().count(refused) == 2
    assert not err


def test_a_ranged_entry_is_red_before_the_run(planted_state: Planted) -> None:
    """A mutation range cannot be shared out by file: red, by name."""
    planted_state.plant(*KILLED, config=CONFIG | {"mutate": ["src/add.ts:1-5"]})
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: `mutate` entry 'src/add.ts:1-5' carries a mutation"
            " range; a range cannot be shared out by file"
        )
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_a_malformed_shard_is_red(planted_state: Planted) -> None:
    """Shards count from 1: 0/2 is red before anything runs (#2199)."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD="0/2")
    assert done.returncode == 1
    want = [f"{LABEL}: MUTANTS_SHARD='0/2' is not a shard (k/n, 1 <= k <= n)"]
    assert done.stderr.splitlines() == want
    assert log == []


FILES = (
    "src/a.ts",
    "src/b.ts",
    "src/c.tsx",
    "src/deep/d.ts",
    "src/deep/d.test.ts",
    "src/.hidden/h.ts",
    "src/[id]/page.ts",
    "lib/l.ts",
    "README.md",
)


class ShareOut:
    """`share`: the config's `mutate` list, expanded and cut round-robin."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Plant a git tree of tracked files, and work in it."""
        self.make_env = env
        tmp = tmp_path
        self.tree = tmp / "tree"
        self.tree.mkdir()
        self.text = ""
        git = ["git", "-C", str(self.tree)]
        subprocess.run([*git, "init", "-q"], env=self.make_env(), check=True)
        for path in FILES:
            (self.tree / path).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / path).write_text(SOURCE)
        (self.tree / "untracked.ts").write_text(SOURCE)
        subprocess.run([*git, "add", "--", *FILES], env=self.make_env(), check=True)
        monkeypatch.chdir(self.tree)

    def sharing(self, mutate: list[str], shard: str) -> int:
        """Write a config naming `mutate`, and cut the shard's share of it.

        Returns:
            0 when shared, 1 on a red.

        """
        config = self.tree / "stryker.config.json"
        config.write_text(json.dumps(CONFIG | {"mutate": mutate}))

        def cut() -> int:
            self.text = mutants_typescript.share(str(config), shard, "")
            return 0

        return launcher.ended(cut)

    def files(self) -> list[str]:
        """Read the shard's files back from the argument it cut.

        Returns:
            The shard's files, unescaped, in order.

        """
        return [re.sub(r"\\(.)", r"\1", f) for f in self.text.split(",") if f]


@pytest.fixture
def share_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> ShareOut:
    """Give each row its own ShareOut.

    Returns:
        The row's ShareOut.

    """
    return ShareOut(tmp_path, monkeypatch, env=env)


def test_three_shards_hold_every_file_exactly_once(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `!` entry subtracts; 1/3, 2/3 and 3/3 partition what is left."""
    mutate = ["src/**/*.{ts,tsx}", "lib/*.ts", "!src/**/*.test.ts"]
    every = [
        "lib/l.ts",
        "src/[id]/page.ts",
        "src/a.ts",
        "src/b.ts",
        "src/c.tsx",
        "src/deep/d.ts",
    ]
    shards = []
    for k in range(1, 4):
        status = share_out.sharing(mutate, f"{k}/3")
        assert status == 0, capfd.readouterr().err
        shards.append(share_out.files())
    want = [every[0::3], every[1::3], every[2::3]]
    assert shards == want
    held = sorted(f for s in shards for f in s)
    assert held == every


def test_the_whole_share_prints_its_count(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """1/1 takes every file, and says how many of how many."""
    status = share_out.sharing(["src/*.ts"], "1/1")
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{LABEL}: shard 1/1: 2 of 2 files\n", "")
    assert share_out.text == "src/a.ts,src/b.ts"


def test_entries_apply_in_order(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry after a `!` adds back what the `!` took, as StrykerJS reads it."""
    mutate = ["src/*.ts", "!src/*.ts", "src/a.ts"]
    want = ["src/a.ts"]
    status = share_out.sharing(mutate, "1/1")
    assert status == 0, capfd.readouterr().err
    assert share_out.files() == want


def test_a_dotted_name_is_matched_only_by_a_dotted_part(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """Minimatch's `dot: false`: `**` never reaches `.hidden`; `.hidden` does."""
    status = share_out.sharing(["src/**/*.ts"], "1/1")
    assert status == 0, capfd.readouterr().err
    assert "src/.hidden/h.ts" not in share_out.files()
    want = ["src/.hidden/h.ts"]
    status = share_out.sharing(["src/.hidden/*.ts"], "1/1")
    assert status == 0, capfd.readouterr().err
    assert share_out.files() == want


def test_a_file_name_with_glob_syntax_is_escaped(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[id]` is named literally, so minimatch matches that file alone."""
    share_out.sharing(["src/\\[id\\]/*.ts"], "1/1")
    capfd.readouterr()
    assert share_out.text == r"src/\[id\]/page.ts"


def test_a_ranged_entry_is_red_by_name(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """A range, even under `!`, cannot be shared out by file."""
    status = share_out.sharing(["src/*.ts", "!src/a.ts:1:2-3:4"], "1/1")
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: `mutate` entry '!src/a.ts:1:2-3:4' carries a mutation"
        " range; a range cannot be shared out by file\n"
    )
    assert (status, out, err) == (1, "", want)


def test_an_extglob_is_red_by_name(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`full_match` cannot spell an extglob, so it is refused, not misread."""
    status = share_out.sharing(["src/+(a|b).ts"], "1/1")
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: `mutate` entry 'src/+(a|b).ts' is an extglob, which the"
        " leg cannot expand\n"
    )
    assert (status, out, err) == (1, "", want)


def test_a_list_matching_nothing_is_red(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked file matched: red, never an empty run."""
    status = share_out.sharing(["untracked.ts"], "1/1")
    out, err = capfd.readouterr()
    want = f"{LABEL}: `mutate` matches no tracked file\n"
    assert (status, out, err) == (1, "", want)


def test_a_name_with_a_comma_is_red(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str], env: support.Env
) -> None:
    """--mutate splits on commas, so such a file cannot be named."""
    (share_out.tree / "src/x,y.ts").write_text(SOURCE)
    subprocess.run(["git", "add", "--", "src/x,y.ts"], env=env(), check=True)
    status = share_out.sharing(["src/x*.ts"], "1/1")
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: src/x,y.ts: StrykerJS's --mutate cannot name this file"
        " (a comma, or a trailing range)\n"
    )
    assert (status, out, err) == (1, "", want)


def test_a_class_negated_with_a_caret_is_read_as_minimatch_reads_it(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[^a]` is every one character but `a`, as `[!a]` is."""
    want = ["src/b.ts"]
    status = share_out.sharing(["src/[^a].ts"], "1/1")
    assert status == 0, capfd.readouterr().err
    assert share_out.files() == want


def test_entries_resolve_against_the_tree(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`./`, a path back into the tree and an absolute one; outside is none."""
    mutate = [
        "./src/a.ts",
        "../tree/src/b.ts",
        f"{share_out.tree.resolve().as_posix()}/lib/*.ts",
        "../elsewhere/*.ts",
    ]
    want = ["lib/l.ts", "src/a.ts", "src/b.ts"]
    status = share_out.sharing(mutate, "1/1")
    assert status == 0, capfd.readouterr().err
    assert share_out.files() == want


def test_a_shard_with_files_writes_no_counts(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only an empty share writes its row; a run's row is the verdict's."""
    summary = share_out.tree.parent / "summary"
    config = share_out.tree / "stryker.config.json"
    config.write_text(json.dumps(CONFIG))
    text = mutants_typescript.share(str(config), "1/1", str(summary))
    err = capfd.readouterr().err
    want = r"src/\[id\]/page.ts,src/a.ts,src/b.ts,src/deep/d.test.ts,src/deep/d.ts"
    assert text == want, err
    assert not summary.exists()


def test_a_name_ending_in_a_range_is_red(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str], env: support.Env
) -> None:
    """--mutate would read the name's tail as a range: red, by name."""
    (share_out.tree / "src/x:1-2").write_text(SOURCE)
    subprocess.run(["git", "add", "--", "src/x:1-2"], env=env(), check=True)
    status = share_out.sharing(["src/x*"], "1/1")
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: src/x:1-2: StrykerJS's --mutate cannot name this file"
        " (a comma, or a trailing range)\n"
    )
    assert (status, out, err) == (1, "", want)


@pytest.mark.parametrize("shard", ["x", "1/2/3", "0/2", "3/2", "-1/2"])
def test_each_malformed_shard_is_red(
    share_out: ShareOut, shard: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not two whole numbers, or k not from 1 to n: the reader's message."""
    status = share_out.sharing(["src/*.ts"], shard)
    out, err = capfd.readouterr()
    want = f"{LABEL}: MUTANTS_SHARD='{shard}' is not a shard (k/n, 1 <= k <= n)\n"
    assert (status, out, err) == (1, "", want)


def test_a_blank_shard_takes_every_file(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """A shard named by blanks alone is no shard: the whole list."""
    status = share_out.sharing(["src/*.ts"], " ")
    assert status == 0, capfd.readouterr().err
    assert share_out.files() == ["src/a.ts", "src/b.ts"]


def test_a_config_that_is_no_object_is_red_by_its_path(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`share` reads the config itself: a list is named by its path."""
    config = share_out.tree / "stryker.config.json"
    config.write_text("[]")
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.share(str(config), "1/1", "")
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"{config} is not an object",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_a_config_with_no_mutate_list_is_red(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """`share` reads the list itself; a missing one is named."""
    config = share_out.tree / "stryker.config.json"
    bare: dict[str, object] = {"testRunner": "vitest"}
    config.write_text(json.dumps(bare))
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.share(str(config), "1/1", "")
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"{config} names no `mutate` list",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_an_unreadable_config_is_red(
    share_out: ShareOut, capfd: pytest.CaptureFixture[str]
) -> None:
    """No file: red, never an empty share."""
    config = share_out.tree / "none.json"
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.share(str(config), "1/1", "")
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"[Errno 2] No such file or directory: '{config}'",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


# minimatch's braces, expanded before `full_match` reads a pattern.
ROWS: tuple[tuple[str, list[str]], ...] = (
    ("a.{ts,tsx}", ["a.ts", "a.tsx"]),
    ("{a,b{1,2}}.ts", ["a.ts", "b1.ts", "b2.ts"]),
    ("{a{1,2},b}.ts", ["a1.ts", "a2.ts", "b.ts"]),
    ("f{1..3}.ts", ["f1.ts", "f2.ts", "f3.ts"]),
    ("f{3..1}.ts", ["f3.ts", "f2.ts", "f1.ts"]),
    ("f{2..2}.ts", ["f2.ts"]),
    ("{c..a}.ts", ["c.ts", "b.ts", "a.ts"]),
    ("{A..C}.ts", ["A.ts", "B.ts", "C.ts"]),
    ("a{,.min}.js", ["a.js", "a.min.js"]),
    ("{a{b{1,2}},c}", ["a{b1}", "a{b2}", "c"]),
    ("{x}.ts", ["{x}.ts"]),
    ("{x}{a,b}", ["{x}a", "{x}b"]),
    ("{x{a,b}}", ["{xa}", "{xb}"]),
    ("\\{a,b}.ts", ["\\{a,b}.ts"]),
    ("\\{{a,b}.ts", ["\\{a.ts", "\\{b.ts"]),
    ("{a\\,,c}.ts", ["a\\,.ts", "c.ts"]),
    ("{a,b.ts", ["{a,b.ts"]),
    ("a,b}.ts", ["a,b}.ts"]),
)


@pytest.mark.parametrize(("pattern", "want"), ROWS)
def test_each_form(pattern: str, want: list[str]) -> None:
    """Lists, nested lists, ranges, literal braces and escaped ones."""
    assert mutants_typescript.braces(pattern) == want


# minimatch's glob, spelled for `PurePosixPath.full_match`.
SPELLING_ROWS: tuple[tuple[str, str], ...] = (
    ("src/\\[id\\]/*.ts", "src/[[]id]/*.ts"),
    ("a\\*b\\?c", "a[*]b[?]c"),
    ("a\\!b", "a!b"),
    ("[^a].ts", "[!a].ts"),
    ("[a^].ts", "[a^].ts"),
    ("a\\", "a\\"),
    ("a\\*", "a[*]"),
    ("a\\Xb", "aXb"),
    ("a\\\nb", "a\nb"),
)


@pytest.mark.parametrize(("pattern", "want"), SPELLING_ROWS)
def test_spelling_each_form(pattern: str, want: str) -> None:
    """An escape names its character; a `[^` class negates."""
    assert mutants_typescript.full_match_spelling(pattern) == want


REFUSALS_ROWS: tuple[tuple[dict[str, object], str], ...] = (
    (
        {"mutator": {"excludedMutations": ["StringLiteral"]}},
        (
            "sets `mutator.excludedMutations` — it drops a mutator everywhere,"
            " with no reason at any site"
        ),
    ),
    (
        {"ignoreStatic": True},
        (
            "sets `ignoreStatic` — it drops every static mutant, with no reason at"
            " any site"
        ),
    ),
    (
        {"ignorers": ["angular"]},
        "sets `ignorers` — they drop mutants by rule, with no reason at any site",
    ),
    (
        {"thresholds": {"break": 80}},
        (
            "sets `thresholds.break` — the measure is no unexplained survivor,"
            " never a score"
        ),
    ),
    (
        {"mutate": []},
        ("names no `mutate` list — the paths to mutate are the repository's to state"),
    ),
)


@pytest.mark.parametrize(("setting", "message"), REFUSALS_ROWS)
def test_each_refused_setting_is_red_by_name(
    planted_state: Planted, setting: dict[str, object], message: str
) -> None:
    """Each row's setting is named, and StrykerJS never runs."""
    planted_state.plant(*KILLED, config=CONFIG | setting)
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        f"{LABEL}: stryker.config.json {message}",
        (f"{LABEL}: record each equivalent mutant at its site instead: {MARK}"),
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_incremental_is_refused_as_deferred(planted_state: Planted) -> None:
    """`incremental: true` is red by name, with the reason it is deferred."""
    planted_state.plant(*KILLED, config=CONFIG | {"incremental": True})
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: stryker.config.json sets `incremental` — a runner has no"
            " earlier results, so it would read as on and do nothing; the leg"
            " runs every mutant every week (deferred, #1358)"
        )
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_a_config_that_is_not_json_is_red(planted_state: Planted) -> None:
    """An unreadable config is red, never a skip."""
    planted_state.track("stryker.config.json", "{ mutate: [")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr.startswith(
        f"{LABEL}: stryker.config.json is not readable JSON: "
    ), done.stderr
    assert log == []


def test_a_config_that_is_not_an_object_is_red(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A JSON list is no config."""
    path = write("stryker.config.json", [], tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    err = capfd.readouterr().err
    assert status == 1
    assert err.splitlines() == [
        f"{LABEL}: {path} is not a JSON object",
        f"{LABEL}: record each equivalent mutant at its site instead: {MARK}",
    ]


def test_clean_run_is_green_with_the_summary(planted_state: Planted) -> None:
    """Killed and timed out: exit 0, the summary line, the counts, the call."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    want = [
        SHARED,
        (
            f"{LABEL}: 2 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    assert not done.stderr
    want = [CALL]
    assert log == want
    assert planted_state.counts() == "1/1\t2\t2\t0\t0\tshard\n"
    assert not (planted_state.tree / "reports/mutation/mutation.json").exists()


def test_one_survivor_is_red_by_file_and_line(planted_state: Planted) -> None:
    """A survivor is named file:line:column, mutator, change."""
    planted_state.plant(*KILLED, mutant("Survived", 7))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        SHARED,
        f"{LABEL}: survived: src/add.ts:7:54: ArithmeticOperator: a - b",
        NONE_RAN,
        (
            f"{LABEL}: 3 mutants, 2 killed, 1 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    want = [RED_TAIL]
    assert done.stderr.splitlines() == want
    assert planted_state.counts() == "1/1\t3\t2\t1\t0\tshard\n"


def test_a_mutant_no_test_reaches_is_not_covered_and_red(
    planted_state: Planted,
) -> None:
    """NoCoverage is a survivor of its own name, counted as survived."""
    planted_state.plant(
        *KILLED, mutant("NoCoverage", 9, mutator="BlockStatement", replacement="{}")
    )
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        SHARED,
        f"{LABEL}: not covered: src/add.ts:9:54: BlockStatement: {{}}",
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 1 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    assert planted_state.counts() == "1/1\t3\t2\t1\t0\tshard\n"


def test_an_excluded_survivor_with_a_reason_is_green_and_counted(
    planted_state: Planted,
) -> None:
    """A site comment with its reason: excluded, counted, green."""
    planted_state.plant(
        *KILLED, mutant("Ignored", 4, reason="zero is either sign here")
    )
    done, _ = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    want = [
        SHARED,
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 1 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    assert planted_state.counts() == "1/1\t3\t2\t0\t1\tshard\n"


def test_an_exclusion_without_its_reason_is_red(planted_state: Planted) -> None:
    """StrykerJS's default reason is no reason: red, by site."""
    planted_state.plant(*KILLED, mutant("Ignored", 4, reason="Ignored using a comment"))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: excluded without a reason: src/add.ts:4:54:"
            " ArithmeticOperator: a - b"
        ),
        RED_TAIL,
    ]
    assert done.stderr.splitlines() == want


def test_a_compile_error_is_not_viable_never_killed(planted_state: Planted) -> None:
    """CompileError is counted on its own; green, killed unchanged."""
    planted_state.plant(*KILLED, mutant("CompileError", 5))
    done, _ = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    want = [
        SHARED,
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 0 not covered,"
            " 1 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want


def test_a_runtime_error_is_not_judged_and_writes_no_counts(
    planted_state: Planted,
) -> None:
    """RuntimeError was not judged: red, and the totals get nothing."""
    planted_state.plant(*KILLED, mutant("RuntimeError", 6))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: not judged: RuntimeError: src/add.ts:6:54:"
            " ArithmeticOperator: a - b"
        ),
        RED_TAIL,
    ]
    assert done.stderr.splitlines() == want
    assert not (planted_state.summary / "typescript.tsv").exists()


def test_an_empty_report_is_not_judged(planted_state: Planted) -> None:
    """A report of no mutant judged nothing."""
    planted_state.plant()
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert (
        f"{LABEL}: not judged: the report holds no mutant — nothing was mutated"
        in done.stderr.splitlines()
    )


def test_a_failing_stryker_is_red_with_its_output(planted_state: Planted) -> None:
    """A non-zero exit judged nothing: red, with StrykerJS's own words."""
    planted_state.plant(*KILLED)
    done, _ = planted_state.run_leg(
        PLANT_STATUS="3", PLANT_OUTPUT="no TestRunner plugins"
    )
    assert done.returncode == 1
    want = [
        f"{LABEL}: StrykerJS exited 3 — nothing judged; its output:",
        "    no TestRunner plugins",
    ]
    assert done.stderr.splitlines() == want


@pytest.mark.parametrize(
    "configs",
    [
        ["stryker.conf.js"],
        ["stryker.config.json", "stryker.conf.js"],
        ["stryker.config.json"],
    ],
    ids=["stray alone", "stray beside", "a failing stryker"],
)
def test_the_legs_refusals_are_one_group_named_for_it(
    configs: list[str], planted_state: Planted
) -> None:
    """Wherever the leg stops, what it raises is headed by its label."""
    for name in configs:
        planted_state.track(name, json.dumps(CONFIG))
    planted_state.install()
    planted_state.git("commit", "-q", "-m", "plant")
    planted_state.monkeypatch.setenv("PLANT_STATUS", "3")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main([])
    assert raised.value.message == LABEL


def test_a_failing_stryker_shows_its_last_forty_lines(planted_state: Planted) -> None:
    """All of the output reached the log as it ran; the red repeats its tail."""
    planted_state.plant(*KILLED)
    lines = [f"line {n}" for n in range(1, 46)]
    done, _ = planted_state.run_leg(PLANT_STATUS="1", PLANT_OUTPUT="\n".join(lines))
    assert done.returncode == 1
    assert done.stdout.splitlines() == [SHARED, *lines]
    want = [
        f"{LABEL}: StrykerJS exited 1 — nothing judged; its output:",
        *(f"    {line}" for line in lines[5:]),
    ]
    assert done.stderr.splitlines() == want


def test_stryker_errors_reach_the_tail_with_its_output(
    planted_state: Planted,
) -> None:
    """StrykerJS's stderr is read with its stdout, so the red repeats it."""
    planted_state.plant(*KILLED)
    done, _ = planted_state.run_leg(PLANT_STATUS="1", PLANT_ERROR="no TestRunner")
    assert done.returncode == 1
    assert done.stdout.splitlines() == [SHARED, "no TestRunner"]
    want = [
        f"{LABEL}: StrykerJS exited 1 — nothing judged; its output:",
        "    no TestRunner",
    ]
    assert done.stderr.splitlines() == want


def test_output_that_is_not_utf8_is_copied_replaced(planted_state: Planted) -> None:
    """A byte that is no UTF-8 is a replacement character, never a crash."""
    planted_state.plant(*KILLED)
    done, _ = planted_state.run_leg(PLANT_OUTPUT="out\udcff")
    assert done.returncode == 0, done.stderr
    assert "out\ufffd" in done.stdout.splitlines()


@pytest.mark.usefixtures("_free")
def test_progress_is_flushed_as_it_arrives(
    planted_state: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """Each line of StrykerJS's output reaches the log as it is read."""
    planted_state.plant(*KILLED)
    planted_state.monkeypatch.setenv("PLANT_OUTPUT", "Mutation testing 50%")
    out = flushed()
    assert launcher.ended(lambda: mutants_typescript.main([])) == 0
    assert out.at == [f"{SHARED}\nMutation testing 50%, disk free: 2047 MiB\n"]


def test_a_tree_git_cannot_read_after_the_run_ends_the_leg(
    planted_state: Planted,
) -> None:
    """No git can say what the run left changed: its error ends the leg."""
    planted_state.plant(*KILLED)
    done, _ = planted_state.run_leg(PLANT_UNTREE="1")
    assert done.returncode == 1
    assert "git could not read the tree's state (exit 128): fatal: " in done.stderr


def test_an_empty_report_file_is_no_report(planted_state: Planted) -> None:
    """A report of no bytes is red as none written, never read."""
    planted_state.plant(*KILLED)
    planted_state.planted.write_text("")
    done, _ = planted_state.run_leg(PLANT_EMPTY="1")
    assert done.returncode == 1
    want = [f"{LABEL}: StrykerJS wrote no reports/mutation/mutation.json"]
    assert done.stderr.splitlines() == want


@pytest.mark.usefixtures("planted_state")
def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """Not one of the leg's modes: argparse's usage error, and nothing runs."""
    with pytest.raises(SystemExit) as stopped:
        mutants_typescript.main(["verdict"])
    assert stopped.value.code == support.USAGE
    err = capfd.readouterr().err
    assert err.endswith(
        "error: argument mode: invalid choice: 'verdict' (choose from 'gate', 'disk')\n"
    ), err


def test_no_report_is_red(planted_state: Planted) -> None:
    """A zero exit with no report is red; a stale report is not read."""
    planted_state.plant(*KILLED)
    stale = planted_state.tree / "reports/mutation/mutation.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps(report(*KILLED)))
    planted_state.planted.write_text("")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [f"{LABEL}: StrykerJS wrote no reports/mutation/mutation.json"]
    assert done.stderr.splitlines() == want
    want = [CALL]
    assert log == want


def test_a_dirty_tree_is_refused_before_the_run(planted_state: Planted) -> None:
    """Uncommitted tracked changes: red, and StrykerJS never runs."""
    planted_state.plant(*KILLED)
    (planted_state.tree / "src/add.ts").write_text("// edited\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        f"{LABEL}: uncommitted:  M src/add.ts",
        ("  the leg mutates tracked files in place; it runs on a clean tree only"),
    ]
    assert done.stderr.splitlines() == want
    assert log == []


def test_a_tree_left_changed_is_red(planted_state: Planted) -> None:
    """A run that leaves a tracked file changed is red, whatever it judged."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(
        PLANT_DIRTY=str(planted_state.tree / "src/add.ts")
    )
    assert done.returncode == 1
    want = [
        f"{LABEL}: left changed after the run:  M src/add.ts",
        (
            "  StrykerJS did not restore the tree it mutated in place; restore"
            " it with git"
        ),
    ]
    assert done.stderr.splitlines() == want
    want = [CALL]
    assert log == want


def test_a_tree_left_changed_and_a_survivor_are_both_said(
    planted_state: Planted,
) -> None:
    """A tree left changed does not hide the report's survivor (#2500)."""
    planted_state.plant(*KILLED, mutant("Survived", 7))
    done, log = planted_state.run_leg(
        PLANT_DIRTY=str(planted_state.tree / "src/add.ts")
    )
    assert done.returncode == 1
    want = [
        SHARED,
        f"{LABEL}: survived: src/add.ts:7:54: ArithmeticOperator: a - b",
        NONE_RAN,
        (
            f"{LABEL}: 3 mutants, 2 killed, 1 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert done.stdout.splitlines() == want
    want = [
        f"{LABEL}: left changed after the run:  M src/add.ts",
        (
            "  StrykerJS did not restore the tree it mutated in place; restore"
            " it with git"
        ),
        RED_TAIL,
    ]
    assert done.stderr.splitlines() == want
    want = [CALL]
    assert log == want


def test_untracked_files_do_not_block_the_run(planted_state: Planted) -> None:
    """An untracked .env is not the tree's: the run goes ahead, in place."""
    planted_state.plant(*KILLED)
    (planted_state.tree / ".env").write_text("SECRET=1\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    want = [CALL]
    assert log == want


def test_a_tracked_report_is_refused(planted_state: Planted) -> None:
    """The leg replaces StrykerJS's report; it never deletes a tracked file."""
    planted_state.track("reports/mutation/mutation.json", "{}")
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: reports/mutation/mutation.json is tracked; it is"
            " StrykerJS's"
            " output, and the leg replaces it"
        )
    ]
    assert done.stderr.splitlines() == want
    assert log == []


FILE = 'files["a.ts"]'
EACH_FIELD_THE_VERDICT_READS_ROWS: tuple[tuple[object, str], ...] = (
    ({"files": {"a.ts": 3}}, f"{FILE} is not an object"),
    ({"files": {"a.ts": {"mutants": {}}}}, f"{FILE}.mutants is not a list"),
    (
        {"files": {"a.ts": {"mutants": [1]}}},
        f"{FILE}.mutants[0] is not an object",
    ),
    (
        {"files": {"a.ts": {"mutants": [{}]}}},
        f"{FILE}.mutants[0].status is not a string",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"status": "Killed", "location": 1}]}}},
        f"{FILE}.mutants[0].location is not an object",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"location": {"start": {"line": "1"}}}]}}},
        f"{FILE}.mutants[0].line is not an integer",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"location": {"start": 1}}]}}},
        f"{FILE}.mutants[0].location.start is not an object",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"location": {"start": {"column": "1"}}}]}}},
        f"{FILE}.mutants[0].column is not an integer",
    ),
    (
        {
            "files": {
                "a.ts": {"mutants": [{"status": "Ignored", "statusReason": False}]}
            }
        },
        f"{FILE}.mutants[0].statusReason is not a string",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"replacement": 1}]}}},
        f"{FILE}.mutants[0].replacement is not a string",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"mutatorName": 1}]}}},
        f"{FILE}.mutants[0].mutatorName is not a string",
    ),
    (
        {"files": {"a.ts": {"mutants": [{"status": "Ignored", "statusReason": 1}]}}},
        f"{FILE}.mutants[0].statusReason is not a string",
    ),
)


# A report field of another shape is refused by name, never a crash.
@pytest.mark.parametrize(("value", "why"), EACH_FIELD_THE_VERDICT_READS_ROWS)
def test_each_field_the_verdict_reads(
    value: object, why: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal names the field, where it is, in the report."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "mutation.json")
        path.write_text(json.dumps(value))
        status = launcher.ended(lambda: mutants_typescript.judge(str(path), ""))
        err = capfd.readouterr().err
        assert status == 1
        assert err == f"{LABEL}: no readable report at {path}: {why}\n"


# The config check and the verdict, on their own, in this process (#1696).
def write(name: str, value: object, *, tmp_path: Path) -> Path:
    """Write one JSON document into the row's scratch directory.

    Returns:
        Its path.

    """
    path = tmp_path / name
    path.write_text(json.dumps(value))
    return path


def test_a_sound_config_passes_silently(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """No refused setting: exit 0, nothing printed."""
    path = write("stryker.config.json", CONFIG, tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


@pytest.mark.parametrize(("setting", "message"), REFUSALS_ROWS)
def test_the_check_names_each_refused_setting(
    setting: dict[str, object],
    message: str,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Each Refusals row's setting, named with the site mark."""
    path = write("stryker.config.json", CONFIG | setting, tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    err = capfd.readouterr().err
    assert status == 1
    want = [
        f"{LABEL}: {path} {message}",
        (f"{LABEL}: record each equivalent mutant at its site instead: {MARK}"),
    ]
    assert err.splitlines() == want


def test_the_check_refuses_incremental_as_deferred(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`incremental: true`, with the reason it is deferred."""
    path = write(
        "stryker.config.json", CONFIG | {"incremental": True}, tmp_path=tmp_path
    )
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"{LABEL}: {path} sets `incremental` — a runner has no earlier results,"
        " so it would read as on and do nothing; the leg runs every mutant every"
        " week (deferred, #1358)\n"
    )


def test_the_check_refuses_an_unreadable_config(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Not JSON: named, exit 1."""
    path = write("stryker.config.json", 0, tmp_path=tmp_path)
    path.write_text("{ mutate: [")
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    err = capfd.readouterr().err
    assert status == 1
    assert err.startswith(f"{LABEL}: {path} is not readable JSON: "), err


def test_a_clean_verdict_writes_its_counts(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Killed and timed out: exit 0, the summary line, typescript.tsv."""
    path = write("mutation.json", report(*KILLED), tmp_path=tmp_path)
    summary = path.parent / "summary"
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), str(summary)))
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        (
            f"{LABEL}: 2 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded\n"
        ),
        "",
    )
    assert (summary / "typescript.tsv").read_text() == "1/1\t2\t2\t0\t0\tshard\n"


def test_a_verdict_writes_the_shard_it_was_given(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The row names `--shard`, never a fixed 1/1 (#2153).

    The summary directory is there already, as a rerun leaves it.
    """
    path = write("mutation.json", report(*KILLED), tmp_path=tmp_path)
    summary = path.parent / "summary"
    summary.mkdir()
    status = launcher.ended(
        lambda: mutants_typescript.judge(str(path), str(summary), "3/8")
    )
    err = capfd.readouterr().err
    assert status == 0, err
    assert (summary / "typescript.tsv").read_text() == "3/8\t2\t2\t0\t0\tshard\n"


def test_a_survivor_is_red_and_writes_its_counts(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A survivor is printed by site, and the red tail follows."""
    path = write("mutation.json", report(mutant("Survived", 3)), tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), ""))
    out, err = capfd.readouterr()
    assert status == 1
    assert (
        out.splitlines()[0]
        == f"{LABEL}: survived: src/add.ts:3:54: ArithmeticOperator: a - b"
    )
    assert err == RED_TAIL + "\n"


def test_each_count_is_its_mutants(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Two of each: counted, in a summary directory made with its parents."""
    excluded = mutant("Ignored", 3, reason="either sign")
    viable = mutant("CompileError", 4)
    path = write(
        "mutation.json",
        report(*KILLED, excluded, excluded, viable, viable),
        tmp_path=tmp_path,
    )
    summary = path.parent / "artifacts" / "summary"
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), str(summary)))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == (
        f"{LABEL}: 6 mutants, 2 killed, 0 survived, 0 not covered,"
        " 2 not viable, 2 excluded\n"
    )
    assert (summary / "typescript.tsv").read_text() == "1/1\t6\t2\t0\t2\tshard\n"


def test_a_report_that_is_no_object_is_not_judged(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A JSON list holds no `files` object: red, named, no counts."""
    path = write("mutation.json", [], tmp_path=tmp_path)
    summary = path.parent / "summary"
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), str(summary)))
    err = capfd.readouterr().err
    assert status == 1
    want = [f"{LABEL}: not judged: the report has no `files` object", RED_TAIL]
    assert err.splitlines() == want
    assert not summary.exists()


def test_a_file_with_no_mutants_list_holds_none(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A file the report gives no `mutants` holds none, never a refusal."""
    value: dict[str, object] = {"files": {"src/add.ts": {}}}
    path = write("mutation.json", value, tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), ""))
    err = capfd.readouterr().err
    assert status == 1
    want = [
        f"{LABEL}: not judged: the report holds no mutant — nothing was mutated",
        RED_TAIL,
    ]
    assert err.splitlines() == want


def test_a_bare_survivor_is_named_with_what_the_report_left_out(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """No place, mutator or replacement: `?`, `?` and nothing, as said."""
    bare: dict[str, object] = {"status": "Survived"}
    value: dict[str, object] = {"files": {"src/add.ts": {"mutants": [bare]}}}
    path = write("mutation.json", value, tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), ""))
    out = capfd.readouterr().out
    assert status == 1
    assert out.splitlines()[0] == f"{LABEL}: survived: src/add.ts:?:?: ?: "


def test_an_exclusion_with_no_reason_field_is_red(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """An Ignored mutant the report gives no reason: red, by site."""
    path = write("mutation.json", report(mutant("Ignored", 4)), tmp_path=tmp_path)
    status = launcher.ended(lambda: mutants_typescript.judge(str(path), ""))
    err = capfd.readouterr().err
    assert status == 1
    want = [
        (
            f"{LABEL}: excluded without a reason: src/add.ts:4:54:"
            " ArithmeticOperator: a - b"
        ),
        RED_TAIL,
    ]
    assert err.splitlines() == want


def test_a_survivor_names_the_tests_that_ran(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """StrykerJS's own report: each survivor, then the tests it ran (#2638)."""
    status = launcher.ended(lambda: mutants_typescript.judge(str(RECORDED), ""))
    out, err = capfd.readouterr()
    assert status == 1
    ran = "    tests ran: src/add.test.js: adds two small numbers"
    assert out.splitlines() == [
        f"{LABEL}: survived: src/add.js:2:7: ConditionalExpression: false",
        ran,
        f"{LABEL}: survived: src/add.js:2:7: EqualityOperator: a >= 100",
        ran,
        f"{LABEL}: not covered: src/add.js:2:16: BlockStatement: {{}}",
        f"{LABEL}: not covered: src/add.js:2:25: ArithmeticOperator: a + b",
        (
            f"{LABEL}: 8 mutants, 4 killed, 2 survived, 2 not covered,"
            " 0 not viable, 0 excluded"
        ),
    ]
    assert err == RED_TAIL + "\n"


def test_a_survivor_no_test_ran_says_none_recorded(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """An empty `coveredBy`: one line saying so, under the survivor."""
    path = write("mutation.json", report(mutant("Survived", 3)), tmp_path=tmp_path)
    assert launcher.ended(lambda: mutants_typescript.judge(str(path), "")) == 1
    out = capfd.readouterr().out
    assert out.splitlines()[:2] == [
        f"{LABEL}: survived: src/add.ts:3:54: ArithmeticOperator: a - b",
        NONE_RAN,
    ]


def test_a_test_the_report_does_not_name_is_its_id(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A covering id with no test in `testFiles`: `test <id>`, after the named."""
    survivor = mutant("Survived", 3) | {"coveredBy": ["7", "0"]}
    value = report(survivor) | {
        "testFiles": {"src/add.test.ts": {"tests": [{"id": "0", "name": "adds"}]}}
    }
    path = write("mutation.json", value, tmp_path=tmp_path)
    assert launcher.ended(lambda: mutants_typescript.judge(str(path), "")) == 1
    out = capfd.readouterr().out
    assert out.splitlines()[:3] == [
        f"{LABEL}: survived: src/add.ts:3:54: ArithmeticOperator: a - b",
        "    tests ran: src/add.test.ts: adds",
        "    tests ran: test 7",
    ]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "coveredBy",
            "0",
            'files["src/add.ts"].mutants[0].coveredBy is not a list',
        ),
        (
            "coveredBy",
            [0],
            'files["src/add.ts"].mutants[0].coveredBy[0] is not a string',
        ),
        ("testFiles", [], "testFiles is not an object"),
        ("testFiles", {"t.ts": 3}, 'testFiles["t.ts"] is not an object'),
        (
            "testFiles",
            {"t.ts": {"tests": {}}},
            'testFiles["t.ts"].tests is not a list',
        ),
        (
            "testFiles",
            {"t.ts": {"tests": [1]}},
            'testFiles["t.ts"].tests[0] is not an object',
        ),
        (
            "testFiles",
            {"t.ts": {"tests": [{"id": 0, "name": "adds"}]}},
            'testFiles["t.ts"].tests[0].id is not a string',
        ),
        (
            "testFiles",
            {"t.ts": {"tests": [{"id": "0"}]}},
            'testFiles["t.ts"].tests[0].name is not a string',
        ),
    ],
)
def test_covering_tests_of_another_shape_refuse_the_report(
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    """`coveredBy` and `testFiles` are read through decoded, refused by name."""
    survivor = mutant("Survived", 3)
    document = report(survivor)
    if field == "coveredBy":
        survivor[field] = value
    else:
        document[field] = value
    path = write("mutation.json", document, tmp_path=tmp_path)
    assert launcher.ended(lambda: mutants_typescript.judge(str(path), "")) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err == f"{LABEL}: no readable report at {path}: {message}\n"
