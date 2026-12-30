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

Asked to `serve`, the stub logs what the belt's plugin notes of every
TypeScript file under `src`, whichever it is asked about, answers with the
planted report's own mutants as a listing, or the one a row plants, and
waits to be ended (#2996; tests/unit/test_stryker_discover.py holds the
exchange). Asked to `run`,
it logs its arguments, may change a tracked file (as an interrupted
in-place run would leave it), copies the planted report to
`reports/mutation/mutation.json` and exits with the planted status. The
config a weekly run is given is kept beside its log for a row to read,
and its directory is `SCRATCH` in it. Every row asserts the exact
output, so a row cannot pass by stopping somewhere else.

The rows on disable comments answer from the listings StrykerJS 10.2.0 gave
for five files, `testdata/stryker-10.2.0-comments.json` (#3154).

The rows on the population answer with the bytes StrykerJS 10.1.1 wrote of one
scratch project, `testdata/stryker-10.1.1-population/` (#3724).

The gate's rows read what StrykerJS 10.1.1 and vitest 5.1.2 made of one
scratch project, recorded in `testdata/stryker-10.1.1-probe/`: vitest's
own listing of its test files, the result of each of four gate shards,
and the report of one whole run.
"""

import contextlib
import json
import os
import shutil
import subprocess
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import (
    decoded,
    findings,
    launcher,
    limits,
    mutants_typescript,
    session,
    stryker_discover,
)
from belt.mutants_typescript import CAPPED, Outcome
from belt.skipped import Skip
from belt.stryker_discover import Mutant
from tests.support import sessions, standins
from tests.support import shared as support
from tests.support.outcome import words

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from belt.stryker_discover import Discovered, Selection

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
said="$*"
if [[ $1 == run && $2 == */* ]]; then
  scratch="${2%/*}"
  said="${said/"${scratch}"/SCRATCH}"
  printf '%s' "${scratch}" > "${PLANT_SCRATCH}"
  cp "${scratch}"/* "${PLANT_SCRATCH%/*}"
fi
printf 'stryker %s\\n' "${said}" >> "${PLANT_LOG}"
if [[ $1 == serve ]]; then
  cat > /dev/null
  find "$(pwd -P)/src" -name '*.ts' -exec \
    printf '02:57:09 (1) WARN comments {"lines":[],"path":"%s"}\n' {} + >&2
  cat "${PLANT_ANSWER}"
  exec sleep 600
fi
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
# What the leg runs of StrykerJS: the listing, then the run.
SERVED = "stryker serve stdio"
# On the machine of two CPUs that `Planted` states.
BOTH = "--allowEmpty --dryRunTimeoutMinutes 360 --concurrency 2 --timeoutFactor 3"
CALLS = [
    SERVED,
    (
        "stryker run SCRATCH/stryker.config.json --inPlace"
        f" {BOTH} --reporters json,progress-append-only"
    ),
]
# The line under a survivor whose report names no test that ran.
NONE_RAN = "    tests ran: none recorded"
# StrykerJS 10.1.1's own report over a recorded project
# (tests/testdata/SOURCE.md): 8 mutants, two of them survivors.
RECORDED = Path(__file__).parents[1] / "testdata" / "stryker-10.1.1-report.json"
PROBE = Path(__file__).parents[1] / "testdata" / "stryker-10.1.1-probe"
# What StrykerJS 10.1.1 answered and logged of one project's `mutate` list.
POPULATION = (
    Path(__file__).parents[1]
    / "testdata"
    / "stryker-10.1.1-population"
    / "exchange.json"
)
# What StrykerJS 10.2.0 made of two files under the weekly run's own config.
DEALT = Path(__file__).parents[1] / "testdata" / "stryker-10.2.0-probe"
# What it listed of five files as written, and with each comment blanked.
COMMENTS = Path(__file__).parents[1] / "testdata" / "stryker-10.2.0-comments.json"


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


def listing_of(*mutants: dict[str, object]) -> dict[str, object]:
    """List a report's mutants as StrykerJS's `discover` does.

    Returns:
        The `files` of its answer: a mutant's own fields, and its status
        only where its site excludes it.

    """
    shared = ("id", "location", "mutatorName", "replacement")
    listed = [
        {name: value for name, value in found.items() if name in shared}
        | (
            {name: found[name] for name in ("status", "statusReason") if name in found}
            if found["status"] == "Ignored"
            else {}
        )
        for found in mutants
    ]
    return {"src/add.ts": {"mutants": listed}} if listed else {}


def dealt(count: int) -> str:
    """Spell the line a whole run prints first.

    Returns:
        Shard 1/1's line, dealt every mutant.

    """
    return f"{LABEL}: shard 1/1: {count} of {count} mutants"


KILLED = (mutant("Killed", 1), mutant("Timeout", 2, mutator="BlockStatement"))
# What the verdict says of the second.
TIMED = "src/add.ts:2:54 BlockStatement: its time limit ended it"


def at_limit(killed: int, *timed: str, capped: Sequence[str] = ()) -> list[str]:
    """Spell what a verdict says after its summary (#3154, #3211).

    Returns:
        Each mutant a limit ended, and how many of the killed they are.

    """
    return [
        *(f"{LABEL}: timed out: {line}" for line in timed),
        *(f"{LABEL}: ended by the memory cap: {line}" for line in capped),
        (
            f"{LABEL}: {len(timed) + len(capped)} of the {killed} killed ended at a"
            f" limit, {len(capped)} of them the memory cap, with no test failed"
        ),
    ]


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
        store: standins.Store,
    ) -> None:
        """Plant a git tree, the stub and its answers, and work in it."""
        self.make_env = env
        self.store = store
        self.monkeypatch = monkeypatch
        self.caps = sessions.bare(monkeypatch)
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.log = self.tmp / "log"
        self.log.touch()
        self.planted = self.tmp / "report.json"
        self.planted.touch()
        self.answer = self.tmp / "answer"
        # A copy of the config a weekly run is given, and where it was.
        self.given = self.tmp / "given"
        self.given.mkdir()
        self.scratch = self.given / "scratch"
        self.listed()
        self.summary = self.tmp / "summary"
        for name, value in {
            "PLANT_LOG": str(self.log),
            "PLANT_REPORT": str(self.planted),
            "PLANT_ANSWER": str(self.answer),
            "PLANT_SCRATCH": str(self.scratch),
            "MUTANTS_SUMMARY_DIR": str(self.summary),
            "CI": "true",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("NODE_OPTIONS", raising=False)
        self.node = store.toolchain(tmp_path / "pin" / "node", "#!/bin/sh\n")
        path = os.pathsep.join((str(self.node.parent), os.environ["PATH"]))
        monkeypatch.setenv("PATH", path)
        monkeypatch.setattr(os, "process_cpu_count", lambda: 2)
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
        self.command("stryker", STRYKER_STUB)

    def command(self, name: str, text: str) -> None:
        """Put a program where the repository's own `name` would be."""
        self.store.plant(self.tree / "node_modules" / ".bin" / name, text)

    def plant(self, *mutants: dict[str, object], config: object = None) -> None:
        """Adopt, install the stub, commit, and plant the report."""
        self.track("stryker.config.json", json.dumps(config or CONFIG))
        self.install()
        self.git("commit", "-q", "-m", "plant")
        self.planted.write_text(json.dumps(report(*mutants)))
        self.listed(*mutants)

    def listed(self, *mutants: dict[str, object]) -> None:
        """Plant the mutants the stub's server answers with."""
        self.answers(listing_of(*mutants))

    def answers(self, files: object) -> None:
        """Plant the listing the stub's server answers with, as it wrote it."""
        answers: list[dict[str, object]] = [
            {"id": 1, "result": {"version": "0.4.0"}},
            {"id": 2, "result": {"files": files}},
        ]
        bodies = [json.dumps(answer).encode() for answer in answers]
        self.answer.write_bytes(
            b"".join(b"Content-Length: %d\r\n\r\n%b" % (len(b), b) for b in bodies)
        )

    def run_leg(self, *argv: str, **env: str) -> tuple[Done, list[str]]:
        """Run the leg in the planted tree, in this process.

        Returns:
            Its status, its output but for what the plugin noted, and the
            stub's call log.

        """
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        status = launcher.ended(lambda: mutants_typescript.main([*argv]))
        out, err = self.capfd.readouterr()
        said = mutants_typescript.NOTE.sub("", err).lstrip("\n")
        return Done(status, out, said), self.log.read_text().splitlines()

    def given_config(self) -> dict[str, object]:
        """Read the config the leg gave StrykerJS.

        Returns:
            The config, decoded.

        """
        config = (self.given / "stryker.config.json").read_bytes()
        return decoded.as_object(decoded.load_json(config), "config")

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
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, capfd, env=env, store=store)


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


def test_a_node_nothing_pins_starts_no_stryker(planted_state: Planted) -> None:
    """StrykerJS runs on the `node` first on PATH, which is then not the tree's."""
    planted_state.plant(*KILLED)
    planted_state.node.unlink()
    pins = planted_state.node.parent
    planted_state.monkeypatch.setenv("PATH", support.git_only(pins))
    done, log = planted_state.run_leg()
    assert (done.returncode, log) == (1, [])
    assert done.stderr == standins.refused("audit:mutants", "node")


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
        ("  the leg runs on a clean tree only: commit the change, or restore it"),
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


# The config the leg writes for a listing, and the repository's own.
WRITTEN, OWN = "SCRATCH/stryker.config.json", "stryker.config.json"


def asking(planted: Planted) -> list[tuple[str, Selection | None]]:
    """Record what each listing is asked of StrykerJS, and still ask it.

    Returns:
        The config and the selection of each, as they come.

    """
    asked: list[tuple[str, Selection | None]] = []
    discover = stryker_discover.discover

    def spy(stryker: str, config: str, selection: Selection | None) -> Discovered:
        asked.append((OWN if config == OWN else WRITTEN, selection))
        return discover(stryker, config, selection)

    planted.monkeypatch.setattr(stryker_discover, "discover", spy)
    return asked


def test_every_shard_lists_the_whole_population(planted_state: Planted) -> None:
    """Each names no file, so StrykerJS lists its own `mutate` list (#3121, #3724)."""
    planted_state.track("src/sub.ts", SOURCE)
    planted_state.plant(*KILLED)
    asked = asking(planted_state)
    for shard in ("1/2", "2/2"):
        planted_state.run_leg(MUTANTS_SHARD=shard)
    assert asked == [(WRITTEN, None)] * 2


def others(*mutants: dict[str, object]) -> list[dict[str, object]]:
    """Report mutants as a run does those dealt to another shard.

    Returns:
        The mutants, ignored by the plugin.

    """
    why = {"status": "Ignored", "statusReason": "dealt to another shard"}
    return [found | why for found in mutants]


@pytest.mark.parametrize("shard", [1, 2])
def test_a_shard_mutates_its_share_and_reports_its_shard(
    planted_state: Planted, shard: int
) -> None:
    """Shards 1/2 and 2/2 of one file's two mutants: one each (#3121)."""
    planted_state.plant(*KILLED)
    mine, other = KILLED if shard == 1 else KILLED[::-1]
    planted_state.planted.write_text(json.dumps(report(mine, *others(other))))
    done, log = planted_state.run_leg(MUTANTS_SHARD=f"{shard}/2")
    assert done.returncode == 0, done.stderr
    want = [
        f"{LABEL}: shard {shard}/2: 1 of 2 mutants",
        (
            f"{LABEL}: 1 mutants, 1 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(1, *[TIMED][: shard - 1]),
    ]
    assert done.stdout.splitlines() == want
    assert log == CALLS
    assert planted_state.given_config()["mutate"] == [
        f"src/add.ts:{shard}:53-{shard}:58"
    ]
    assert planted_state.counts() == f"{shard}/2\t1\t1\t0\t0\tshard\n"


def test_an_empty_share_runs_nothing_and_counts_zero(planted_state: Planted) -> None:
    """More shards than pieces: the spare shard is a zero row, green."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD="3/3")
    assert done.returncode == 0, done.stderr
    want = [
        f"{LABEL}: shard 3/3: 0 of 2 mutants",
        f"{LABEL}: shard 3/3: nothing to run",
        (
            f"{LABEL}: 0 mutants, 0 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(0),
    ]
    assert done.stdout.splitlines() == want
    assert log == [SERVED]
    assert planted_state.counts() == "3/3\t0\t0\t0\t0\tshard\n"


def test_a_share_of_exclusions_runs_nothing_and_counts_them(
    planted_state: Planted,
) -> None:
    """Every mutant dealt is excluded at its site: judged with no run."""
    planted_state.plant(mutant("Ignored", 4, reason="either sign"))
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    assert log == [SERVED]
    assert planted_state.counts() == "1/1\t1\t0\t0\t1\tshard\n"


def test_the_run_keeps_every_key_of_the_config_but_mutate(
    planted_state: Planted,
) -> None:
    """Every key kept but `mutate`, and the plugin added to its own (#3121)."""
    own = CONFIG | {
        "appendPlugins": ["./own.js"],
        "concurrency": 3,
        "vitest": {"configFile": "vite.config.ts"},
    }
    planted_state.plant(*KILLED, config=own)
    done, _ = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    plugin = Path(mutants_typescript.__file__).with_name("stryker_dealt.mjs")
    assert plugin.is_file()
    assert planted_state.given_config() == own | {
        "mutate": ["src/add.ts:1:53-1:58", "src/add.ts:2:53-2:58"],
        "appendPlugins": ["./own.js", str(plugin)],
        "ignorers": ["dealt"],
        "dealt": {
            str(Path.cwd() / "src/add.ts"): [loc(1, 53, 1, 58), loc(2, 53, 2, 58)]
        },
    }


@pytest.mark.parametrize("status", ["0", "3"])
def test_the_runs_config_is_out_of_the_tree_and_goes_after_it(
    planted_state: Planted, status: str
) -> None:
    """However StrykerJS ends, what the leg wrote for it is gone (#3121)."""
    planted_state.plant(*KILLED)
    planted_state.run_leg(PLANT_STATUS=status)
    scratch = Path(planted_state.scratch.read_text())
    assert not scratch.is_relative_to(planted_state.tree)
    assert not scratch.exists()


def test_an_append_plugins_that_is_no_list_is_red(planted_state: Planted) -> None:
    """The plugin cannot be added to it: red by name, and nothing runs."""
    planted_state.plant(*KILLED, config=CONFIG | {"appendPlugins": "own"})
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: appendPlugins is not a list\n"
    assert log == []


def test_another_shards_mutant_that_ran_here_is_red_by_name(
    planted_state: Planted,
) -> None:
    """Passed over only when it is Ignored, whatever the reason (#3121)."""
    planted_state.plant(*KILLED)
    planted_state.planted.write_text(json.dumps(report(*KILLED)))
    done, _ = planted_state.run_leg(MUTANTS_SHARD="1/2")
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: not judged: Timeout, and not dealt to this shard:"
            " src/add.ts:2:54: BlockStatement: a - b"
        ),
        RED_TAIL,
    ]
    assert not planted_state.summary.exists()


def test_one_of_its_own_left_out_is_red_by_name(planted_state: Planted) -> None:
    """The plugin left out what the deal gave: not judged, never uncovered."""
    planted_state.plant(*KILLED)
    planted_state.planted.write_text(json.dumps(report(KILLED[0], *others(KILLED[1]))))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: not judged: Ignored, and no site excludes it:"
            " src/add.ts:2:54: BlockStatement: a - b — dealt to another shard"
        ),
        RED_TAIL,
    ]
    assert not planted_state.summary.exists()


def recorded(name: str) -> object:
    """Read what StrykerJS 10.2.0 wrote.

    Returns:
        The document, decoded.

    """
    return decoded.load_json((DEALT / f"{name}.json").read_bytes())


TABLE = "src/table.ts"


def test_the_pieces_of_a_table_are_its_own_mutant_and_its_rows() -> None:
    """The recorded listing (#3121): the table's one mutant, three of each row."""
    listing = stryker_discover.read_listing(recorded("table-listing"))
    cut = mutants_typescript.pieces(listing)
    assert [(piece.place, len(piece.mutants)) for piece in cut] == [
        ((TABLE, 1, 71, 5, 2), 1),
        ((TABLE, 2, 11, 2, 43), 3),
        ((TABLE, 3, 11, 3, 43), 3),
        ((TABLE, 4, 11, 4, 43), 3),
    ]


def test_no_nest_is_cut_below_its_first_level() -> None:
    """A node two levels down stays with the one above it; a new nest does not."""

    def at(line: int, column: int, end: int) -> Mutant:
        return Mutant("a.ts", line, column, line, end, "ObjectLiteral", "{}")

    outer, inner, deep, beside, apart = (
        at(1, 1, 30),
        at(1, 2, 20),
        at(1, 3, 9),
        at(1, 21, 29),
        at(2, 1, 9),
    )
    elsewhere = apart._replace(path="b.ts")
    cut = mutants_typescript.pieces([elsewhere, apart, beside, deep, inner, outer])
    assert [piece.mutants for piece in cut] == [
        [outer],
        [inner, deep],
        [beside],
        [apart],
        [elsewhere],
    ]


def test_a_node_that_starts_where_another_does_is_inside_the_longer() -> None:
    """`f(...).g` over lines: the call begins where the whole does, and ends first."""
    whole = Mutant("a.ts", 1, 1, 3, 9, "MethodExpression", "f()")
    call = Mutant("a.ts", 1, 1, 2, 5, "CallExpression", ";")
    cut = mutants_typescript.pieces([call, whole])
    assert [piece.mutants for piece in cut] == [[whole], [call]]


def loc(line: int, column: int, end_line: int, end_column: int) -> dict[str, object]:
    """Spell a place as Babel does a node's `loc`.

    Returns:
        The place.

    """
    return {
        "start": {"line": line, "column": column},
        "end": {"line": end_line, "column": end_column},
    }


@pytest.mark.parametrize(
    ("shard", "ranges", "live"),
    [
        (
            "1/2",
            ["1:70-5:1", "3:10-3:42"],
            [(1, 70, 5, 1), (3, 10, 3, 42), (3, 19, 3, 27), (3, 35, 3, 40)],
        ),
        (
            "2/2",
            ["2:10-2:42", "4:10-4:42"],
            [
                *((2, 10, 2, 42), (2, 19, 2, 27), (2, 35, 2, 40)),
                *((4, 10, 4, 42), (4, 19, 4, 27), (4, 35, 4, 40)),
            ],
        ),
    ],
)
def test_each_shard_of_the_table_is_given_its_ranges_and_its_own_places(
    planted_state: Planted,
    shard: str,
    ranges: list[str],
    live: list[tuple[int, int, int, int]],
) -> None:
    """Columns the listing's less one, as StrykerJS reads both (#3121)."""
    planted_state.track(TABLE, SOURCE)
    planted_state.plant()
    planted_state.answers(recorded("table-listing"))
    planted_state.run_leg(MUTANTS_SHARD=shard)
    assert planted_state.given_config()["mutate"] == [
        f"{TABLE}:{run}" for run in ranges
    ]
    assert planted_state.given_config()["dealt"] == {
        str(Path.cwd() / TABLE): list(starmap(loc, live)),
    }


def test_a_place_its_site_excludes_is_not_live() -> None:
    """Line 9 of the recorded file: two strings excluded, the array is not."""
    listing = stryker_discover.read_listing(recorded("check-listing"))
    line = {mutant: why for mutant, why in listing.items() if mutant.line == 9}
    assert sorted(line.values(), key=str) == [None, "a log's words", "a log's words"]
    assert mutants_typescript.live_places(line) == {
        str(Path.cwd() / "src/check.ts"): [loc(9, 22, 9, 32)]
    }


def judged_as(planted: Planted, shard: str, name: str) -> tuple[list[str], list[int]]:
    """Judge a recorded run of `src/check.ts` as the shard it was.

    Returns:
        Each survivor's line, and the counts written: mutants, killed,
        survived and excluded.

    """
    planted.planted.write_text(json.dumps(recorded(name)))
    done, _ = planted.run_leg(MUTANTS_SHARD=shard)
    assert done.stderr.splitlines() == [RED_TAIL]
    named = [line for line in done.stdout.splitlines() if "survived: " in line]
    return named, [int(count) for count in planted.counts().split("\t")[1:5]]


def test_the_shards_verdicts_are_the_whole_runs(planted_state: Planted) -> None:
    """Two recorded shards of a file of calls, a throw and an exclusion (#3121)."""
    planted_state.track("src/check.ts", SOURCE)
    planted_state.plant()
    planted_state.answers(recorded("check-listing"))
    whole, counts = judged_as(planted_state, "1/1", "check-whole")
    first, one = judged_as(planted_state, "1/2", "check-1-of-2")
    second, two = judged_as(planted_state, "2/2", "check-2-of-2")
    assert counts == [33, 19, 12, 2]
    assert [a + b for a, b in zip(one, two, strict=True)] == counts
    assert sorted(first + second) == sorted(whole)


def test_a_shard_of_several_may_hold_no_mutant(planted_state: Planted) -> None:
    """Files with nothing to mutate, in one shard of several: zero, green."""
    planted_state.plant()
    done, _ = planted_state.run_leg(MUTANTS_SHARD="1/2")
    assert done.returncode == 0, done.stderr
    assert planted_state.counts() == "1/2\t0\t0\t0\t0\tshard\n"


# What a change adds, run in the gate (#2977, #2996): the leg under its
# gate task, on a change committed on origin/main's tip, the lines git's
# own and the test files a real vitest's.
GATE = "test:typescript-mutants"
GATED = f"{GATE}: typescript"
FIVE = "".join(f"export const n{n} = {n} + 1;\n" for n in range(1, 6))
TOLD = f"// Stryker disable next-line all: why\n{FIVE}"
VITEST_STUB = """#!/usr/bin/env bash
printf 'vitest %s\\n' "$*" >> "${PLANT_LOG}"
cat "${PLANT_FILES}"
"""
LISTED = "vitest list --filesOnly --json"
# The gate asks which files of the change the list holds, then their mutants.
GATE_SERVED = [SERVED, SERVED]


@pytest.fixture
def gated(planted_state: Planted, as_task: Callable[[str], None]) -> Planted:
    """Plant an adopting tree of two files as origin/main, no event named.

    Its vitest lists the four test files the recorded one did.

    Returns:
        The row's Planted.

    """
    as_task(GATE)
    planted_state.monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    planted_state.track("src/five.ts", FIVE)
    planted_state.track("src/told.ts", TOLD)
    planted_state.plant(*KILLED)
    planted_state.git("update-ref", "refs/remotes/origin/main", "HEAD")
    planted_state.command("vitest", VITEST_STUB)
    files = planted_state.tmp / "files.json"
    recorded = (PROBE / "vitest-list.json").read_text()
    files.write_text(recorded.replace("/probe", planted_state.tree.as_posix()))
    planted_state.monkeypatch.setenv("PLANT_FILES", str(files))
    return planted_state


def changing(gated: Planted, files: dict[str, str]) -> None:
    """Commit one change of some files."""
    for path, text in files.items():
        gated.track(path, text)
    gated.git("commit", "-q", "-m", "change")


def mutating(selection: str, tests: str) -> list[str]:
    """Spell the log of one gate shard's run.

    Returns:
        The calls: vitest's listing, StrykerJS's two, and the run.

    """
    return [
        LISTED,
        *GATE_SERVED,
        (
            f"stryker run stryker.config.json --inPlace --mutate {selection}"
            f" --testFiles {tests} {BOTH} --reporters json,progress-append-only"
        ),
    ]


EVERY_TEST = "slow/size.test.ts,unit/high.test.ts,unit/low.test.ts,unit/none.test.ts"


def kept(gated: Planted, shard: str = "1-of-1") -> dict[str, object]:
    """Read the result a gate shard kept for the verdict.

    Returns:
        The result, decoded.

    """
    path = gated.summary / f"typescript-{shard}.json"
    return decoded.as_object(decoded.load_json(path.read_bytes()), path.name)


def test_the_gate_hands_stryker_the_lines_the_change_adds(gated: Planted) -> None:
    """One range per run of added lines, from a real diff, and no judgement.

    A changed file `mutate` does not name, and an untouched one, are not
    mutated. What StrykerJS listed and reported is kept as it wrote it.
    """
    five = FIVE.replace("n2 = 2", "n2 = 20").replace("n4 = 4", "n4 = 40")
    five = five.replace("n5 = 5", "n5 = 50")
    changing(gated, {"src/five.ts": five, "test/five.ts": "x\n"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert log == mutating("src/five.ts:2-2,src/five.ts:4-5", EVERY_TEST)
    first, *rest = done.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert rest == [
        f"{GATED}: shard 1/1: 4 of 4 test files",
        f"{GATED}: shard 1/1: 2 mutants listed",
    ]
    assert kept(gated) == {
        "listing": listing_of(*KILLED),
        "report": report(*KILLED),
        "capped": 0,
        "left": [],
    }


@pytest.mark.parametrize(
    ("shard", "tests"),
    [
        ("1/2", "slow/size.test.ts,unit/low.test.ts"),
        ("2/2", "unit/high.test.ts,unit/none.test.ts"),
        ("4/4", "unit/none.test.ts"),
    ],
)
def test_every_gate_shard_mutates_the_same_under_its_own_tests(
    gated: Planted, shard: str, tests: str
) -> None:
    """The same `--mutate` in each, and shard k/n's every n-th test file (#2996)."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n", "src/[id].ts": SOURCE})
    done, log = gated.run_leg("gate", MUTANTS_SHARD=shard)
    assert done.returncode == 0, done.stderr
    assert log == mutating("src/\\[id\\].ts:1-1,src/add.ts:2-2", tests)
    assert kept(gated, shard.replace("/", "-of-"))["report"] == report(*KILLED)


def test_a_shard_keeps_whether_the_memory_cap_ended_any_of_it(gated: Planted) -> None:
    """The verdict is another job's, and the cap's file is gone by then (#3211)."""
    gated.caps.ended = "stryker\n"
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, _ = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert kept(gated)["capped"] == 1


def test_a_test_file_is_named_literally(gated: Planted) -> None:
    """`--testFiles` reads globs too, so `[id]` is escaped as in `--mutate`."""
    listed = [{"file": f"{gated.tree.as_posix()}/unit/[id].test.ts"}]
    (gated.tmp / "files.json").write_text(json.dumps(listed))
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert log == mutating("src/add.ts:2-2", "unit/\\[id\\].test.ts")


def test_a_gate_shard_with_no_test_file_runs_nothing(gated: Planted) -> None:
    """More shards than test files: the listing is kept, and no report."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, log = gated.run_leg("gate", MUTANTS_SHARD="5/5")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == [
        f"{GATED}: shard 5/5: 0 of 4 test files",
        f"{GATED}: shard 5/5: 2 mutants listed",
        f"{GATED}: shard 5/5: nothing to run",
    ]
    assert log == [LISTED, *GATE_SERVED]
    assert kept(gated, "5-of-5") == {
        "listing": listing_of(*KILLED),
        "report": None,
        "capped": 0,
        "left": [],
    }


def test_a_change_that_lists_no_mutant_runs_no_test(gated: Planted) -> None:
    """A comment's line in a mutated file: listed, and StrykerJS never run."""
    gated.listed()
    changing(gated, {"src/add.ts": f"// why\n{SOURCE}"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == [
        f"{GATED}: shard 1/1: 4 of 4 test files",
        f"{GATED}: shard 1/1: 0 mutants listed",
        f"{GATED}: shard 1/1: nothing to run",
    ]
    assert log == [LISTED, *GATE_SERVED]
    assert kept(gated) == {"listing": {}, "report": None, "capped": 0, "left": []}


def test_a_survivor_is_no_red_in_a_gate_shard(gated: Planted) -> None:
    """Another shard's tests may kill it, so this one keeps it and says nothing."""
    gated.planted.write_text(json.dumps(report(mutant("Survived", 7))))
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, _ = gated.run_leg("gate")
    assert (done.returncode, done.stderr) == (0, "")
    assert kept(gated)["report"] == report(mutant("Survived", 7))


def test_a_gate_run_no_test_reached_keeps_no_report(gated: Planted) -> None:
    """StrykerJS exits 0 and writes none: null, for the verdict to read (#2996)."""
    gated.planted.write_text("")
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, _ = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert kept(gated)["report"] is None


def test_a_failing_stryker_keeps_no_result(gated: Planted) -> None:
    """A run that judged nothing is red here, and missing in the verdict."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, _ = gated.run_leg("gate", PLANT_STATUS="1", PLANT_OUTPUT="no tests")
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        f"{GATED}: StrykerJS exited 1 — nothing judged; its output:",
        "    no tests",
    ]
    assert not gated.summary.exists()


def test_a_gate_shard_that_leaves_the_tree_changed_keeps_its_result(
    gated: Planted,
) -> None:
    """Red for the tree, and the verdict still reads what it ran."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, _ = gated.run_leg("gate", PLANT_DIRTY=str(gated.tree / "src/add.ts"))
    assert done.returncode == 1
    assert f"{GATED}: left changed after the run:  M src/add.ts" in done.stderr
    assert kept(gated)["report"] == report(*KILLED)


@pytest.mark.parametrize("command", ["vitest", "stryker"])
def test_a_gate_shard_that_lists_nothing_is_red(gated: Planted, command: str) -> None:
    """No list of the tests, or none of the mutants: red, and no run."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    gated.command(command, "#!/usr/bin/env bash\nexit 3\n")
    done, _ = gated.run_leg("gate")
    assert done.returncode == 1
    said = {
        "vitest": (
            "`node_modules/.bin/vitest list --filesOnly --json` failed (exit 3),"
            " so the share cannot be listed"
        ),
        "stryker": (
            "`node_modules/.bin/stryker serve stdio` did not list the mutants:"
            " it ended before it answered"
        ),
    }
    assert done.stderr == f"{GATED}: {said[command]}\n"
    assert not gated.summary.exists()


def test_a_gate_shard_with_nowhere_to_keep_its_result_is_red(gated: Planted) -> None:
    """MUTANTS_SUMMARY_DIR empty: refused before anything runs."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    done, log = gated.run_leg("gate", MUTANTS_SUMMARY_DIR="")
    assert (done.returncode, log) == (1, [])
    assert done.stderr == (
        f"{GATED}: MUTANTS_SUMMARY_DIR names no directory to keep this shard's"
        " result in\n"
    )


def test_a_change_adding_no_line_to_mutate_runs_nothing(gated: Planted) -> None:
    """Only a file outside `mutate`: green, no test run, and an empty result."""
    gated.listed()
    changing(gated, {"README.md": "words\n"})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == [
        f"{GATED}: shard 1/1: 4 of 4 test files",
        f"{GATED}: shard 1/1: 0 mutants listed",
        f"{GATED}: shard 1/1: nothing to run",
    ]
    assert log == [LISTED, *GATE_SERVED]
    assert kept(gated) == {"listing": {}, "report": None, "capped": 0, "left": []}


def test_the_gate_judges_the_first_thousand_added_lines(
    gated: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """1,001 added lines: 1,000 are handed over and the last is named (#2996).

    The files are cut in path order, and the run that crosses the cap is
    cut at it.
    """
    changing(gated, {"src/a.ts": "a;\n" * 600, "src/b.ts": "b;\n" * 401})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert log == mutating("src/a.ts:1-600,src/b.ts:1-400", EVERY_TEST)
    assert kept(gated)["left"] == ["src/b.ts:401-401"]
    page = gated.tmp / "page"
    gated.monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    assert mutants_typescript.main(["verdict", str(gated.summary)]) == 0
    said = "left to the weekly run: src/b.ts:401-401"
    assert capfd.readouterr().out.splitlines()[0] == f"{GATED}: {said}"
    assert page.read_text() == f"- `{said}`\n"


@pytest.mark.parametrize(
    ("lines", "judged", "left"),
    [
        ({"a": [range(1, 1001)]}, {"a": [range(1, 1001)]}, {}),
        (
            {"a": [range(1, 1001)], "b": [range(3, 5), range(9, 10)]},
            {"a": [range(1, 1001)]},
            {"b": [range(3, 5), range(9, 10)]},
        ),
        (
            {"a": [range(1, 3), range(10, 1100)], "b": [range(1, 2)]},
            {"a": [range(1, 3), range(10, 1008)]},
            {"a": [range(1008, 1100)], "b": [range(1, 2)]},
        ),
    ],
    ids=["at-the-cap", "whole-runs-left", "a-run-cut"],
)
def test_the_cap_cuts_in_order(
    lines: dict[str, list[range]],
    judged: dict[str, list[range]],
    left: dict[str, list[range]],
) -> None:
    """The first 1,000 lines, and every line after them, none twice."""
    assert mutants_typescript.capped(lines) == (judged, left)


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
    """Its lines are in no file of `mutate`: StrykerJS runs nothing (#3059)."""
    gated.listed()
    changing(gated, {path: text})
    done, log = gated.run_leg("gate")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == f"{GATED}: shard 1/1: nothing to run"
    assert log == [LISTED, *GATE_SERVED]


# The listing before more than one runner starts (#3115).
def counting(gated: Planted) -> tuple[Done, list[str], str]:
    """Run `listing`, as the gate's listing job does.

    Returns:
        Its status and output, the stub's calls, and the step's outputs.

    """
    output = gated.tmp / "output"
    output.touch()
    done, log = gated.run_leg("listing", GITHUB_OUTPUT=str(output))
    return done, log, output.read_text()


def test_the_listing_counts_the_probes_mutants(gated: Planted) -> None:
    """What StrykerJS 10.1.1 listed of the probe: 36, and no test is listed or run."""
    recorded = decoded.as_object(
        decoded.load_json((PROBE / "typescript-1-of-4.json").read_bytes()), "result"
    )
    gated.answers(recorded["listing"])
    listed = decoded.as_object(recorded["listing"], "listing")
    changing(gated, dict.fromkeys(listed, SOURCE))
    done, log, output = counting(gated)
    assert (done.returncode, done.stderr) == (0, "")
    first, *rest = done.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert rest == [f"{GATED}: 36 mutants listed"]
    assert output == "mutants=36\n"
    assert log == GATE_SERVED


def test_the_listing_of_lines_that_hold_no_mutant_is_none(gated: Planted) -> None:
    """A comment's line in a mutated file: 0, for which no runner starts."""
    gated.listed()
    changing(gated, {"src/add.ts": f"// why\n{SOURCE}"})
    done, _, output = counting(gated)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == [f"{GATED}: 0 mutants listed"]
    assert output == "mutants=0\n"


def test_a_listing_of_none_names_what_the_cap_left_out(gated: Planted) -> None:
    """No verdict runs to name it (#3115); with a mutant, the verdict does."""
    changing(gated, {"src/a.ts": "//\n" * 1001})
    page = gated.tmp / "page"
    gated.monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    done, _, _ = counting(gated)
    assert done.stdout.splitlines()[1:] == [f"{GATED}: 2 mutants listed"]
    assert not page.exists()
    gated.listed()
    done, _, _ = counting(gated)
    said = "left to the weekly run: src/a.ts:1001-1001"
    assert done.stdout.splitlines()[1:] == [
        f"{GATED}: 0 mutants listed",
        f"{GATED}: {said}",
    ]
    assert page.read_text() == f"- `{said}`\n"


def test_the_listing_and_the_gate_ask_for_the_same_lines(gated: Planted) -> None:
    """Both ask about the files, then the first 1,000 added lines, no more."""
    changing(gated, {"src/a.ts": "a;\n" * 600, "src/b.ts": "b;\n" * 401})
    asked = asking(gated)
    counting(gated)
    gated.run_leg("gate")
    lines = {"src/a.ts": [range(1, 601)], "src/b.ts": [range(1, 401)]}
    assert asked == [(WRITTEN, dict.fromkeys(lines, ())), (OWN, lines)] * 2


def test_a_listing_stryker_does_not_give_is_red(gated: Planted) -> None:
    """Refused, and no count is written for a runner to start by."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    gated.command("stryker", "#!/usr/bin/env bash\nexit 3\n")
    done, _, output = counting(gated)
    assert (done.returncode, output) == (1, "")
    assert done.stderr == (
        f"{GATED}: `node_modules/.bin/stryker serve stdio` did not list the"
        " mutants: it ended before it answered\n"
    )


def test_the_listing_holds_the_tree_as_the_leg_does(gated: Planted) -> None:
    """A tree the runners would refuse is red before one starts."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    (gated.tree / "src" / "add.ts").write_text("mutated\n")
    done, log, output = counting(gated)
    assert (done.returncode, log, output) == (1, [], "")
    assert f"{GATED}: uncommitted:  M src/add.ts" in done.stderr


def test_the_listing_skips_clean_where_the_leg_does(gated: Planted) -> None:
    """Not adopted: said as the leg says it, and nothing listed."""
    gated.git("rm", "-q", "stryker.config.json")
    done, log, output = counting(gated)
    assert (done.returncode, log, output) == (0, [], "")
    assert done.stdout == f"{GATED}: no stryker.config.json tracked, skipped\n"


# The disable comments that hide no mutant (#3154), from the recorded exchange.
class Exchange:
    """The recorded listings, answered to the config each was asked under."""

    def __init__(self, planted: Planted) -> None:
        """Read the recording, and answer in the server's place."""
        kept = decoded.as_object(decoded.load_json(COMMENTS.read_bytes()), "it")
        self.sources = {
            path: decoded.as_str(text, path)
            for path, text in decoded.as_object(kept["sources"], "sources").items()
        }
        self.log = decoded.as_str(kept["log"], "log")
        self.answers = [
            decoded.as_object(answer, "an answer")
            for answer in decoded.as_array(kept["answers"], "answers")
        ]
        # What each listing for the comments was told to blank, by file.
        self.asked: list[tuple[list[str] | None, dict[str, object]]] = []
        planted.monkeypatch.setattr(stryker_discover, "discover", self.discover)

    def discover(
        self, stryker: str, config: str, selection: Selection | None
    ) -> Discovered:
        """Answer as StrykerJS did, for every file where none is named.

        Returns:
            The `files` recorded for what the config blanks, and what the
            plugin noted of each file asked about.

        """
        among = [*self.sources] if selection is None else [*selection]
        assert stryker == "node_modules/.bin/stryker"
        running = decoded.as_object(decoded.json_file(Path(config)), "config")
        here = Path.cwd().as_posix()
        blanked: dict[str, object] = {}
        if "comments" in running:
            assert running["ignorers"] == ["comments"]
            told = decoded.as_object(running["comments"], "comments")
            blanked = {
                path.replace(here, "/probe"): index for path, index in told.items()
            }
            self.asked.append((None if selection is None else among, blanked))
            # Whole files, whatever lines a change touched.
            assert not any((selection or {}).values())
        files = {
            path: listed
            for path in among
            if (listed := self.listed(path, blanked.get(f"/probe/{path}")))
        }
        log = "".join(
            line
            for line in self.log.splitlines(keepends=True)
            if any(f"/probe/{path}" in line for path in among)
        )
        return stryker_discover.Discovered(files, log.replace("/probe", here))

    def listed(self, path: str, index: object) -> object:
        """Find what StrykerJS listed of a file, one comment of it blanked.

        Returns:
            Its mutants, or None where it holds none.

        """
        answer = next(
            one
            for one in self.answers
            if decoded.as_object(one["blanked"], "it").get(f"/probe/{path}") == index
        )
        return decoded.as_object(answer["files"], "files").get(path)


STALE = "removing this comment alone changes no mutant"


def population(*among: str) -> mutants_typescript.Population:
    """List the adopting tree's files, or some of them.

    Returns:
        What StrykerJS read of them.

    """
    config = mutants_typescript.settings(OWN)
    return mutants_typescript.population(config, among or None)


@pytest.fixture
def exchange(planted_state: Planted) -> Exchange:
    """Plant the recorded files, adopted, and answer as StrykerJS did.

    Returns:
        The exchange.

    """
    recorded = Exchange(planted_state)
    for path, text in recorded.sources.items():
        planted_state.track(path, text)
    planted_state.git("rm", "-q", "--cached", "src/add.ts")
    planted_state.plant()
    return recorded


def test_only_a_comment_that_hides_no_mutant_is_stale(exchange: Exchange) -> None:
    """Every comment StrykerJS parsed is asked about, one of a file at a time.

    Over a mutant, stacked, before a blank line, over a call whose mutant
    leaves the listing and over the first import: none is stale. One that
    names another mutator, one that leads no node and one over a file's
    types are. The words in a string and in a template are no comment.
    """
    files = [*exchange.sources]
    refused = mutants_typescript.stale(population())
    assert [(str(one), one.subject) for one in refused] == [
        (f"src/bare.ts:1: {STALE}", "typescript"),
        (f"src/stale.ts:2: {STALE}", "typescript"),
        (f"src/stale.ts:5: {STALE}", "typescript"),
    ]
    bare, imports, sound, two, _ = files
    assert exchange.asked == [
        (None, {}),
        (
            [bare, imports, sound, two],
            {f"/probe/{path}": 0 for path in (bare, imports, sound, two)},
        ),
        ([sound, two], {f"/probe/{path}": 1 for path in (sound, two)}),
        *(([sound], {f"/probe/{sound}": index}) for index in (2, 3, 4)),
    ]


def test_a_comment_another_would_stand_in_for_is_the_stale_one(
    exchange: Exchange,
) -> None:
    """Two over one mutant: StrykerJS takes the last, so the first hides none.

    Blanking the last leaves the mutant excluded for the first's reason,
    which is a change: one of the two is red, never both.
    """
    path = "src/sound.ts"

    def listed(reason: str) -> dict[str, object]:
        return listing_of(mutant("Ignored", 6, reason=reason)) | {path: {"mutants": []}}

    exchange.log = (
        '02:57:09 (9870) WARN comments {"lines":[4,5],"path":"/probe/src/add.ts"}\n'
    )
    exchange.answers = [
        {"blanked": {}, "files": listed("last")},
        {"blanked": {"/probe/src/add.ts": 0}, "files": listed("last")},
        {"blanked": {"/probe/src/add.ts": 1}, "files": listed("first")},
    ]
    refused = mutants_typescript.stale(population("src/add.ts"))
    assert [str(one) for one in refused] == [f"src/add.ts:4: {STALE}"]


def test_no_file_that_holds_a_comment_asks_nothing(exchange: Exchange) -> None:
    """No listing is made for files of none, or for no file."""
    held: list[dict[str, list[int]]] = [{}, {"src/bare.ts": []}]
    for comments in held:
        files = mutants_typescript.Population({}, comments)
        assert mutants_typescript.stale(files) == []
    assert exchange.asked == []


@pytest.mark.parametrize(
    ("logged", "why"),
    [
        (
            "ProjectReader /probe/src/sound.ts",
            (
                "StrykerJS lists mutants of src/sound.ts, and the belt's plugin"
                " noted nothing of it"
            ),
        ),
        ('comments ["/probe/src/bare.ts"]', "a plugin's note is not an object"),
        (
            'comments {"path":"/probe/src/bare.ts"}',
            "what the plugin read of src/bare.ts is not a list",
        ),
        (
            'comments {"lines":["1"],"path":"/probe/src/bare.ts"}',
            "a comment's line in src/bare.ts is not an integer",
        ),
        (
            'comments {"lines":[1],"path":["/probe/src/bare.ts"]}',
            "a plugin's note's path is not a string",
        ),
    ],
    ids=["nothing", "no-object", "no-lines", "no-line", "no-path"],
)
def test_a_plugin_that_does_not_say_what_it_read_is_red(
    exchange: Exchange, logged: str, why: str
) -> None:
    """Of a StrykerJS that logs another way: refused by name, never passed."""
    exchange.log = f"02:57:09 (9870) WARN {logged}\n"
    with pytest.raises(findings.RefusedError) as raised:
        population("src/bare.ts", "src/sound.ts")
    assert str(raised.value) == why


@pytest.mark.parametrize(
    ("shard", "asked", "stale"),
    [
        ("1/5", "src/bare.ts", ["src/bare.ts:1"]),
        ("3/5", "src/sound.ts", []),
        ("4/5", "src/stale.ts", ["src/stale.ts:2", "src/stale.ts:5"]),
    ],
)
def test_a_weekly_shard_asks_about_its_own_share_of_the_files(
    planted_state: Planted,
    exchange: Exchange,
    shard: str,
    asked: str,
    stale: list[str],
) -> None:
    """Shared out by themselves: the first holds no mutant, so it is in no piece."""
    planted_state.planted.write_text("")
    done, _ = planted_state.run_leg(MUTANTS_SHARD=shard)
    assert done.returncode == 1
    whole, *blanking = exchange.asked
    assert whole == (None, {})
    assert {path for files, _ in blanking for path in files or []} == {asked}
    assert done.stderr.splitlines() == [
        *(f"{LABEL}: {where}: {STALE}" for where in stale),
        RED_TAIL,
    ]


def test_a_stale_comment_is_red_where_nothing_else_is(
    planted_state: Planted, exchange: Exchange
) -> None:
    """A shard with nothing to run: the comment alone, headed by the leg's label."""
    exchange.answers = [one | {"files": {}} for one in exchange.answers]
    planted_state.monkeypatch.setenv("MUTANTS_SHARD", "1/5")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main([])
    assert raised.value.message == LABEL
    assert planted_state.counts() == "1/5\t0\t0\t0\t0\tshard\n"


def test_a_stale_comment_and_a_failing_stryker_are_both_said(
    planted_state: Planted, exchange: Exchange
) -> None:
    """The comment does not hide the run that judged nothing (#2500)."""
    assert exchange.asked == []
    done, _ = planted_state.run_leg(MUTANTS_SHARD="1/5", PLANT_STATUS="3")
    assert done.stderr.splitlines() == [
        f"{LABEL}: src/bare.ts:1: {STALE}",
        f"{LABEL}: StrykerJS exited 3 — nothing judged; its output:",
    ]


BARE = "src/bare.ts"


@pytest.fixture(params=["a comment added", "the code under it deleted"])
def stranding(request: pytest.FixtureRequest, gated: Planted) -> Exchange:
    """Commit a change that strands a comment, and holds no mutant.

    Returns:
        The exchange.

    """
    exchange = Exchange(gated)
    text = exchange.sources[BARE]
    comment, _, types = text.partition("\n")
    assert comment.startswith("// Stryker disable")
    before = {"a comment added": types}.get(
        request.param, f"{text}export const n = 1;\n"
    )
    gated.track(BARE, before)
    gated.git("commit", "-q", "-m", "before")
    gated.git("update-ref", "refs/remotes/origin/main", "HEAD")
    changing(gated, {BARE: text})
    return exchange


def test_the_listing_is_red_on_a_comment_the_change_strands(
    gated: Planted, stranding: Exchange
) -> None:
    """By its own name, and the count is written: no runner starts (#3154)."""
    done, log, output = counting(gated)
    assert done.returncode == 1
    assert done.stderr == f"{GATED}: {BARE}:1: {STALE}\n"
    assert (log, output) == ([], "mutants=0\n")
    assert stranding.asked == [([BARE], {}), ([BARE], {f"/probe/{BARE}": 0})]


def test_the_listings_refusals_are_one_group_named_for_the_leg(
    gated: Planted, stranding: Exchange
) -> None:
    """Headed by the leg's label, as every other step's are."""
    gated.monkeypatch.setenv("GITHUB_OUTPUT", str(gated.tmp / "output"))
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main(["listing"])
    assert raised.value.message == GATED
    assert stranding.asked


def test_the_one_gate_runner_is_red_on_it_and_keeps_its_result(
    gated: Planted, stranding: Exchange
) -> None:
    """No listing runs before one runner, so it asks for itself."""
    done, _ = gated.run_leg("gate")
    assert done.returncode == 1
    assert done.stderr == f"{GATED}: {BARE}:1: {STALE}\n"
    assert kept(gated) == {"listing": {}, "report": None, "capped": 0, "left": []}
    assert len(stranding.asked) == len(["as written", "blanked"])


def test_one_gate_runner_of_several_asks_nothing(
    gated: Planted, stranding: Exchange
) -> None:
    """The listing before them did: it asks which files, and blanks nothing."""
    done, _ = gated.run_leg("gate", MUTANTS_SHARD="1/2")
    assert (done.returncode, done.stderr) == (0, "")
    assert stranding.asked == [([BARE], {})]


# The verdict over every gate runner (#2996), from the recorded results.
def probed(tmp_path: Path) -> Path:
    """Copy the four recorded results, for a row to plant in.

    They were recorded before a result said what the memory cap ended, which
    was nothing (#3211).

    Returns:
        Their directory.

    """
    found = tmp_path / "results"
    found.mkdir()
    for path in PROBE.glob("typescript-*.json"):
        held = decoded.as_object(decoded.load_json(path.read_bytes()), path.name)
        (found / path.name).write_text(json.dumps(held | {"capped": 0}))
    return found


def edited(path: Path, old: str, new: str) -> None:
    """Change one place of a recorded result, which holds it."""
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def judged(found: Path, capfd: pytest.CaptureFixture[str]) -> Done:
    """Judge a directory of results, as the gate's verdict job does.

    Returns:
        The run.

    """
    status = launcher.ended(lambda: mutants_typescript.main(["verdict", str(found)]))
    return Done(status, *capfd.readouterr())


def test_the_merged_verdict_is_the_whole_runs(tmp_path: Path) -> None:
    """Four shards of the tests class every mutant as one whole run did."""
    results = mutants_typescript.gathered(str(probed(tmp_path)))
    listing = results[0].listing
    whole = mutants_typescript.read_report(
        decoded.load_json((PROBE / "whole-report.json").read_bytes()), "whole", 0
    )
    merged = mutants_typescript.classify(listing, [result.report for result in results])
    assert merged == mutants_typescript.classify(listing, [whole])
    assert (merged.total, merged.killed, merged.excluded) == (36, 21, 1)
    assert (len(merged.survived), len(merged.not_covered)) == (8, 6)


def test_the_verdict_names_a_survivor_with_every_shards_tests(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Printed as the weekly run prints one, the tests of both shards under it."""
    done = judged(probed(tmp_path), capfd)
    assert done.returncode == 1
    lines = done.stdout.splitlines()
    assert lines[:3] == [
        f"{LABEL}: survived: src/grade.ts:2:7: EqualityOperator: score <= 0",
        "    tests ran: unit/high.test.ts: a high score",
        "    tests ran: unit/low.test.ts: a low score",
    ]
    assert f"{LABEL}: not covered: src/lone.ts:1:55: ArithmeticOperator: a - b" in lines
    assert lines[-2:] == [
        (
            f"{LABEL}: 36 mutants, 21 killed, 8 survived, 6 not covered,"
            " 0 not viable, 1 excluded"
        ),
        *at_limit(21),
    ]
    assert done.stderr == f"{RED_TAIL}\n"


PLACE = Mutant("a.ts", 1, 2, 3, 4, "BlockStatement", "{}")
WHERE = "a.ts:1:2: BlockStatement: {}"
# What StrykerJS 10.2.0 says of a run that failed outside a test, more than
# a line long (vitest-test-runner.ts), and of a mutator its config leaves out
# (babel-transformer.ts), each read from its source.
CRASH = "An error occurred outside of a test run: /w/a.test.ts: no such module"
CRASHED = f"{CRASH}\nCannot find package 'b'"
EXCLUDED = 'Ignored because of excluded mutation "BlockStatement"'
# What it says of a runner a signal ended, each of three times (10.2.0,
# retry-rejected-decorator.js, child-process-proxy.js; measured on #3211).
ENDED = (
    "Test runner crashed. Tried twice to restart it without any luck. Last time"
    " the error message was: Error: Child process [pid 2596] exited unexpectedly"
    " with exit code null (SIGKILL). Last part of stdout and stderr was:\n\tat -= 1"
)


@pytest.mark.parametrize(
    ("reason", "statuses", "want"),
    [
        (None, ["Survived", "Killed"], {"killed": 1}),
        (None, ["Timeout", "Killed"], {"killed": 1}),
        (
            None,
            ["Timeout", "NoCoverage"],
            {
                "killed": 1,
                "timed_out": ["a.ts:1:2 BlockStatement: its time limit ended it"],
            },
        ),
        (None, ["RuntimeError", "Killed"], {"killed": 1}),
        (None, [CAPPED, "Killed"], {"killed": 1}),
        (
            None,
            ["Timeout", CAPPED, "Survived"],
            {"killed": 1, "at_cap": ["a.ts:1:2 BlockStatement"]},
        ),
        (
            None,
            ["Survived", "RuntimeError"],
            {"unjudged": [f"RuntimeError: {WHERE} — no reason given"]},
        ),
        (
            "why",
            ["Pending", "New"],
            {"unjudged": [f"New, Pending: {WHERE} — no reason given"]},
        ),
        (
            None,
            ["NoCoverage", "Survived", "Survived"],
            {"survived": [mutants_typescript.Survivor(WHERE, ("t1", "t2"))]},
        ),
        ("why", ["Ignored", "Ignored"], {"excluded": 1}),
        ("why", [], {"excluded": 1}),
        ("why", ["CompileError"], {"excluded": 1}),
        (" ", ["Ignored"], {"red": [f"excluded without a reason: {WHERE}"]}),
        (
            "Ignored using a comment",
            [],
            {"red": [f"excluded without a reason: {WHERE}"]},
        ),
        (
            None,
            ["Ignored", "NoCoverage"],
            {
                "unjudged": [
                    f"Ignored, and no site excludes it: {WHERE} — no reason given"
                ]
            },
        ),
        (None, ["NoCoverage", "CompileError"], {"not_viable": 1}),
        (None, ["NoCoverage", "NoCoverage"], {"not_covered": [WHERE]}),
        (None, [], {"not_covered": [WHERE]}),
    ],
)
def test_the_first_class_that_holds_is_the_mutants(
    reason: str | None, statuses: list[str], want: dict[str, object]
) -> None:
    """One mutant, and what each of several runs made of it, in the order ruled."""
    reports = [
        [(PLACE, Outcome(status, (f"t{index}",) if status == "Survived" else ()))]
        for index, status in enumerate(statuses)
    ]
    verdict = mutants_typescript.classify({PLACE: reason}, reports)
    unclassed: dict[str, object] = {
        "total": 1,
        "killed": 0,
        "excluded": 0,
        "not_viable": 0,
        "at_cap": [],
        "timed_out": [],
        "survived": [],
        "not_covered": [],
        "unjudged": [],
        "red": [],
    }
    assert vars(verdict) == unclassed | want


@pytest.mark.parametrize(
    ("outcomes", "want"),
    [
        ([("RuntimeError", CRASHED)], f"RuntimeError: {WHERE} — {CRASH}"),
        (
            [("Pending", None), ("RuntimeError", CRASHED)],
            f"Pending, RuntimeError: {WHERE} — {CRASH}",
        ),
        (
            [("Survived", "not its reason"), ("RuntimeError", CRASHED)],
            f"RuntimeError: {WHERE} — {CRASH}",
        ),
        (
            [("NoCoverage", "not its reason"), ("Ignored", EXCLUDED)],
            f"Ignored, and no site excludes it: {WHERE} — {EXCLUDED}",
        ),
    ],
    ids=["runtime-error", "the-one-that-gives-one", "never-a-judged-ones", "ignored"],
)
def test_a_mutant_that_was_not_judged_says_why(
    outcomes: list[tuple[str, str | None]], want: str
) -> None:
    """The first line of the first reason an outcome of its status gives (#3209)."""
    reports = [[(PLACE, Outcome(status, (), why))] for status, why in outcomes]
    verdict = mutants_typescript.classify({PLACE: None}, reports)
    assert verdict.unjudged == [want]


def test_a_runner_the_memory_cap_killed_killed_its_mutant(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """In the shard whose session the cap ended part of, and in no other (#3211)."""
    found = probed(tmp_path)
    failed = f'"RuntimeError", "statusReason": {json.dumps(ENDED)}'
    edited(found / "typescript-1-of-4.json", '"Survived"', failed)
    before = judged(found, capfd)
    assert before.stderr.splitlines()[0] == (
        f"{LABEL}: not judged: RuntimeError: src/size.ts:2:7:"
        f" ConditionalExpression: false — {ENDED.splitlines()[0]}"
    )
    edited(found / "typescript-1-of-4.json", '"capped": 0', '"capped": 1')
    out = judged(found, capfd).stdout.splitlines()
    assert f"{LABEL}: ended by the memory cap: src/size.ts:2:7" in "\n".join(out)
    assert out[-1].endswith(" 1 of them the memory cap, with no test failed")


@pytest.mark.parametrize(
    ("status", "reason", "capped", "want"),
    [
        ("RuntimeError", "ENDED", 1, "ended by the memory cap"),
        ("RuntimeError", "ENDED", 0, "RuntimeError"),
        ("RuntimeError", "CRASHED", 1, "RuntimeError"),
        ("RuntimeError", None, 1, "RuntimeError"),
        ("Survived", "ENDED", 1, "Survived"),
    ],
    ids=["the cap", "no cap ended", "another crash", "no reason", "another status"],
)
def test_a_crash_by_the_kernels_signal_is_the_caps_where_it_ended_anything(
    status: str, reason: str | None, capped: int, want: str
) -> None:
    """Two facts: the run was ended in part, and this runner by a kill (#3211)."""
    why = {"ENDED": ENDED, "CRASHED": CRASHED, None: None}[reason]
    found = report(mutant(status, 3, reason=why))
    ((_, outcome),) = mutants_typescript.read_report(found, "here", capped)
    assert (outcome.status, outcome.reason) == (want, why)


def test_a_replacement_of_several_lines_is_named_by_its_first() -> None:
    """What StrykerJS 10.2.0 leaves of `rows.map(...).sort()`: one line of it."""
    replacement = "rows.map(r => {\n  a(r);\n  return r;\n})"
    mutant = Mutant("a.ts", 1, 2, 3, 4, "MethodExpression", replacement)
    said = "a.ts:1:2: MethodExpression: rows.map(r => {"
    assert mutants_typescript.site(mutant) == said


def test_a_runner_that_could_not_judge_a_mutant_no_other_killed_is_red(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A RuntimeError planted over a recorded survivor: not judged, by name."""
    found = probed(tmp_path)
    failed = f'"RuntimeError", "statusReason": {json.dumps(CRASHED)}'
    edited(found / "typescript-1-of-4.json", '"Survived"', failed)
    done = judged(found, capfd)
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: not judged: RuntimeError: src/size.ts:2:7:"
            f" ConditionalExpression: false — {CRASH}"
        ),
        RED_TAIL,
    ]


def test_a_timed_out_mutant_is_named_with_what_ended_it(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Planted over three recorded survivors: killed, and counted apart (#3154).

    A hit limit's words where StrykerJS gives them and the clock where it
    gives none. The third is one that the next runner's tests killed.
    """
    found = probed(tmp_path)
    status, hits = '"status": "Survived"', "Hit limit reached (501/500)"
    timeout = '"status": "Timeout"'
    edited(found / "typescript-1-of-4.json", status, timeout)
    reasoned = f'{timeout}, "statusReason": "{hits}"'
    edited(found / "typescript-1-of-4.json", status, reasoned)
    edited(found / "typescript-2-of-4.json", status, timeout)
    done = judged(found, capfd)
    assert done.returncode == 1
    assert done.stdout.splitlines()[-4:] == [
        (
            f"{LABEL}: 36 mutants, 23 killed, 6 survived, 6 not covered,"
            " 0 not viable, 1 excluded"
        ),
        *at_limit(
            23,
            "src/size.ts:2:7 ConditionalExpression: its time limit ended it",
            f"src/size.ts:2:7 EqualityOperator: {hits}",
        ),
    ]


def test_a_missing_runner_is_red_and_nothing_is_judged(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its share of the tests is not there, so no survivor is named."""
    found = probed(tmp_path)
    (found / "typescript-2-of-4.json").unlink()
    done = judged(found, capfd)
    want = f"{LABEL}: runner 2/4 wrote no result\n"
    assert done == Done(1, "", want)


def test_a_count_of_three_digits_is_a_runners(tmp_path: Path) -> None:
    """The most a name can hold: each of the others is missed by name (#3661)."""
    (tmp_path / "typescript-1-of-999.json").write_text(
        mutants_typescript.result({}, None, 0, [])
    )
    assert words(lambda: mutants_typescript.gathered(str(tmp_path))) == [
        f"runner {k}/999 wrote no result" for k in range(2, 1000)
    ]


def test_no_result_at_all_is_red(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every runner died, or nothing came down: red, never a clean verdict."""
    (tmp_path / "typescript.tsv").touch()
    for found in (tmp_path, tmp_path / "none"):
        want = f"{LABEL}: no runner wrote a result in {found}\n"
        assert judged(found, capfd) == Done(1, "", want)


@pytest.mark.parametrize("name", ["5-of-3", "1-of-0", "0-of-2", "1-of-1000"])
def test_a_name_that_is_no_runners_is_no_result(
    name: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Runner k of n is one of n, and a matrix has 256 at most (#3661)."""
    (tmp_path / f"typescript-{name}.json").write_text("{}")
    want = f"{LABEL}: no runner wrote a result in {tmp_path}\n"
    assert judged(tmp_path, capfd) == Done(1, "", want)


@pytest.mark.parametrize(
    ("old", "new"),
    [('"a - b"', '"a * b"'), ('"left": []', '"left": ["src/a.ts:1-2"]')],
    ids=["a-mutant", "a-range-left"],
)
def test_runners_that_listed_different_mutants_are_red(
    old: str, new: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """They did not mutate one tree, so no merge of them is a verdict."""
    found = probed(tmp_path)
    edited(found / "typescript-3-of-4.json", old, new)
    want = f"{LABEL}: runner 3/4 did not list the mutants runner 1/4 did\n"
    assert judged(found, capfd) == Done(1, "", want)


def test_every_refusal_of_the_runners_is_said(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A missing runner does not hide a differing one (#2500)."""
    found = probed(tmp_path)
    (found / "typescript-1-of-4.json").unlink()
    edited(found / "typescript-3-of-4.json", '"a - b"', '"a * b"')
    assert judged(found, capfd).stderr.splitlines() == [
        f"{LABEL}: runner 1/4 wrote no result",
        f"{LABEL}: runner 3/4 did not list the mutants runner 2/4 did",
    ]


def test_a_reported_mutant_nobody_listed_is_red_by_name(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The report and the listing are not of one tree: not judged."""
    found = probed(tmp_path)
    path = found / "typescript-2-of-4.json"
    listing, reported = path.read_text().split('"report"', 1)
    assert '"score > 90"' in reported
    reported = reported.replace('"score > 90"', '"score > 91"', 1)
    path.write_text(f'{listing}"report"{reported}')
    done = judged(found, capfd)
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: not judged: reported and never listed:"
            " src/grade.ts:5:7: EqualityOperator: score > 91"
        ),
        RED_TAIL,
    ]


@pytest.mark.parametrize(
    ("result", "why"),
    [
        ([], "not a runner's result: the result is not an object"),
        ({"left": 1}, "not a runner's result: left is not a list"),
        ({"left": []}, "not a runner's result: capped is not an integer"),
        (
            {"left": [], "capped": 0, "listing": []},
            "not a runner's result: files is not an object",
        ),
        (
            {"left": [1], "capped": 0, "listing": {}},
            "not a runner's result: left[0] is not a string",
        ),
    ],
)
def test_a_result_of_another_shape_is_red_by_its_file(
    result: object, why: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each field the verdict reads of a result."""
    write("typescript-1-of-1.json", result, tmp_path=tmp_path)
    want = f"{TASK}: {tmp_path}/typescript-1-of-1.json: {why}\n"
    assert judged(tmp_path, capfd) == Done(1, "", want)


def test_a_report_a_result_holds_is_refused_by_the_results_file(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The report's own refusal names the runner's file."""
    held: dict[str, object] = {"left": [], "capped": 0, "listing": {}, "report": []}
    write("typescript-1-of-1.json", held, tmp_path=tmp_path)
    want = (
        f"{TASK}: {tmp_path}/typescript-1-of-1.json: StrykerJS's report could"
        " not be read: the report is not an object\n"
    )
    assert judged(tmp_path, capfd) == Done(1, "", want)


def test_a_change_that_holds_no_mutant_is_green(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A comment's line: nothing listed, nothing red, and no page written."""
    held: dict[str, object] = {
        "left": [],
        "capped": 0,
        "listing": {},
        "report": None,
    }
    write("typescript-1-of-1.json", held, tmp_path=tmp_path)
    done = judged(tmp_path, capfd)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == [
        (
            f"{LABEL}: 0 mutants, 0 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(0),
    ]


@pytest.mark.parametrize(
    ("files", "want"),
    [
        ({"src/five.ts": f"{FIVE}\n"}, 8),
        ({"src/a.ts": "a;\n" * 100, "src/b.ts": "b;\n" * 50}, 8),
        ({"src/a.ts": "a;\n" * 100, "src/b.ts": "b;\n" * 51}, 8),
        ({"test/five.ts": "x\n"}, 0),
        ({"src/five.ts": FIVE.replace("export const n2 = 2 + 1;\n", "")}, 0),
        ({"src/told.ts": TOLD.replace("export const n2 = 2 + 1;\n", "")}, 8),
        ({"stryker.config.json": json.dumps(CONFIG, indent=1)}, 0),
    ],
    ids=[
        "a-line-to-mutate",
        "150-lines",
        "151-lines",
        "outside-mutate",
        "a-line-lost",
        "a-line-lost-beside-a-comment",
        "adoption",
    ],
)
def test_the_runners_a_change_needs(
    gated: Planted, files: dict[str, str], want: int
) -> None:
    """The count for any line added to a `mutate` file, however many, else none.

    A line lost counts where a disable comment may have led it (#3154).
    """
    changing(gated, files)
    assert mutants_typescript.runners("refs/remotes/origin/main", 8) == want


def test_a_tree_without_typescript_mutation_needs_no_runner(gated: Planted) -> None:
    """Not adopted: none, whatever the change adds."""
    changing(gated, {"src/five.ts": f"{FIVE}\n"})
    gated.git("rm", "-q", "stryker.config.json")
    assert mutants_typescript.runners("refs/remotes/origin/main", 8) == 0


@pytest.mark.parametrize(
    ("config", "subject", "said"),
    [
        (
            "{",
            "stryker.config.json",
            "Expecting property name enclosed in double quotes",
        ),
        (
            '{"mutate": ["none/*.ts"]}',
            "typescript",
            "`mutate` matches no tracked file",
        ),
    ],
    ids=["undecodable", "matches-nothing"],
)
def test_a_list_the_plan_cannot_read_is_refused_as_the_legs(
    gated: Planted, config: str, subject: str, said: str
) -> None:
    """No count is guessed: the refusal names the file it read, else the leg."""
    changing(gated, {"stryker.config.json": config})
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.runners("refs/remotes/origin/main", 8)
    assert said in str(raised.value)
    assert raised.value.subject == subject


@pytest.fixture
def _free(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the tree's filesystem a byte under 2048 MiB free."""
    usage = shutil.disk_usage(".")._replace(free=2048 * 2**20 - 1)
    monkeypatch.setattr(shutil, "disk_usage", {".": usage}.__getitem__)


@pytest.mark.parametrize(
    ("cpus", "at_once", "factor"),
    [(1, "1", "1.5"), (2, "2", "3"), (4, "4", "6"), (None, "1", "1.5")],
)
def test_a_mutants_limit_grows_with_the_runners(
    planted_state: Planted, cpus: int | None, at_once: str, factor: str
) -> None:
    """A runner for each CPU, and one and a half times as long for each (#3154)."""
    planted_state.monkeypatch.setattr(os, "process_cpu_count", lambda: cpus)
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    assert f" --concurrency {at_once} --timeoutFactor {factor} " in log[-1]


@pytest.mark.parametrize(
    ("given", "want"),
    [
        (None, "--max-old-space-size=2048"),
        (
            "--max-old-space-size=9000 --enable-source-maps",
            (
                "--max-old-space-size=9000 --enable-source-maps"
                " --max-old-space-size=2048"
            ),
        ),
    ],
    ids=["none", "a-callers-own"],
)
def test_stryker_leads_a_session_under_nodes_own_ceiling(
    planted_state: Planted, given: str | None, want: str
) -> None:
    """The heap's last in what the caller set (#3154), and a cap on it all (#3211)."""
    asked: list[tuple[dict[str, str], Path]] = []
    started = session.started

    def spy(
        argv: list[str],
        env: dict[str, str],
        cwd: Path,
        cap: limits.Cap | None,
        output: Path,
    ) -> contextlib.AbstractContextManager[session.Tool]:
        asked.append((env, cwd))
        return started(argv, env, cwd, cap, output)

    planted_state.monkeypatch.setattr(session, "started", spy)
    planted_state.plant(*KILLED)
    if given is not None:
        planted_state.monkeypatch.setenv("NODE_OPTIONS", given)
    done, _ = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    assert asked == [(os.environ | {"NODE_OPTIONS": want}, planted_state.tree)]
    (cap,) = planted_state.caps.asked
    assert cap is not None
    assert cap.data == 4 << 30
    # Out of the tree StrykerJS mutates in place, and gone with the run.
    assert cap.capped.is_absolute()
    assert not cap.capped.parent.exists()


class Scripted(NamedTuple):
    """A tool that writes one chunk of its output each time it is looked at."""

    process: subprocess.CompletedProcess[bytes]
    output: Path
    chunks: list[bytes]
    capfd: pytest.CaptureFixture[str]
    # What the log had gained by each look.
    log: list[str]

    def running(self) -> bool:
        """Note the log, and write the next chunk.

        Returns:
            True while there is one after it.

        """
        self.log.append(self.capfd.readouterr().out)
        with self.output.open("ab") as writing:
            writing.write(self.chunks.pop(0))
        return bool(self.chunks)


@pytest.mark.usefixtures("_free")
def test_a_line_is_copied_as_soon_as_it_is_whole(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """While the tool runs, and no line, nor a character, is cut in two.

    What is there when the tool has ended is read to its end, though its
    last line has none.
    """
    chunks = [b"one\nd\xc3", b"\xa9j", b"\xc3\xa0\nMutation testing 50%", b"\nlast"]
    log: list[str] = []

    @contextlib.contextmanager
    def started(
        argv: list[str], _env: object, _cwd: Path, _cap: limits.Cap, output: Path
    ) -> Generator[Scripted]:
        ended: subprocess.CompletedProcess[bytes] = subprocess.CompletedProcess(argv, 3)
        yield Scripted(ended, output, chunks, capfd, log)

    monkeypatch.setattr(session, "started", started)
    progress = "Mutation testing 50%, disk free: 2047 MiB"
    lines = ["one", "d\u00e9j\u00e0", progress, "last"]
    assert mutants_typescript.stryker("a config", []) == (3, lines, 0)
    assert log == ["", "one\n", "", "d\u00e9j\u00e0\n"]
    assert capfd.readouterr() == (f"{progress}\nlast\n", "")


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
def docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Path:
    """Put the stub `docker` on the path, alone: never the machine's own.

    Returns:
        The stub.

    """
    stub = store.plant(tmp_path / "bin" / "docker", DOCKER_STUB)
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
    docker: Path, capfd: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """A `docker` the system cannot run is said in the system's words: exit 0."""
    store.plant(docker, "#!/nonexistent/interpreter\n")
    assert launcher.ended(lambda: mutants_typescript.main(["disk"])) == 0
    out, err = capfd.readouterr()
    refused = "not read: [Errno 2] No such file or directory: 'docker'"
    assert out.splitlines().count(refused) == 2
    assert not err


def test_a_ranged_entry_is_red_before_the_run(planted_state: Planted) -> None:
    """The leg takes whole files, so each mutation range is red, one under `!` too."""
    ranged = ["src/add.ts:1-5", "!src/a.ts:1:2-3:4"]
    planted_state.plant(*KILLED, config=CONFIG | {"mutate": ["src/*.ts", *ranged]})
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: `mutate` entry '{entry}' carries a mutation range; the leg"
            " takes whole files"
        )
        for entry in ranged
    ]
    assert done.stderr.splitlines() == want
    assert log == []


# The population, from the bytes StrykerJS 10.1.1 wrote (#3724).
RECORDED_SERVER = """#!/usr/bin/env bash
cat > sent
cat logged >&2
cat received
exec sleep 600
"""


@pytest.fixture
def replaying(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[str], mutants_typescript.Population]:
    """Plant a server that replays the recording, in a directory of its own.

    Returns:
        What lists the population as one recorded exchange did, given its
        name, holding that the files asked about are the recorded ones.

    """
    store.plant(tmp_path / "node_modules" / ".bin" / "stryker", RECORDED_SERVER)
    recorded = decoded.as_object(decoded.load_json(POPULATION.read_bytes()), "it")

    def replay(name: str) -> mutants_typescript.Population:
        monkeypatch.chdir(tmp_path)
        one = decoded.as_object(recorded[name], name)
        for file in ("log", "received"):
            text = decoded.as_str(one[file], file)
            here = Path.cwd().as_posix()
            Path(file).write_bytes(text.replace("/probe", here).encode())
        Path("log").rename("logged")
        config = CONFIG | {"mutate": one["mutate"]}
        among = one["among"]
        asked = among if decoded.is_strings(among) else None
        try:
            return mutants_typescript.population(config, asked)
        finally:
            sent = Path("sent").read_bytes().rpartition(b"\r\n\r\n")[2]
            params = decoded.as_object(decoded.load_json(sent), "sent")["params"]
            files = {"files": [{"path": path} for path in asked or []]}
            assert params == ({} if asked is None else files)

    return replay


# The files of the recorded project that hold a mutant.
MUTATED = [
    *("src/01.ts", "src/1.ts", "src/one.ts", "src/sub/two.tsx"),
    "src/{01..03}.ts",
]


def test_the_population_is_the_files_strykerjs_reads(
    replaying: Callable[[str], mutants_typescript.Population],
) -> None:
    """Every file of the list, sorted; no test file, and none under `.hid`."""
    assert [*replaying("whole").comments] == sorted([*MUTATED, "src/types.ts"])


def test_a_file_with_no_mutant_is_in_the_population(
    replaying: Callable[[str], mutants_typescript.Population],
) -> None:
    """Its disable comment hides nothing, and has to be seen (#3154)."""
    found = replaying("whole")
    assert sorted({mutant.path for mutant in found.listing}) == MUTATED
    assert found.comments == {
        **{path: [] for path in MUTATED},
        "src/types.ts": [1],
    }


def test_the_files_named_are_those_of_them_in_the_list(
    replaying: Callable[[str], mutants_typescript.Population],
) -> None:
    """A test file the list leaves out is not one, though it is asked about."""
    assert replaying("named") == ({}, {"src/types.ts": [1]})


def test_a_brace_range_in_mutate_is_strykerjs_to_expand(
    replaying: Callable[[str], mutants_typescript.Population],
    planted_state: Planted,
) -> None:
    """`{01..03}` keeps its zeros, and is no refusal of the leg's."""
    assert [*replaying("range").comments] == ["src/01.ts"]
    planted_state.capfd.readouterr()
    planted_state.monkeypatch.chdir(planted_state.tree)
    planted_state.plant(*KILLED, config=CONFIG | {"mutate": ["src/{01..03}.ts"]})
    done, log = planted_state.run_leg()
    assert (done.returncode, done.stderr, log) == (0, "", CALLS)


def test_a_mutate_list_strykerjs_reads_no_file_for_is_refused(
    replaying: Callable[[str], mutants_typescript.Population],
) -> None:
    """Red, never an empty run."""
    with pytest.raises(findings.RefusedError) as raised:
        replaying("nothing")
    assert str(raised.value) == "`mutate` names no file StrykerJS reads"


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


class Expansion:
    """`population`: the config's `mutate` list, expanded against a tree."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Plant a git tree of tracked files, and work in it."""
        self.make_env = env
        tmp = tmp_path
        self.tree = tmp / "tree"
        self.tree.mkdir()
        self.files: list[str] = []
        git = ["git", "-C", str(self.tree)]
        subprocess.run([*git, "init", "-q"], env=self.make_env(), check=True)
        for path in FILES:
            (self.tree / path).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / path).write_text(SOURCE)
        (self.tree / "untracked.ts").write_text(SOURCE)
        subprocess.run([*git, "add", "--", *FILES], env=self.make_env(), check=True)
        monkeypatch.chdir(self.tree)

    def expanding(self, mutate: list[str]) -> int:
        """Write a config naming `mutate`, and expand it into `files`.

        Returns:
            0 when expanded, 1 on a red.

        """
        config = self.tree / "stryker.config.json"
        config.write_text(json.dumps(CONFIG | {"mutate": mutate}))

        def expand() -> int:
            with mutants_typescript.refusing():
                self.files = mutants_typescript.tracked_population(str(config))
            return 0

        return launcher.ended(expand)


@pytest.fixture
def expansion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Expansion:
    """Give each row its own Expansion.

    Returns:
        The row's Expansion.

    """
    return Expansion(tmp_path, monkeypatch, env=env)


def test_a_list_adds_and_subtracts(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `!` entry subtracts; what is left is sorted, and nothing is printed."""
    status = expansion.expanding([
        *("src/**/*.{ts,tsx}", "lib/*.ts", "!src/**/*.test.ts")
    ])
    assert (status, *capfd.readouterr()) == (0, "", "")
    assert expansion.files == [
        "lib/l.ts",
        "src/[id]/page.ts",
        "src/a.ts",
        "src/b.ts",
        "src/c.tsx",
        "src/deep/d.ts",
    ]


def test_entries_apply_in_order(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry after a `!` adds back what the `!` took, as StrykerJS reads it."""
    mutate = ["src/*.ts", "!src/*.ts", "src/a.ts"]
    want = ["src/a.ts"]
    status = expansion.expanding(mutate)
    assert status == 0, capfd.readouterr().err
    assert expansion.files == want


def test_a_dotted_name_is_matched_only_by_a_dotted_part(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """Minimatch's `dot: false`: `**` never reaches `.hidden`; `.hidden` does."""
    status = expansion.expanding(["src/**/*.ts"])
    assert status == 0, capfd.readouterr().err
    assert "src/.hidden/h.ts" not in expansion.files
    want = ["src/.hidden/h.ts"]
    status = expansion.expanding(["src/.hidden/*.ts"])
    assert status == 0, capfd.readouterr().err
    assert expansion.files == want


def test_a_file_name_with_glob_syntax_is_escaped() -> None:
    """`[id]` is named literally, so minimatch matches that file alone."""
    name = "src/[id]/page.ts"
    assert mutants_typescript.argument({name: ()}) == r"src/\[id\]/page.ts"


@pytest.mark.parametrize(
    ("name", "entry"),
    [
        ("src/[id]/page.ts", r"src/\[id\]/page.ts:2:3-4:5"),
        ("src/x,y.ts", "src/x,y.ts:2:3-4:5"),
        ("src/x:1-2", "src/x:1-2:2:3-4:5"),
    ],
)
def test_a_config_names_any_file(name: str, entry: str) -> None:
    """A name the command line cannot carry is one entry of a list."""
    place = mutants_typescript.Place(name, 2, 4, 4, 6)
    assert mutants_typescript.spelled(place) == entry
    read = mutants_typescript.RANGE.fullmatch(entry)
    assert read
    assert read[1] == stryker_discover.literal(name)


def test_a_ranged_entry_is_red_by_name(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """A range, even under `!`, is refused."""
    status = expansion.expanding(["src/*.ts", "!src/a.ts:1:2-3:4"])
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: `mutate` entry '!src/a.ts:1:2-3:4' carries a mutation"
        " range; the leg takes whole files\n"
    )
    assert (status, out, err) == (1, "", want)


def test_an_extglob_is_red_by_name(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """`full_match` cannot spell an extglob, so it is refused, not misread."""
    status = expansion.expanding(["src/+(a|b).ts"])
    out, err = capfd.readouterr()
    want = (
        f"{LABEL}: `mutate` entry 'src/+(a|b).ts' is an extglob, which the"
        " leg cannot expand\n"
    )
    assert (status, out, err) == (1, "", want)


def test_a_list_matching_nothing_is_red(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked file matched: red, never an empty run."""
    status = expansion.expanding(["untracked.ts"])
    out, err = capfd.readouterr()
    want = f"{LABEL}: `mutate` matches no tracked file\n"
    assert (status, out, err) == (1, "", want)


@pytest.mark.parametrize("name", ["src/x,y.ts", "src/x:1-2"])
def test_a_name_the_command_line_cannot_carry_is_red(name: str) -> None:
    """--mutate splits on commas, and reads a trailing range as one."""
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.argument({name: ()})
    assert (str(raised.value), raised.value.subject) == (
        (
            f"{name}: StrykerJS's command line cannot name this file (a comma,"
            " or a trailing range)"
        ),
        "typescript",
    )


@pytest.mark.parametrize(
    "glob",
    [
        "{01..03}",
        "{1..9..3}",
        "${a,b}",
        "{a},b}",
        "[a\\*",
        f"{{{'1' * 4301}..2}}",
        "{1..3}",
        "{a,b{1,2}}",
        "{x}",
        "{a,b",
        "a,b}",
        "{a,b}}",
        "${a",
        "[^a]",
        "a]",
    ],
    ids=[
        "padded",
        "stepped",
        "after-a-dollar",
        "no-pair",
        "an-open-class",
        "past-the-digits",
        "a-range",
        "a-list-in-a-list",
        "no-comma",
        "not-closed",
        "not-opened",
        "closed-twice",
        "not-closed-after-a-dollar",
        "a-class",
        "a-class-not-opened",
    ],
)
def test_any_other_brace_or_bracket_is_red_by_name(
    glob: str, expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """Minimatch reads each in a way of its own, so none is guessed at (#3661)."""
    status = expansion.expanding([f"src/{glob}.ts"])
    want = (
        f"{LABEL}: `mutate` entry 'src/{glob}.ts' holds a brace or a bracket that"
        " is no plain comma list ({a,b}), which the leg cannot expand; a literal"
        " one takes a backslash\n"
    )
    assert (status, *capfd.readouterr()) == (1, "", want)


def test_entries_resolve_against_the_tree(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """`./`, a path back into the tree and an absolute one; outside is none."""
    mutate = [
        "./src/a.ts",
        "../tree/src/b.ts",
        f"{expansion.tree.resolve().as_posix()}/lib/*.ts",
        "../elsewhere/*.ts",
    ]
    want = ["lib/l.ts", "src/a.ts", "src/b.ts"]
    status = expansion.expanding(mutate)
    assert status == 0, capfd.readouterr().err
    assert expansion.files == want


@pytest.mark.parametrize("shard", ["x", "1/2/3", "0/2", "3/2", "-1/2"])
def test_each_malformed_shard_is_red(planted_state: Planted, shard: str) -> None:
    """Not two whole numbers, or k not from 1 to n: red before anything runs."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD=shard)
    want = f"{LABEL}: MUTANTS_SHARD='{shard}' is not a shard (k/n, 1 <= k <= n)\n"
    assert (done, log) == (Done(1, "", want), [])


def test_a_blank_shard_takes_every_mutant(planted_state: Planted) -> None:
    """A shard named by blanks alone is no shard: the whole listing."""
    planted_state.plant(*KILLED)
    done, log = planted_state.run_leg(MUTANTS_SHARD=" ")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == dealt(2)
    assert log == CALLS


def test_a_config_that_is_no_object_is_red_by_its_path(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """The config is read here: a list is named by its path."""
    config = expansion.tree / "stryker.config.json"
    config.write_text("[]")
    with (
        pytest.raises(findings.RefusedError) as raised,
        mutants_typescript.refusing(),
    ):
        mutants_typescript.tracked_population(str(config))
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"{config} is not an object",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_a_config_with_no_mutate_list_is_red(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """The list is read here; a missing one is named."""
    config = expansion.tree / "stryker.config.json"
    bare: dict[str, object] = {"testRunner": "vitest"}
    config.write_text(json.dumps(bare))
    with (
        pytest.raises(findings.RefusedError) as raised,
        mutants_typescript.refusing(),
    ):
        mutants_typescript.tracked_population(str(config))
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"{config} names no `mutate` list",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_an_unreadable_config_is_red(
    expansion: Expansion, capfd: pytest.CaptureFixture[str]
) -> None:
    """No file: red, never an empty list."""
    config = expansion.tree / "none.json"
    with (
        pytest.raises(findings.RefusedError) as raised,
        mutants_typescript.refusing(),
    ):
        mutants_typescript.tracked_population(str(config))
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        f"[Errno 2] No such file or directory: '{config}'",
        "typescript",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_a_list_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """The file holding the `mutate` list is the subject (#3116)."""
    path = tmp_path / "stryker.config.json"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        mutants_typescript.tracked_population(str(path))
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


# A plain comma list, expanded before `full_match` reads a pattern.
ROWS: tuple[tuple[str, list[str]], ...] = (
    ("a.{ts,tsx}", ["a.ts", "a.tsx"]),
    ("a{,.min}.js", ["a.js", "a.min.js"]),
    ("{a,b}{1,2}", ["a1", "a2", "b1", "b2"]),
    ("\\{a,b\\}.ts", ["\\{a,b\\}.ts"]),
    ("\\{{a,b}.ts", ["\\{a.ts", "\\{b.ts"]),
    ("{a\\,,c}.ts", ["a\\,.ts", "c.ts"]),
    ("a,b.ts", ["a,b.ts"]),
    ("$a.ts", ["$a.ts"]),
)


@pytest.mark.parametrize(("pattern", "want"), ROWS)
def test_each_list(pattern: str, want: list[str]) -> None:
    """One, two, an empty item, and a comma or a brace that is escaped."""
    assert mutants_typescript.braces(pattern) == want


# The pattern, spelled for `PurePosixPath.full_match`.
SPELLING_ROWS: tuple[tuple[str, str], ...] = (
    ("src/\\[id\\]/*.ts", "src/[[]id]/*.ts"),
    ("a\\*b\\?c", "a[*]b[?]c"),
    ("a\\!b", "a!b"),
    ("a\\", "a\\"),
    ("a\\*", "a[*]"),
    ("a\\Xb", "aXb"),
    ("a\\\nb", "a\nb"),
)


@pytest.mark.parametrize(("pattern", "want"), SPELLING_ROWS)
def test_spelling_each_form(pattern: str, want: str) -> None:
    """An escape names its character."""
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


def test_incremental_is_refused(planted_state: Planted) -> None:
    """`incremental: true` is red by name, with the reason it is refused."""
    planted_state.plant(*KILLED, config=CONFIG | {"incremental": True})
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: stryker.config.json sets `incremental` — a runner has no"
            " earlier results, so it would read as on and do nothing; the leg"
            " runs every mutant every week (#1358)"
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
        f"{TASK}: stryker.config.json: not readable JSON: "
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
        dealt(2),
        (
            f"{LABEL}: 2 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(2, TIMED),
    ]
    assert done.stdout.splitlines() == want
    assert not done.stderr
    want = CALLS
    assert log == want
    assert planted_state.counts() == "1/1\t2\t2\t0\t0\tshard\n"
    assert not (planted_state.tree / "reports/mutation/mutation.json").exists()


def test_one_survivor_is_red_by_file_and_line(planted_state: Planted) -> None:
    """A survivor is named file:line:column, mutator, change."""
    planted_state.plant(*KILLED, mutant("Survived", 7))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        dealt(3),
        f"{LABEL}: survived: src/add.ts:7:54: ArithmeticOperator: a - b",
        NONE_RAN,
        (
            f"{LABEL}: 3 mutants, 2 killed, 1 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(2, TIMED),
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
        dealt(3),
        f"{LABEL}: not covered: src/add.ts:9:54: BlockStatement: {{}}",
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 1 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(2, TIMED),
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
        dealt(3),
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 1 excluded"
        ),
        *at_limit(2, TIMED),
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
        dealt(3),
        (
            f"{LABEL}: 3 mutants, 2 killed, 0 survived, 0 not covered,"
            " 1 not viable, 0 excluded"
        ),
        *at_limit(2, TIMED),
    ]
    assert done.stdout.splitlines() == want


def test_a_runtime_error_is_not_judged_and_writes_no_counts(
    planted_state: Planted,
) -> None:
    """RuntimeError was not judged: red, and the totals get nothing."""
    planted_state.plant(*KILLED, mutant("RuntimeError", 6, reason=CRASHED))
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        (
            f"{LABEL}: not judged: RuntimeError: src/add.ts:6:54:"
            f" ArithmeticOperator: a - b — {CRASH}"
        ),
        RED_TAIL,
    ]
    assert done.stderr.splitlines() == want
    assert not (planted_state.summary / "typescript.tsv").exists()


def test_an_empty_listing_of_the_whole_is_not_judged(planted_state: Planted) -> None:
    """A whole run of no mutant judged nothing."""
    planted_state.plant()
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert (
        f"{LABEL}: not judged: the listing holds no mutant — nothing was mutated"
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
    planted_state.listed(*KILLED)
    planted_state.install()
    planted_state.git("commit", "-q", "-m", "plant")
    planted_state.monkeypatch.setenv("PLANT_STATUS", "3")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main([])
    assert raised.value.message == LABEL


def test_a_gate_shards_refusals_are_one_group_named_for_the_leg(
    gated: Planted,
) -> None:
    """The gate's run is headed by the leg's label, under the gate's task."""
    changing(gated, {"src/add.ts": f"{SOURCE}\n"})
    gated.monkeypatch.setenv("PLANT_STATUS", "3")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main(["gate"])
    assert raised.value.message == GATED


def test_one_runs_refusals_are_one_group_named_for_the_leg(
    planted_state: Planted,
) -> None:
    """A run says so itself, whichever use of the leg started it."""
    planted_state.plant(*KILLED)
    planted_state.monkeypatch.setenv("PLANT_STATUS", "3")
    judged: list[object] = []
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.mutated(
            lambda report, _: judged.append(report), "stryker.config.json"
        )
    assert raised.value.message == LABEL
    assert judged == []


@pytest.mark.parametrize(
    "lost", [[], ["typescript-2-of-4.json"]], ids=["a survivor", "a missing runner"]
)
def test_the_verdicts_refusals_are_one_group_named_for_the_leg(
    lost: list[str], tmp_path: Path
) -> None:
    """What the gate's verdict refuses is headed by the leg's label too."""
    found = probed(tmp_path)
    for name in lost:
        (found / name).unlink()
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_typescript.main(["verdict", str(found)])
    assert raised.value.message == LABEL


def test_a_stryker_the_memory_cap_ended_says_so(planted_state: Planted) -> None:
    """Itself, or its first run: nothing judged, and why (#3211)."""
    planted_state.plant(*KILLED)
    planted_state.caps.ended = "stryker\n"
    done, _ = planted_state.run_leg(PLANT_STATUS="137")
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: StrykerJS exited 137; the memory cap ended a process of it"
            " — nothing judged; its output:"
        )
    ]


def test_a_weekly_mutant_the_memory_cap_killed_is_killed(
    planted_state: Planted,
) -> None:
    """Green, counted and named, and no test failed on it (#3211)."""
    planted_state.plant(*KILLED, mutant("RuntimeError", 6, reason=ENDED))
    planted_state.caps.ended = "stryker\n"
    done, _ = planted_state.run_leg()
    assert (done.returncode, done.stderr) == (0, "")
    capped = ["src/add.ts:6:54 ArithmeticOperator"]
    assert done.stdout.splitlines()[-3:] == at_limit(3, TIMED, capped=capped)
    assert planted_state.counts() == "1/1\t3\t3\t0\t0\tshard\n"


def test_a_failing_stryker_shows_its_last_forty_lines(planted_state: Planted) -> None:
    """All of the output reached the log as it ran; the red repeats its tail."""
    planted_state.plant(*KILLED)
    lines = [f"line {n}" for n in range(1, 46)]
    done, _ = planted_state.run_leg(PLANT_STATUS="1", PLANT_OUTPUT="\n".join(lines))
    assert done.returncode == 1
    assert done.stdout.splitlines() == [dealt(2), *lines]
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
    assert done.stdout.splitlines() == [dealt(2), "no TestRunner"]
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
    assert f"{dealt(2)}\nMutation testing 50%, disk free: 2047 MiB\n" in out.at


def test_a_tree_git_cannot_read_after_the_run_ends_the_leg(
    planted_state: Planted,
) -> None:
    """No git can say what the run left changed: its error ends the leg."""
    planted_state.plant(*KILLED)
    done, _ = planted_state.run_leg(PLANT_UNTREE="1")
    assert done.returncode == 1
    assert "git could not read the tree's state (exit 128): fatal: " in done.stderr


def test_an_empty_report_file_does_not_read(planted_state: Planted) -> None:
    """A report of no bytes is red, never taken as none written; and removed."""
    planted_state.plant(*KILLED)
    planted_state.planted.write_text("")
    done, _ = planted_state.run_leg(PLANT_EMPTY="1")
    assert done.returncode == 1
    assert done.stderr == (
        f"{TASK}: reports/mutation/mutation.json: StrykerJS's report could not"
        " be read: Expecting value: line 1 column 1 (char 0)\n"
    )
    assert not (planted_state.tree / "reports/mutation/mutation.json").exists()


def test_a_report_of_another_shape_is_red_by_its_file(planted_state: Planted) -> None:
    """JSON that is no report: refused by the name of the file it was in."""
    planted_state.plant(*KILLED)
    planted_state.planted.write_text("[]")
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr == (
        f"{TASK}: reports/mutation/mutation.json: StrykerJS's report could not"
        " be read: the report is not an object\n"
    )


@pytest.mark.usefixtures("planted_state")
def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """Not one of the leg's modes: argparse's usage error, and nothing runs."""
    with pytest.raises(SystemExit) as stopped:
        mutants_typescript.main(["judge"])
    assert stopped.value.code == support.USAGE
    err = capfd.readouterr().err
    assert err.endswith(
        "error: argument mode: invalid choice: 'judge'"
        " (choose from 'listing', 'gate', 'verdict', 'disk')\n"
    ), err


def test_a_run_no_test_reached_leaves_every_mutant_not_covered(
    planted_state: Planted,
) -> None:
    """Exit 0 and no report (#2996): the listing's mutants, by name.

    A stale report is not read.
    """
    planted_state.plant(*KILLED)
    stale = planted_state.tree / "reports/mutation/mutation.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps(report(*KILLED)))
    planted_state.planted.write_text("")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stdout.splitlines() == [
        dealt(2),
        f"{LABEL}: not covered: src/add.ts:1:54: ArithmeticOperator: a - b",
        f"{LABEL}: not covered: src/add.ts:2:54: BlockStatement: a - b",
        (
            f"{LABEL}: 2 mutants, 0 killed, 0 survived, 2 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(0),
    ]
    assert done.stderr.splitlines() == [RED_TAIL]
    want = CALLS
    assert log == want
    assert planted_state.counts() == "1/1\t2\t0\t2\t0\tshard\n"


def test_a_shard_with_no_mutant_and_no_report_is_green(planted_state: Planted) -> None:
    """A share of types only (#2996): nothing to judge, zero counted."""
    planted_state.plant()
    planted_state.planted.write_text("")
    done, _ = planted_state.run_leg(MUTANTS_SHARD="1/2")
    assert done.returncode == 0, done.stderr
    assert planted_state.counts() == "1/2\t0\t0\t0\t0\tshard\n"


def test_a_whole_run_with_no_mutant_and_no_report_is_not_judged(
    planted_state: Planted,
) -> None:
    """The same of the whole population mutated nothing: red, no counts."""
    planted_state.plant()
    planted_state.planted.write_text("")
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr.splitlines() == [
        f"{LABEL}: not judged: the listing holds no mutant — nothing was mutated",
        RED_TAIL,
    ]
    assert not planted_state.summary.exists()


def test_a_listing_that_does_not_read_ends_the_leg(planted_state: Planted) -> None:
    """No list of the mutants, no verdict: red, and no run (#2996)."""
    planted_state.plant(*KILLED)
    planted_state.answer.write_bytes(b"")
    planted_state.command("stryker", "#!/usr/bin/env bash\n")
    done, _ = planted_state.run_leg()
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: `node_modules/.bin/stryker serve stdio` did not list the"
        " mutants: it ended before it answered\n"
    )


def test_a_dirty_tree_is_refused_before_the_run(planted_state: Planted) -> None:
    """Uncommitted tracked changes: red, and StrykerJS never runs."""
    planted_state.plant(*KILLED)
    (planted_state.tree / "src/add.ts").write_text("// edited\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 1
    want = [
        f"{LABEL}: uncommitted:  M src/add.ts",
        ("  the leg runs on a clean tree only: commit the change, or restore it"),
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
            "  a tracked file changed while StrykerJS ran in place, by the tool or"
            " by a test; restore it with git"
        ),
    ]
    assert done.stderr.splitlines() == want
    want = CALLS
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
        dealt(3),
        f"{LABEL}: survived: src/add.ts:7:54: ArithmeticOperator: a - b",
        NONE_RAN,
        (
            f"{LABEL}: 3 mutants, 2 killed, 1 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        *at_limit(2, TIMED),
    ]
    assert done.stdout.splitlines() == want
    want = [
        f"{LABEL}: left changed after the run:  M src/add.ts",
        (
            "  a tracked file changed while StrykerJS ran in place, by the tool or"
            " by a test; restore it with git"
        ),
        RED_TAIL,
    ]
    assert done.stderr.splitlines() == want
    want = CALLS
    assert log == want


def test_untracked_files_do_not_block_the_run(planted_state: Planted) -> None:
    """An untracked .env is not the tree's: the run goes ahead, in place."""
    planted_state.plant(*KILLED)
    (planted_state.tree / ".env").write_text("SECRET=1\n")
    done, log = planted_state.run_leg()
    assert done.returncode == 0, done.stderr
    want = CALLS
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


# A report field of another shape is refused by name, never a crash. What
# tells a mutant from another is read as a listing's is, and its rows are
# tests/unit/test_stryker_discover.py's.
@pytest.mark.parametrize(
    ("value", "why"),
    [
        ([], "the report is not an object"),
        ({}, "files is not an object"),
        ({"files": {"a.ts": {}}}, f"{FILE}.mutants is not a list"),
        (
            {"files": {"a.ts": {"mutants": [{}]}}},
            f"{FILE}.mutants[0].location is not an object",
        ),
    ],
)
def test_each_field_the_verdict_reads(value: object, why: str) -> None:
    """The refusal names the field, where it is, in the report."""
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.read_report(value, "here", 0)
    refusal = raised.value
    assert str(refusal) == f"StrykerJS's report could not be read: {why}"
    assert refusal.subject == "here"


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


def test_the_check_refuses_incremental(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """`incremental: true`, with the reason it is refused."""
    path = write(
        "stryker.config.json", CONFIG | {"incremental": True}, tmp_path=tmp_path
    )
    status = launcher.ended(lambda: mutants_typescript.check_config(str(path)))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"{LABEL}: {path} sets `incremental` — a runner has no earlier results,"
        " so it would read as on and do nothing; the leg runs every mutant every"
        " week (#1358)\n"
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
    assert err.startswith(f"{TASK}: {path}: not readable JSON: "), err


def judging(report_: object, *excluded: str, summary: Path | None = None) -> int:
    """Judge a report as shard 1/1 does, its every mutant listed.

    `excluded` is the reason of each listed mutant that has one, in turn;
    the rest have none to give.

    Returns:
        The exit status.

    """
    read = mutants_typescript.read_report(report_, "here", 0)
    reasons = [*excluded, *[None] * len(read)]
    listing = {
        mutant: reason for (mutant, _), reason in zip(read, reasons, strict=False)
    }
    named = str(summary) if summary else None

    def judge() -> int:
        mutants_typescript.judge(listing, read, 1, 1, named)
        return 0

    return launcher.ended(judge)


def test_each_count_is_its_mutants(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Two of each: counted, in a summary directory made with its parents."""
    excluded = [mutant("Ignored", line, reason="either sign") for line in (3, 4)]
    viable = [mutant("CompileError", line) for line in (5, 6)]
    summary = tmp_path / "artifacts" / "summary"
    document = report(*excluded, *KILLED, *viable)
    assert judging(document, "why", "why", summary=summary) == 0
    out, err = capfd.readouterr()
    assert not err
    assert out.splitlines() == [
        (
            f"{LABEL}: 6 mutants, 2 killed, 0 survived, 0 not covered,"
            " 2 not viable, 2 excluded"
        ),
        *at_limit(2, TIMED),
    ]
    assert (summary / "typescript.tsv").read_text() == "1/1\t6\t2\t0\t2\tshard\n"


def test_counts_are_written_where_a_rerun_left_the_directory(
    tmp_path: Path,
) -> None:
    """The summary directory is there already: the row replaces the old one."""
    (tmp_path / "typescript.tsv").write_text("old\n")
    assert judging(report(*KILLED), summary=tmp_path) == 0
    assert (tmp_path / "typescript.tsv").read_text() == "1/1\t2\t2\t0\t0\tshard\n"


def test_a_survivor_names_the_tests_that_ran(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """StrykerJS's own report: each survivor, then the tests it ran (#2638)."""
    status = judging(decoded.load_json(RECORDED.read_bytes()))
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
        *at_limit(4),
    ]
    assert err == RED_TAIL + "\n"


def test_a_survivor_no_test_ran_says_none_recorded(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An empty `coveredBy`: one line saying so, under the survivor."""
    assert judging(report(mutant("Survived", 3))) == 1
    out = capfd.readouterr().out
    assert out.splitlines()[:2] == [
        f"{LABEL}: survived: src/add.ts:3:54: ArithmeticOperator: a - b",
        NONE_RAN,
    ]


def test_a_test_the_report_does_not_name_is_its_id(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A covering id with no test in `testFiles`: `test <id>`, after the named."""
    survivor = mutant("Survived", 3) | {"coveredBy": ["7", "0"]}
    value = report(survivor) | {
        "testFiles": {"src/add.test.ts": {"tests": [{"id": "0", "name": "adds"}]}}
    }
    assert judging(value) == 1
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
            "status",
            None,
            'files["src/add.ts"].mutants[0].status is not a string',
        ),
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
        (
            "statusReason",
            0,
            'files["src/add.ts"].mutants[0].statusReason is not a string',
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
def test_an_outcome_of_another_shape_refuses_the_report(
    field: str, value: object, message: str
) -> None:
    """`status`, `coveredBy` and `testFiles` are read through decoded, by name."""
    survivor = mutant("Survived", 3)
    document = report(survivor)
    into = document if field == "testFiles" else survivor
    into[field] = value
    with pytest.raises(findings.RefusedError) as raised:
        mutants_typescript.read_report(document, "here", 0)
    assert (raised.value.subject, str(raised.value)) == (
        "here",
        f"StrykerJS's report could not be read: {message}",
    )


def test_a_test_file_that_names_no_tests_names_none() -> None:
    """`testFiles` and its `tests` are the schema's to leave out."""
    bare = report(mutant("Survived", 3) | {"coveredBy": ["0"]})
    for document in (bare, bare | {"testFiles": {"t.ts": {}}}):
        ((_, outcome),) = mutants_typescript.read_report(document, "here", 0)
        assert outcome == Outcome("Survived", ("test 0",))
