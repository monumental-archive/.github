"""Table tests for the TypeScript property legs and their lint (#1549).

The command (`belt typescript-properties gate|audit|lint`) is called in
process in a planted git tree, as its three task files start it. The
runner is a STUB standing at `node_modules/.bin/vitest`, where the leg
looks for the repository's own: the belt pins neither vitest nor
fast-check (#1357's rule), so there is no real one to run here. The
stub records its arguments, the seed and run count it was handed and
the wrapper config it was given, appends one property's record per file
as the belt's setup file would, and writes the JSON report the leg
verifies. What fast-check reports to the setup file was measured on the
real one and is recorded in docs/tooling-verdicts.md. No fast-check in a
tracked lockfile, none tracked at all among those, is the command's
skip, before anything else is read (#2706); a refusal is raised, and the
rows end the call as the launcher does.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, launcher, shard, typed_std
from belt import typescript_properties as tp
from belt.skipped import Skip
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

# A shell's status for a child killed by SIGTERM.
TERMINATED = 143

GATE = "gate"
AUDIT = "audit"
LINT = "lint"
TASKS = {
    GATE: "test:typescript-properties",
    AUDIT: "audit:typescript-properties",
    LINT: "lint:typescript-properties",
}

# pnpm's shape, the proving repository's lockfile format.
LOCK_BOTH = "packages:\n\n  fast-check@4.9.0:\n    x\n\n  vitest@4.1.12:\n    x\n"
LOCK_VITEST = "packages:\n\n  vitest@4.1.12:\n    x\n"
LOCK_FC_ONLY = "packages:\n\n  '@fast-check/vitest@0.5.0':\n    x\n"
# The wrapper's reporters: the repository's own kept, its durations
# reporter included, then the belt's report and seeder.
REPORTERS = 'reporters: [...(test.reporters ?? ["default"]), "json", seeder],'

PROPERTY = """\
import { fc, test } from "@fast-check/vitest";

test.prop([fc.integer()])("doubles are even", (n) => (2 * n) % 2 === 0);
"""

ORDINARY = """\
import { expect, test } from "vitest";

test("one", () => {
  expect(1).toBe(1);
});
"""

# The repository's runner: records what it was handed, then writes the
# report vitest's JSON reporter would, and a record per file as the
# belt's setup file does, at the seed and run count it was handed.
# STUB_SKIP leaves one file out of both, as vitest does a file no
# project includes; STUB_UNRECORDED runs one without the belt's setup
# file, so it leaves no record; STUB_RECORDS is appended to the records
# as it is; STUB_EXIT is its exit status, and STUB_SIGNAL has it die by
# SIGTERM; STUB_REPORT is a report written as it is, and STUB_NO_REPORT
# writes none.
# Asked to `list`, it answers with
# STUB_COLLECTS, the repository's own collection; STUB_LISTING is a
# listing written as it is, STUB_UNLISTED writes none, and
# STUB_LIST_STDERR has it warn on stderr in bytes that are not UTF-8.
STUB = """\
#!/usr/bin/env bash
out="${STUB_OUT:?}"
if [[ $1 == list ]]; then
  # The files the repository's own config collects: STUB_COLLECTS,
  # space-separated, as `vitest list --filesOnly --json=<path>` writes.
  printf '%s\\n' "$@" > "${out}/list-argv"
  for arg in "$@"; do
    [[ ${arg} == --json=* ]] && listing="${arg#--json=}"
  done
  entries=""
  for f in ${STUB_COLLECTS:-}; do
    entries+="${entries:+,}{\\"file\\": \\"${PWD}/${f}\\"}"
  done
  if [[ -n ${STUB_LISTING:-} ]]; then
    printf '%s' "${STUB_LISTING}" > "${listing:?}"
  elif [[ -z ${STUB_UNLISTED:-} ]]; then
    echo "[${entries}]" > "${listing:?}"
  fi
  [[ -z ${STUB_LIST_STDERR:-} ]] || printf 'warn \\377\\n' >&2
  echo "listed"
  exit "${STUB_LIST_EXIT:-0}"
fi
printf '%s\\n' "$@" > "${out}/argv"
echo "${ORG_PROPERTY_SEED} ${ORG_PROPERTY_RUNS}" > "${out}/env"
config=""
files=()
while (($#)); do
  case "$1" in
    -c) config="$2"; shift 2 ;;
    --root) shift 2 ;;
    run) shift ;;
    *) files+=("$1"); shift ;;
  esac
done
cp "${config}" "${out}/wrapper"
[[ -z ${STUB_SIGNAL:-} ]] || kill -TERM "$$"
results=""
for f in "${files[@]}"; do
  [[ ${f} == "${STUB_SKIP:-}" ]] && continue
  if [[ ${f} != "${STUB_UNRECORDED:-}" ]]; then
    held='"interrupted": false, "failed": false, "path": null'
    form='{"file": "%s", "test": "%s", "runs": %s, "seed": %s, "examples": "%s"'
    printf "${form}, %s}\\n" \\
      "${PWD}/${f}" "${f} holds" "${ORG_PROPERTY_RUNS}" "${ORG_PROPERTY_SEED}" \\
      0123456789abcdef "${held}" >> "${ORG_PROPERTY_RECORDS:?}"
  fi
  results+="${results:+,}{\\"name\\": \\"${PWD}/${f}\\", \\"assertionResults\\": [{}]}"
done
printf '%s' "${STUB_RECORDS:-}" >> "${ORG_PROPERTY_RECORDS}"
report="{\\"testResults\\": [${results}]}"
[[ -n ${STUB_NO_REPORT:-} ]] ||
  echo "${STUB_REPORT:-${report}}" > "${ORG_PROPERTY_REPORT:?}"
exit "${STUB_EXIT:-0}"
"""

# Every inherited GIT_* goes (#857), as in test_python_properties.py.
GIT_ISOLATED = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

# What the suite's own run may carry that would steer a leg: a row
# names each it wants.
STEERING = (
    "MISE_TASK_NAME",
    "ORG_PROPERTY_SEED",
    shard.VARIABLE,
    shard.REPORTS,
    shard.TASK,
)


def plant(root: Path, files: dict[str, str], *, runner: bool, env: support.Env) -> None:
    """Make `root` a git tree tracking `files`, with the stub installed."""
    subprocess.run(
        ["git", "init", "-q", str(root)], check=True, env=env(**GIT_ISOLATED)
    )
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if files:
        subprocess.run(
            ["git", "-C", str(root), "add", "-A"], check=True, env=env(**GIT_ISOLATED)
        )
    if runner:
        stub = root / "node_modules" / ".bin" / "vitest"
        stub.parent.mkdir(parents=True)
        stub.write_text(STUB)
        stub.chmod(0o755)


@dataclass(frozen=True)
class Ran:
    """A finished run: exit status, output, and what the stub saw."""

    returncode: int
    stdout: str
    stderr: str
    root: str
    argv: list[str] | None
    seed: str | None
    runs: str | None
    wrapper: str | None

    def handed(self) -> list[str]:
        """Read what the runner was handed, where a row needs it to have run.

        Returns:
            The runner's arguments.

        Raises:
            AssertionError: the runner never ran.

        """
        if self.argv is None:
            raise AssertionError("the runner never ran")
        return self.argv

    def written(self) -> str:
        """Read the wrapper config, where a row needs the runner to have run.

        Returns:
            The wrapper's text.

        Raises:
            AssertionError: the runner never ran.

        """
        if self.wrapper is None:
            raise AssertionError("the runner never ran")
        return self.wrapper


class Leg(Protocol):
    """Run the command in a planted tree, in this process."""

    def __call__(
        self,
        profile: str,
        files: dict[str, str],
        *,
        runner: bool = True,
        env: dict[str, str] | None = None,
    ) -> Ran:
        """Plant the files and run `belt typescript-properties <profile>`.

        Returns:
            The exit status, stdout and stderr, and the stub's records
            (`argv`, `seed`, `runs`, `wrapper`; None where it never ran).

        """
        ...


@pytest.fixture
def leg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Leg:
    """Give a row the command, run in a tree it plants.

    Returns:
        The runner; each call plants a tree of its own.

    """
    runs: list[Path] = []

    def ran(
        profile: str,
        files: dict[str, str],
        *,
        runner: bool = True,
        env: dict[str, str] | None = None,
    ) -> Ran:
        scratch = tmp_path / f"run{len(runs)}"
        runs.append(scratch)
        root = scratch / "repo"
        out = scratch / "out"
        out.mkdir(parents=True)
        plant(root, files, runner=runner, env=make_env)
        monkeypatch.chdir(root)
        for name in STEERING:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setenv("STUB_OUT", str(out))
        for name, value in (env or {}).items():
            monkeypatch.setenv(name, value)
        status = launcher.ended(lambda: tp.main([profile]))
        stdout, stderr = capfd.readouterr()
        for name in env or {}:
            monkeypatch.delenv(name)
        argv = out / "argv"
        seed, runs_ = (
            (out / "env").read_text().split() if argv.exists() else (None, None)
        )
        return Ran(
            returncode=status,
            stdout=stdout,
            stderr=stderr,
            root=str(root.resolve()),
            argv=argv.read_text().splitlines() if argv.exists() else None,
            seed=seed,
            runs=runs_,
            wrapper=(out / "wrapper").read_text() if argv.exists() else None,
        )

    make_env = env
    return ran


def args_after_config(argv: list[str]) -> list[str]:
    """Name the arguments the stub was handed after `-c <wrapper>`.

    Returns:
        The file filters, in order.

    """
    return argv[argv.index("-c") + 2 :]


# Nothing to run: exit 0, skipped, named.
@pytest.mark.parametrize("profile", [GATE, AUDIT, LINT])
def test_no_fast_check_skips_clean_by_name(profile: str, leg: Leg) -> None:
    """A vitest lockfile without fast-check: every leg skips."""
    files = {"pnpm-lock.yaml": LOCK_VITEST, "a.prop.test.ts": PROPERTY}
    done = leg(profile, files)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"{TASKS[profile]}: no fast-check in a tracked lockfile, skipped\n"
    )
    assert done.argv is None


def test_no_lockfile_skips_clean_by_name(leg: Leg) -> None:
    """No lockfile tracked at all: the same skip."""
    done = leg(GATE, {"a.prop.test.ts": PROPERTY})
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "test:typescript-properties: no fast-check in a tracked lockfile, skipped\n"
    )


def test_an_untracked_lockfile_is_not_read(leg: Leg) -> None:
    """A lockfile git does not track is not the repository's."""
    done = leg(GATE, {"a.prop.test.ts": PROPERTY, ".gitignore": "pnpm-lock.yaml\n"})
    assert "no fast-check in a tracked lockfile, skipped" in done.stdout


def test_no_property_file_skips_clean_by_name(leg: Leg) -> None:
    """fast-check locked, no *.prop.test.*: skipped, named."""
    done = leg(GATE, {"pnpm-lock.yaml": LOCK_BOTH, "a.test.ts": ORDINARY})
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "test:typescript-properties: no *.prop.test.{ts,tsx,mts,cts} tracked, skipped\n"
    )
    assert done.argv is None


# Properties tracked, but nothing the leg may run them with.
def test_no_vitest_in_the_lockfile_is_red(leg: Leg) -> None:
    """fast-check locked, vitest not: red, named."""
    done = leg(GATE, {"pnpm-lock.yaml": LOCK_FC_ONLY, "a.prop.test.ts": PROPERTY})
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: *.prop.test.* tracked but the lockfile pins"
        " no vitest —\n"
        "  the leg runs properties with the repository's own vitest (#1549)\n"
    )


def test_vitest_not_installed_is_red(leg: Leg) -> None:
    """Locked but no node_modules/.bin/vitest: red, with the remedy."""
    done = leg(
        GATE, {"pnpm-lock.yaml": LOCK_BOTH, "a.prop.test.ts": PROPERTY}, runner=False
    )
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: vitest is in the lockfile but not installed"
        " — install from the\n"
        "  lockfile first (pnpm install --frozen-lockfile, or npm ci)\n"
    )


def test_a_bad_audit_seed_is_a_usage_error(leg: Leg) -> None:
    """ORG_PROPERTY_SEED that is not an integer: exit 2, named."""
    done = leg(
        AUDIT,
        {"pnpm-lock.yaml": LOCK_BOTH, "a.prop.test.ts": PROPERTY},
        env={"ORG_PROPERTY_SEED": "seven"},
    )
    assert done.returncode == 2
    assert (
        "ORG_PROPERTY_SEED must be a non-negative integer, got 'seven'" in done.stderr
    )


def test_a_bad_seed_with_no_fast_check_is_the_skip(leg: Leg) -> None:
    """Nothing to run reads no seed: the skip, as the task's guard was first."""
    done = leg(AUDIT, {"a.prop.test.ts": PROPERTY}, env={"ORG_PROPERTY_SEED": "seven"})
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        "audit:typescript-properties: no fast-check in a tracked lockfile, skipped\n",
        "",
    )


def test_a_bad_seed_with_no_property_file_is_the_skip(leg: Leg) -> None:
    """fast-check locked, no property file: nothing to run reads no seed (#2885)."""
    done = leg(AUDIT, {"pnpm-lock.yaml": LOCK_BOTH}, env={"ORG_PROPERTY_SEED": "seven"})
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        (
            "audit:typescript-properties: no *.prop.test.{ts,tsx,mts,cts} tracked,"
            " skipped\n"
        ),
        "",
    )


NO_PROPERTY = "no *.prop.test.{ts,tsx,mts,cts} tracked"


@pytest.mark.parametrize(
    "case",
    [
        (GATE, NO_PROPERTY, "a.prop.test.ts"),
        (AUDIT, NO_PROPERTY, "a.prop.test.ts"),
        (LINT, "no TypeScript or JavaScript tracked", "a.js"),
    ],
    ids=[GATE, AUDIT, LINT],
)
def test_the_population_or_the_skip(
    case: tuple[str, str, str],
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first step (#2885): no fast-check, no file, then the pins and files."""
    name, none, path = case
    monkeypatch.chdir(tmp_path)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / path).write_text("")
    track(tmp_path)
    assert tp.population(name) == Skip("no fast-check in a tracked lockfile")
    (tmp_path / "pnpm-lock.yaml").write_text(LOCK_BOTH)
    track(tmp_path)
    assert tp.population(name) == Skip(none)
    (tmp_path / path).write_text("")
    track(tmp_path)
    assert tp.population(name) == tp.Population({"fast-check", "vitest"}, [path])


def test_a_bad_seed_raises_the_usage_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """The command raises it, for the launcher to write: status 2, no subject."""
    files = {"pnpm-lock.yaml": LOCK_BOTH, "a.prop.test.ts": PROPERTY}
    plant(tmp_path, files, runner=False, env=env)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_PROPERTY_SEED", "seven")
    with pytest.raises(findings.RefusedError) as refused:
        tp.main([AUDIT])
    got = refused.value
    assert (str(got), got.subject, got.status, got.task) == (
        "ORG_PROPERTY_SEED must be a non-negative integer, got 'seven'",
        "",
        2,
        "audit:typescript-properties",
    )


def test_no_vitest_pinned_raises_the_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runner's reader raises it, the remedy its detail, status 1."""
    monkeypatch.setenv("MISE_TASK_NAME", "test:typescript-properties")
    with pytest.raises(findings.RefusedError) as refused:
        tp.runner({"fast-check"})
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status) == (
        "*.prop.test.* tracked but the lockfile pins no vitest —",
        ("the leg runs properties with the repository's own vitest (#1549)",),
        "",
        1,
    )


def test_a_malformed_shard_raises_the_usage_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The leg raises it, in the shard reader's words, status 2."""
    monkeypatch.setenv("MISE_TASK_NAME", "test:typescript-properties")
    monkeypatch.setenv(shard.VARIABLE, "0/2")
    with pytest.raises(findings.RefusedError) as refused:
        tp.shard_named()
    got = refused.value
    assert (str(got), got.subject, got.status) == (
        "ORG_SHARD='0/2' is not a shard (k/n, 1 <= k <= n)",
        "",
        2,
    )


GATE_FILES = {
    "pnpm-lock.yaml": LOCK_BOTH,
    "vitest.config.ts": "export default {};\n",
    "src/a.prop.test.ts": PROPERTY,
    "src/b.prop.test.tsx": PROPERTY,
    "src/c.test.ts": ORDINARY,
    "vendor/v.prop.test.ts": PROPERTY,
}
AUDIT_FILES = {"pnpm-lock.yaml": LOCK_BOTH, "a.prop.test.ts": PROPERTY}


# The gate leg: the fixed seed, and only the property files.
def test_the_runner_gets_the_fixed_seed_and_only_property_files(leg: Leg) -> None:
    """Seed 1336, 200 runs, the two property files and nothing else."""
    done = leg(GATE, GATE_FILES)
    assert done.returncode == 0, done.stderr
    assert (done.seed, done.runs) == ("1336", "200")
    argv = done.handed()
    assert argv[:3] == ["run", "--root", done.root]
    assert argv[3] == "-c"
    assert argv[4].endswith("/org-property.config.mts"), argv
    assert args_after_config(argv) == ["src/a.prop.test.ts", "src/b.prop.test.tsx"]
    asked = (Path(done.root).parent / "out" / "list-argv").read_text().splitlines()
    assert asked[:2] == ["list", "--filesOnly"]
    assert re.fullmatch(r"--json=.*/collected\.json", asked[2]), asked
    assert asked[3:] == ["--root", done.root]
    assert done.stdout == (
        "test:typescript-properties: seed 1336, 200 runs per property,"
        " vitest.config.ts\n"
        "fast-check: src/a.prop.test.ts holds: 200 runs, seed 1336,"
        " examples 0123456789abcdef\n"
        "fast-check: src/b.prop.test.tsx holds: 200 runs, seed 1336,"
        " examples 0123456789abcdef\n"
        "test:typescript-properties: every property file held\n"
    )


def test_two_runs_hand_the_runner_the_same_seed(leg: Leg) -> None:
    """Deterministic: the seed does not move between runs."""
    first, second = (
        leg(GATE, GATE_FILES),
        leg(GATE, GATE_FILES),
    )
    assert (first.seed, first.handed()[5:]) == (second.seed, second.handed()[5:])


def test_the_gate_ignores_a_given_seed(leg: Leg) -> None:
    """ORG_PROPERTY_SEED is the audit's replay, never the gate's."""
    done = leg(GATE, GATE_FILES, env={"ORG_PROPERTY_SEED": "7"})
    assert done.seed == "1336"


def test_the_wrapper_imports_the_repository_config(leg: Leg) -> None:
    """The repo's config, the exact files and the belt's setup file."""
    done = leg(GATE, GATE_FILES)
    assert (
        f"import * as repo from {json.dumps(done.root + '/vitest.config.ts')};"
        in done.written()
    )
    assert (
        'const files = ["src/a.prop.test.ts", "src/b.prop.test.tsx"];' in done.written()
    )
    assert 'const exclude = ["**/node_modules/**", "**/.git/**"];' in done.written()
    assert re.search(r'const setup = ".*/org-property-setup\.mts";', done.written())
    assert (
        "project.config.setupFiles = [...project.config.setupFiles, setup];"
        in done.written()
    )
    assert REPORTERS in done.written()


@pytest.mark.parametrize(("body", "files"), [(GATE, GATE_FILES), (AUDIT, AUDIT_FILES)])
def test_every_project_has_no_per_test_limit(
    body: str,
    files: dict[str, str],
    leg: Leg,
) -> None:
    """No per-test limit per project, in both profiles; hooks untouched (#2144)."""
    done = leg(body, files)
    assert done.returncode == 0, done.stderr
    written = done.written()
    assert "project.config.testTimeout = 0;" in written
    assert "hookTimeout =" not in written


def test_a_config_without_projects_narrows_include(leg: Leg) -> None:
    """No test.projects: include is exactly the tracked property files."""
    done = leg(GATE, GATE_FILES)
    assert (
        "const narrowed = test.projects === undefined"
        " ? { include: files, exclude } : {};"
    ) in done.written()
    assert "...narrowed," in done.written()


def test_no_repository_config_still_runs(leg: Leg) -> None:
    """No vitest config: the wrapper stands alone, named so."""
    files = {k: v for k, v in GATE_FILES.items() if k != "vitest.config.ts"}
    done = leg(GATE, files)
    assert done.returncode == 0, done.stderr
    assert "200 runs per property, no vitest config\n" in done.stdout
    assert "let config: any = {};" in done.written()
    assert "import * as repo" not in done.written()


def test_vitest_config_wins_over_vite_config(leg: Leg) -> None:
    """Follow vitest's own lookup order: vitest.config.* first."""
    files = {**GATE_FILES, "vite.config.ts": "export default {};\n"}
    done = leg(GATE, files)
    assert "200 runs per property, vitest.config.ts\n" in done.stdout


def test_a_config_excluding_the_properties_passes(leg: Leg) -> None:
    """The repo's own run collects only ordinary tests: green."""
    done = leg(GATE, GATE_FILES, env={"STUB_COLLECTS": "src/c.test.ts"})
    assert done.returncode == 0, done.stderr
    assert done.argv is not None


def test_a_config_collecting_a_property_is_red_by_name(leg: Leg) -> None:
    """The repo's own run would run a property unseeded: red, the fix."""
    done = leg(
        GATE, GATE_FILES, env={"STUB_COLLECTS": "src/c.test.ts src/b.prop.test.tsx"}
    )
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: the repository's own vitest run collects"
        " these property files,\n"
        "  so its test task runs them a second time with no seed:\n"
        "    src/b.prop.test.tsx\n"
        "  add the property pattern to test.exclude in vitest.config.ts,"
        " beside vitest's\n"
        "  defaults (configDefaults from vitest/config):\n"
        '    exclude: [...configDefaults.exclude, "**/*.prop.test.*"],\n'
    )
    assert done.argv is None, "nothing may run before the refusal"


def test_a_collected_property_with_no_config_names_one_to_write(leg: Leg) -> None:
    """No vitest config tracked: the remedy names the file to create."""
    files = {k: v for k, v in GATE_FILES.items() if k != "vitest.config.ts"}
    done = leg(GATE, files, env={"STUB_COLLECTS": "src/a.prop.test.ts"})
    assert done.returncode == 1
    assert (
        "  add the property pattern to test.exclude in a vitest.config.ts,"
        " beside vitest's\n"
    ) in done.stderr


def test_a_listing_that_fails_is_red(leg: Leg) -> None:
    """Refuse when vitest cannot resolve the repo's config: red, its output kept.

    Its standard error is kept too, in its place, and bytes that are not
    UTF-8 are replaced rather than ending the leg.
    """
    done = leg(GATE, GATE_FILES, env={"STUB_LIST_EXIT": "1", "STUB_LIST_STDERR": "1"})
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: vitest could not list the files the"
        " repository's own config collects:\n  warn \ufffd\n  listed\n"
    )


def test_the_audit_does_not_ask(leg: Leg) -> None:
    """The refusal is the gate's: the audit runs regardless."""
    done = leg(AUDIT, AUDIT_FILES, env={"STUB_COLLECTS": "a.prop.test.ts"})
    assert done.returncode == 0, done.stderr


def test_a_failing_property_is_red(leg: Leg) -> None:
    """The runner's red is the leg's red, its status kept."""
    done = leg(GATE, GATE_FILES, env={"STUB_EXIT": "1"})
    assert done.returncode == 1
    assert "every property file held" not in done.stdout


def test_a_file_that_left_no_record_is_red_by_name(leg: Leg) -> None:
    """In the report, and fast-check recorded nothing of it: red (#2104, #3057)."""
    done = leg(GATE, GATE_FILES, env={"STUB_UNRECORDED": "src/a.prop.test.ts"})
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: the run is not what it was dealt:\n"
        "  src/a.prop.test.ts: ran, and fast-check recorded no property\n"
    )
    assert "every property file held" not in done.stdout


def test_a_file_the_runner_did_not_run_is_red(leg: Leg) -> None:
    """Green from the runner but a file absent from its report: red."""
    done = leg(GATE, GATE_FILES, env={"STUB_SKIP": "src/b.prop.test.tsx"})
    assert done.returncode == 1
    assert (
        "test:typescript-properties: the run is not what it was dealt:\n"
        "  src/b.prop.test.tsx: did not run, or ran no test\n"
    ) in done.stderr


# Two inline projects, one with a globalSetup, and one declared as a
# string: the config #2104 found refused.
PROJECTS_CONFIG = """\
export default {
  test: {
    projects: [
      { test: { name: "unit", include: ["tests/unit/**/*.test.ts"] } },
      {
        test: {
          name: "stack",
          include: ["tests/stack/**/*.test.ts"],
          globalSetup: ["./global-setup.ts"],
        },
      },
      "packages/*",
    ],
  },
};
"""


# A config with test.projects: every project seeded, none refused.
def test_the_staged_wrapper_seeds_projects_and_does_not_refuse() -> None:
    """No refusal for test.projects; the onInit reporter is there."""
    with tempfile.TemporaryDirectory() as scratch:
        config = Path(scratch, "vitest.config.ts")
        config.write_text(PROJECTS_CONFIG)
        staged = Path(scratch, "staged")
        staged.mkdir()
        tp.stage(staged, str(config), ["tests/unit/h.prop.test.ts"])
        wrapper = (staged / "org-property.config.mts").read_text()
    assert "throw" not in wrapper
    assert "does not inherit the root setupFiles the belt" not in wrapper
    assert "onInit(vitest: any) {" in wrapper
    assert "for (const project of vitest.projects) {" in wrapper
    assert (
        "project.config.setupFiles = [...project.config.setupFiles, setup];" in wrapper
    )
    assert "project.config.exclude = [...exclude];" in wrapper
    assert "project.config.testTimeout = 0;" in wrapper
    assert REPORTERS in wrapper


def test_each_project_s_property_runs_seeded_and_an_orphan_is_red(leg: Leg) -> None:
    """A property per project prints seed 1336; one no project has is red."""
    files = {
        "pnpm-lock.yaml": LOCK_BOTH,
        "vitest.config.ts": PROJECTS_CONFIG,
        "tests/unit/h.prop.test.ts": PROPERTY,
        "tests/stack/trig.prop.test.ts": PROPERTY,
        "orphan/o.prop.test.ts": PROPERTY,
    }
    done = leg(GATE, files, env={"STUB_SKIP": "orphan/o.prop.test.ts"})
    assert done.returncode == 1
    for name in ("tests/stack/trig.prop.test.ts", "tests/unit/h.prop.test.ts"):
        assert f"fast-check: {name} holds: 200 runs, seed 1336," in done.stdout
    assert done.stderr == (
        "test:typescript-properties: the run is not what it was dealt:\n"
        "  orphan/o.prop.test.ts: did not run, or ran no test\n"
    )


# The cron leg: a printed seed and a far larger run count.
def test_the_audit_prints_its_seed_first_and_honours_a_given_one(leg: Leg) -> None:
    """ORG_PROPERTY_SEED reproduces a run; the seed line comes first."""
    done = leg(AUDIT, AUDIT_FILES, env={"ORG_PROPERTY_SEED": "7"})
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(
        "audit:typescript-properties: seed 7 (reproduce: ORG_PROPERTY_SEED=7)\n"
    ), done.stdout
    assert (done.seed, done.runs) == ("7", "10000")


def test_an_unset_seed_is_random_and_printed(leg: Leg) -> None:
    """No seed given: a fresh one, and the printed one is the one used."""
    done = leg(AUDIT, AUDIT_FILES)
    printed = re.match(
        r"audit:typescript-properties: seed (\d+)"
        r" \(reproduce: ORG_PROPERTY_SEED=\1\)\n",
        done.stdout,
    )
    assert printed is not None, done.stdout
    assert done.seed == typed_std.group(printed, 1)


def test_a_failure_says_where_the_example_lands(leg: Leg) -> None:
    """Red at a seed: vitest's status, the seed and the remedy on stderr."""
    done = leg(AUDIT, AUDIT_FILES, env={"ORG_PROPERTY_SEED": "7", "STUB_EXIT": "3"})
    assert done.returncode == 3
    assert done.stderr == (
        "audit:typescript-properties: seed 7 — commit each counterexample above"
        " as a fixed\n"
        "  example of its property, with its fix, and the gate replays it\n"
    )


@pytest.mark.parametrize(
    "left",
    [{"STUB_NO_REPORT": "1"}, {"STUB_REPORT": "{"}],
    ids=["none written", "cut short"],
)
def test_an_audit_that_did_not_finish_names_no_counterexample(
    left: dict[str, str], leg: Leg
) -> None:
    """Out of memory, status 134, no report to read: said as that (#3057)."""
    env = {"ORG_PROPERTY_SEED": "7", "STUB_EXIT": "134"}
    done = leg(AUDIT, AUDIT_FILES, env=env | left)
    assert done.returncode == 134
    assert done.stderr == (
        "audit:typescript-properties: vitest ended with status 134 and left no"
        " report: the run did not finish\n"
    )


@pytest.mark.parametrize(
    ("ended", "said"),
    [
        ({"STUB_NO_REPORT": "1"}, "the run did not finish\n"),
        ({}, "seed 7 — commit each counterexample above as a fixed\n"),
    ],
    ids=["with no report", "with a report"],
)
def test_a_failure_found_is_replayed_however_the_run_ended(
    ended: dict[str, str], said: str, leg: Leg
) -> None:
    """A failed record beside either end: its replay parameters are printed."""
    failed = (
        '{"file": "a.prop.test.ts", "test": "n < 10", "runs": 6, "seed": 7,'
        ' "interrupted": false, "examples": "4b425b931b846f20", "failed": true,'
        ' "path": "5:1:0"}\n'
    )
    env = {"ORG_PROPERTY_SEED": "7", "STUB_EXIT": "134", "STUB_RECORDS": failed}
    done = leg(AUDIT, AUDIT_FILES, env=env | ended)
    assert done.returncode == 134
    assert done.stdout.endswith(
        "fast-check: a.prop.test.ts holds: 10000 runs, seed 7,"
        " examples 0123456789abcdef\n"
        "fast-check: n < 10: 6 runs, seed 7, examples 4b425b931b846f20\n"
        'failed: a.prop.test.ts: n < 10: replay with { seed: 7, path: "5:1:0" }\n'
    )
    assert said in done.stderr


def test_a_failure_with_no_counterexample_replays_by_its_seed() -> None:
    """Too many examples skipped: fast-check has no path to give."""
    skipped = replace(record(runs=0, seed=7, interrupted=True), failed=True)
    assert skipped.replay() == "failed: a.prop.test.ts: x: replay with { seed: 7 }"


def lint(files: dict[str, str], *, leg: Leg) -> Ran:
    """Run the lint with fast-check locked.

    Returns:
        The finished run.

    """
    return leg(LINT, {"pnpm-lock.yaml": LOCK_BOTH, **files}, runner=False)


class Judge(Protocol):
    """Judge planted files with the lint's own judgment, in this process."""

    def __call__(self, files: dict[str, str]) -> tuple[int, str]:
        """Write the files and judge them all.

        Returns:
            1 with a finding, else 0, and the findings, a line each.

        """
        ...


@pytest.fixture
def judge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Judge:
    """Give a row the lint's judgment over files it plants, by relative name.

    Returns:
        The judge.

    """
    monkeypatch.chdir(tmp_path)

    def judged(files: dict[str, str]) -> tuple[int, str]:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        found = tp.lint_findings(list(files))
        return (1 if found else 0), "".join(f"{line}\n" for line in found)

    return judged


# The judgment itself, in process: imports outside a property file, and
# restated seeds and times, by name.
def test_an_import_outside_a_property_file_is_red_by_name(judge: Judge) -> None:
    """Every import form, in an ordinary test and a .js file."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY,
        "src/plain.test.ts": PROPERTY,
        "src/more.ts": (
            'import fc from "fast-check";\n'
            'const m = await import("fast-check/lib/x");\n'
            'const r = require("@fast-check/jest");\n'
            'import "@fast-check/worker";\n'
        ),
        "src/helper.prop.test.js": 'export * from "fast-check";\n',
    })
    assert status == 1
    suffix = " but is not a *.prop.test.{ts,tsx,mts,cts} file\n"
    for site, package in (
        ("src/helper.prop.test.js:1", "fast-check"),
        ("src/more.ts:1", "fast-check"),
        ("src/more.ts:2", "fast-check"),
        ("src/more.ts:3", "@fast-check/jest"),
        ("src/more.ts:4", "@fast-check/worker"),
        ("src/plain.test.ts:1", "@fast-check/vitest"),
    ):
        assert f"{site}: imports {package}{suffix}" in out
    assert "a.prop.test.ts" not in out


@pytest.mark.parametrize(
    ("site", "what"),
    [
        ("g.prop.test.cts:4", "configureGlobal()"),
        ("h.prop.test.mts:4", "seed"),
        ("n.prop.test.tsx:4", "numRuns"),
        ("s.prop.test.ts:4", "seed"),
    ],
)
def test_a_property_restating_the_seed_is_red_by_name(
    site: str, what: str, judge: Judge
) -> None:
    """seed, shorthand seed, numRuns, configureGlobal: each named."""
    status, out = judge({
        "s.prop.test.ts": PROPERTY + "fc.assert(p, { seed: 4 });\n",
        "h.prop.test.mts": PROPERTY + "fc.assert(p, { seed });\n",
        "n.prop.test.tsx": PROPERTY
        + 'test.prop([fc.nat()], { numRuns: 5 })("x", () => true);\n',
        "g.prop.test.cts": PROPERTY + "fc.configureGlobal({});\n",
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    assert f"{site}: restates {what}{tail}" in out


def test_a_property_setting_its_own_time_is_red_by_name(judge: Judge) -> None:
    """Each of the six forms #2144 names, by name, file and line."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + 'test.prop([fc.nat()])("x", (n) => n >= 0, 20_000);\n',
        "b.prop.test.ts": PROPERTY
        + 'it("x", { timeout: 9000 }, () => {});\n'
        + 'test("y", () => {\n  return;\n}, { timeout });\n',
        "c.prop.test.ts": PROPERTY + "vi.setConfig({ testTimeout: 1 });\n",
        "d.prop.test.ts": PROPERTY + "fc.assert(p, { timeout: 100 });\n",
        "e.prop.test.ts": PROPERTY
        + 'test.prop([fc.nat()], { interruptAfterTimeLimit: 5 })("x", f);\n',
        "f.prop.test.ts": PROPERTY + "fc.assert(p, { skipAllAfterTimeLimit: 5 });\n",
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    for site, what in (
        ("a.prop.test.ts:4", "a per-test timeout (test()'s third argument)"),
        ("b.prop.test.ts:4", "vitest's timeout option"),
        ("b.prop.test.ts:7", "vitest's timeout option"),
        ("c.prop.test.ts:4", "vi.setConfig()"),
        ("d.prop.test.ts:4", "fast-check's timeout"),
        ("e.prop.test.ts:4", "interruptAfterTimeLimit"),
        ("f.prop.test.ts:4", "skipAllAfterTimeLimit"),
    ):
        assert f"{site}: restates {what}{tail}" in out
    assert out.count(": restates ") == 7, out


@pytest.mark.parametrize(
    ("line", "what"),
    [
        (
            "fc.assert(p, { plugins: [fc.interruptAfterTimeLimit(200)] });",
            "interruptAfterTimeLimit()",
        ),
        ("fc.installGlobalPlugin(mine);", "installGlobalPlugin()"),
        ("fc.assert(p, { plugins: [fc.timeout(200)] });", "fc.timeout()"),
        ("fc.assert(p, { noGlobalPlugins: true });", "noGlobalPlugins"),
        ("fc.assert(p, { noDefaultPlugins: true });", "noDefaultPlugins"),
    ],
)
def test_fast_check_5_s_spellings_are_red_by_line(
    line: str, what: str, judge: Judge
) -> None:
    """A limit or a plugin switch, as 5 writes it: named once, at its line (#3057)."""
    assert judge({"a.prop.test.ts": f"{PROPERTY}{line}\n"}) == (
        1,
        (
            f"a.prop.test.ts:4: restates {what}; the belt's seed, run count and"
            " time bound own every property\n"
        ),
    )


def test_a_quote_in_a_regex_hides_no_bound(judge: Judge) -> None:
    """A regex literal's quote masks nothing: each bound still red."""
    status, out = judge({
        "a.prop.test.ts": 'import fc from "fast-check";\n'
        "const q = /'/; fc.assert(p, { seed: 1, timeout: 9 });\n"
        'const r = /"/; fc.assert(p, { numRuns: 5 });\n',
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    for site, what in (
        ("a.prop.test.ts:2", "seed"),
        ("a.prop.test.ts:2", "fast-check's timeout"),
        ("a.prop.test.ts:3", "numRuns"),
    ):
        assert f"{site}: restates {what}{tail}" in out
    assert out.count(": restates ") == 3, out


@pytest.mark.parametrize(
    ("site", "what"),
    [
        ("a.prop.test.ts:4", "fast-check's timeout"),
        ("a.prop.test.ts:5", "vi.setConfig()"),
    ],
)
def test_a_bound_named_in_text_is_red(site: str, what: str, judge: Judge) -> None:
    """A comment or string naming a bound reds: loud, never silent."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + "// fc.assert(p, { timeout: 1 })\n"
        + 'const note = "vi.setConfig({})";\n',
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    assert f"{site}: restates {what}{tail}" in out


def test_a_two_argument_call_and_other_options_are_clean(judge: Judge) -> None:
    """A number inside a body, and options without timeout: clean."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + 'it("waits, 5000", () => {\n  expect(Math.max(f(1), 5)).toBe(5);\n});\n'
        + 'it("named", { retry: 2 }, () => {});\n',
    })
    assert (status, out) == (0, "")


def test_clean_files_pass_and_text_is_not_an_import(leg: Leg) -> None:
    """A property file importing it, and the name in a string: clean."""
    done = lint(
        {
            "a.prop.test.ts": PROPERTY,
            "b.ts": 'export const name = "fast-check";\n// from fast-check\n',
        },
        leg=leg,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:typescript-properties: 2 file(s) clean\n"


def test_a_finding_reds_the_lint_by_name(leg: Leg) -> None:
    """Each finding under the one sentence, exit 1."""
    done = lint({"b.ts": 'import fc from "fast-check";\n'}, leg=leg)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == (
        "lint:typescript-properties: properties live in *.prop.test.* files and"
        " take the belt's bounds:\n"
        "  b.ts:1: imports fast-check but is not a *.prop.test.{ts,tsx,mts,cts}"
        " file\n"
    )


def test_vendored_code_is_not_the_repository_s(leg: Leg) -> None:
    """vendor/ is upstream's code (the belt's walk rule)."""
    done = lint({"vendor/x.ts": 'import fc from "fast-check";\n'}, leg=leg)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "lint:typescript-properties: no TypeScript or JavaScript tracked, skipped\n"
    )


# The lint reads a property file's code: strings and comments blank.
def test_strings_and_comments_blank_with_offsets_kept() -> None:
    """Each literal form, escapes and a template's code included."""
    rows = (
        ('a("x\\"y", 1)', 'a("    ", 1)'),
        ("a('it''s')", "a('  '' ')"),
        ("a(/* x */ 1) // y\nb()", "a(        1)     \nb()"),
        ("a(1) /* open", "a(1)        "),
        ('a("open\nb()', 'a("    \nb()'),
        ("{ x } }", "{ x } }"),
        ('a("", 1)', 'a("", 1)'),
        ('a("\\"", 1)', 'a("  ", 1)'),
        ('a("open', 'a("    '),
        ('"ab\\', '"   '),
        ("`ab\\", "`   "),
        ("// x\ny\nz", "    \ny\nz"),
        ("a(1) // open", "a(1)        "),
        ("/*/ x */ y", "         y"),
        ("`a`'b'", "` `' '"),
    )
    for text, want in rows:
        assert tp.masked(text) == want


def test_a_template_s_code_is_code_and_its_close_closes_it() -> None:
    """Text blanks, `${...}` stays code, and code follows the closing backtick.

    The first row ends in code, so a scanner that loses its place at a
    `${` fails here rather than running on.
    """
    rows = (
        ("`ab${c}` + x", "`  ${c}` + x"),
        ("a(`t\\`${b({ c: 1 })}u`)", "a(`   ${b({ c: 1 })} `)"),
        ("`a${'x'}b`", "` ${' '} `"),
        ("`a${bc}d` + e", "` ${bc} ` + e"),
    )
    for text, want in rows:
        assert tp.masked(text) == want


def test_a_timeout_is_vitest_s_only_inside_a_test_s_options() -> None:
    """Before a test's options object it is fast-check's; inside it, vitest's."""
    text = 'fc.assert(p, { timeout: 1 });\nit("x", { timeout: 2 }, () => {});\n'
    tail = "; the belt's seed, run count and time bound own every property"
    assert tp.time_bounds("a.prop.test.ts", text) == [
        f"a.prop.test.ts:1: restates fast-check's timeout{tail}",
        f"a.prop.test.ts:2: restates vitest's timeout option{tail}",
    ]


def test_an_unclosed_call_and_a_bare_chain_still_read() -> None:
    """An unclosed group runs to the end; `test.each` uncalled stops."""
    assert tp.arguments_of("(a, b", 0) == ([(1, 2), (3, 5)], 5)
    assert len(tp.test_calls("test.each(rows);")) == 1


# vitest's report and file list, each refused by name when misshapen.
def test_a_report_of_the_wrong_shape(tmp_path: Path) -> None:
    """Each field the leg reads, by name."""
    rows = (
        ("[]", "the report is not an object"),
        ('{"testResults": "x"}', "testResults is not a list"),
        ('{"testResults": [5]}', "testResults[0] is not an object"),
        ('{"testResults": [{"name": 3}]}', "testResults[0].name is not a string"),
        (
            '{"testResults": [{"name": "a", "assertionResults": "x"}]}',
            "testResults[0].assertionResults is not a list",
        ),
        ('{"a": 1, "a": 2}', 'duplicate key "a"'),
    )
    report = tmp_path / "report.json"
    for text, why in rows:
        report.write_text(text)
        with pytest.raises(findings.RefusedError) as refused:
            tp.reported(report)
        assert str(refused.value) == f"no vitest JSON report at {report} ({why})"


def test_a_report_the_runner_never_wrote_is_red(leg: Leg) -> None:
    """A green vitest that wrote no report: red, named."""
    done = leg(GATE, GATE_FILES, env={"STUB_NO_REPORT": "1"})
    assert done.returncode == 1
    said = re.sub(r"at \S+/report\.json", "at REPORT", done.stderr)
    assert said == (
        "test:typescript-properties: no vitest JSON report at REPORT"
        " (FileNotFoundError)\n"
    )
    assert "every property file held" not in done.stdout


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        ("{}", "the listing is not a list"),
        ("[3]", "listing[0] is not an object"),
        ("[{}]", "listing[0].file is not a string"),
        (None, "FileNotFoundError"),
    ],
    ids=["not a list", "not an object", "no file", "none written"],
)
def test_a_listing_the_leg_cannot_read_is_red(
    listing: str | None, why: str, leg: Leg
) -> None:
    """The list itself, an entry, its file, and no list: each by name."""
    env = {"STUB_UNLISTED": "1"} if listing is None else {"STUB_LISTING": listing}
    done = leg(GATE, GATE_FILES, env=env)
    assert done.returncode == 1
    said = re.sub(r"at \S+/collected\.json", "at LIST", done.stderr)
    assert said == (
        f"test:typescript-properties: no readable vitest file list at LIST ({why})\n"
    )
    assert done.argv is None, "nothing may run before the refusal"


# A shard is a share of the runs (#3057).
@pytest.mark.parametrize("total", [200, 10_000])
@pytest.mark.parametrize("n", [1, 4, 7, 128])
def test_the_shards_runs_are_the_whole_run(total: int, n: int) -> None:
    """Divisible or not: they sum to it, no two differ by more than one."""
    dealt = [tp.share(total, 1336, k, n) for k in range(1, n + 1)]
    runs = [part.runs for part in dealt]
    assert sum(runs) == total
    assert runs == sorted(runs, reverse=True)
    assert runs[0] - runs[-1] == (1 if total % n else 0)
    assert [part.seed for part in dealt] == list(range(1336, 1336 + n))


def test_one_of_one_is_the_whole_run_at_the_base() -> None:
    """Unsharded: every run, at the seed as it is."""
    assert tp.share(200, 1336, 1, 1) == tp.Share(200, 1336)


def test_a_seed_past_fast_check_s_bound_begins_again() -> None:
    """The last seed fast-check takes, then 0: a shard's, or one given."""
    assert tp.share(10, 2**31 - 1, 1, 2).seed == 2**31 - 1
    assert tp.share(10, 2**31 - 1, 2, 2).seed == 0


@pytest.mark.parametrize("spec", ["", "1/1"])
def test_no_shard_is_one_of_one(spec: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset, empty or 1/1: the whole run."""
    monkeypatch.setenv(shard.VARIABLE, spec)
    assert tp.shard_named() == (1, 1)
    monkeypatch.delenv(shard.VARIABLE)
    assert tp.shard_named() == (1, 1)


def test_a_shard_runs_every_file_at_its_share(leg: Leg, tmp_path: Path) -> None:
    """2/3 of 200: both files, 67 runs, the next seed, said and reported."""
    reports = tmp_path / "reports"
    env = {
        "ORG_SHARD": "2/3",
        "ORG_SHARD_REPORTS": str(reports),
        "ORG_SHARD_TASK": "test:typescript-properties",
    }
    done = leg(GATE, GATE_FILES, env=env)
    assert done.returncode == 0, done.stderr
    assert (done.seed, done.runs) == ("1337", "67")
    assert args_after_config(done.handed()) == [
        "src/a.prop.test.ts",
        "src/b.prop.test.tsx",
    ]
    assert done.stdout.startswith(
        "test:typescript-properties: shard 2/3, 67 of 200 runs\n"
        "test:typescript-properties: seed 1337, 67 runs per property,"
        " vitest.config.ts\n"
    ), done.stdout
    (report,) = shard.load(reports)
    assert (report["runner"], report["scope"]) == ("typescript-properties", "")
    assert report["population"] == ["runs 1/3", "runs 2/3", "runs 3/3"]
    assert report["ran"] == ["runs 2/3"]


def test_the_shards_union_is_the_whole_run(leg: Leg, tmp_path: Path) -> None:
    """1/2 and 2/2 report the whole; 2/2 alone does not."""
    task = "test:typescript-properties"
    reports = tmp_path / "reports"
    env = {"ORG_SHARD_REPORTS": str(reports), "ORG_SHARD_TASK": task}
    leg(GATE, GATE_FILES, env={**env, "ORG_SHARD": "2/2"})
    assert shard.union(shard.load(reports), {task: 2}) == [
        f"{task}: typescript-properties: shard(s) 1 of 2 reported nothing",
        f"{task}: typescript-properties: ran on no shard: runs 1/2",
    ]
    leg(GATE, GATE_FILES, env={**env, "ORG_SHARD": "1/2"})
    assert shard.union(shard.load(reports), {task: 2}) == []


def test_an_audit_s_shard_prints_the_seed_that_replays_it(leg: Leg) -> None:
    """2/2 from 7: seed 8 is what it ran, so 8 is what it says to give."""
    done = leg(AUDIT, AUDIT_FILES, env={"ORG_PROPERTY_SEED": "7", "ORG_SHARD": "2/2"})
    assert done.returncode == 0, done.stderr
    assert (done.seed, done.runs) == ("8", "5000")
    assert done.stdout.startswith(
        "audit:typescript-properties: seed 8 (reproduce: ORG_PROPERTY_SEED=8)\n"
        "audit:typescript-properties: shard 2/2, 5000 of 10000 runs\n"
    ), done.stdout


def test_a_malformed_shard_is_the_usage_exit(leg: Leg) -> None:
    """ORG_SHARD=0/2 is refused by name, exit 2, nothing run."""
    done = leg(GATE, GATE_FILES, env={"ORG_SHARD": "0/2"})
    assert done.returncode == 2
    assert done.stderr == (
        "test:typescript-properties: ORG_SHARD='0/2' is not a shard"
        " (k/n, 1 <= k <= n)\n"
    )
    assert done.argv is None


# The lockfile reader: what the lockfiles carry, each name once.
@pytest.mark.parametrize(
    ("locks", "want"),
    [
        ([LOCK_BOTH], {"fast-check", "vitest"}),
        ([LOCK_VITEST], {"vitest"}),
        ([LOCK_FC_ONLY, LOCK_VITEST], {"fast-check", "vitest"}),
        (["packages:\n"], set()),
    ],
    ids=["both", "vitest alone", "two lockfiles read together", "neither"],
)
def test_the_lockfiles_name_what_they_carry(
    locks: list[str], want: set[str], tmp_path: Path
) -> None:
    """Every lockfile is read together."""
    paths = []
    for at, text in enumerate(locks):
        path = tmp_path / f"lock{at}.yaml"
        path.write_text(text)
        paths.append(str(path))
    assert want == tp.carried(paths)


@pytest.mark.parametrize(
    ("planted", "reason"),
    [
        (None, "[Errno 2] No such file or directory: 'a.ts'"),
        (b"\xff\xfe", "not UTF-8: byte 0 cannot be decoded"),
    ],
    ids=["missing", "not UTF-8"],
)
def test_a_file_the_lint_cannot_read_is_named(
    planted: bytes | None,
    reason: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source it cannot read is a finding, never a pass."""
    monkeypatch.chdir(tmp_path)
    if planted is not None:
        (tmp_path / "a.ts").write_bytes(planted)
    assert [f"a.ts: {reason}"] == tp.lint_findings(["a.ts"])


def test_the_lint_goes_on_past_a_file_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A spaced `vi . setConfig(` after an unreadable file is still named."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.prop.test.ts").write_text("vi . setConfig({});\n")
    assert tp.lint_findings(["a.ts", "b.prop.test.ts"]) == [
        "a.ts: [Errno 2] No such file or directory: 'a.ts'",
        (
            "b.prop.test.ts:1: restates vi.setConfig(); the belt's seed, run count"
            " and time bound own every property"
        ),
    ]


def test_a_curried_test_with_no_second_call_is_read_as_one() -> None:
    """`test.prop(...)` with no call after it: its own arguments, no more."""
    code = tp.masked("test.prop([fc.nat()]);\n")
    assert tp.test_calls(code) == [[(10, 20)]]


def test_a_chain_is_one_test_call_with_its_last_arguments() -> None:
    """`test.prop(a)(b, c)`: the property's arguments are not the test's."""
    assert tp.test_calls("test.prop(a)(b, c);\n") == [[(13, 14), (15, 17)]]


def test_a_name_that_is_not_called_is_no_test_call() -> None:
    """`test` imported, compared or a member's name: no call to read."""
    code = 'import { test } from "vitest";\nit = test;\nvi.test(1);\nlatest(2);\n'
    assert tp.test_calls(tp.masked(code)) == []


@pytest.mark.parametrize(
    "head",
    [
        "test",
        "it.concurrent",
        "test.each(rows)",
        "test.prop([fc.nat()])",
        "test.concurrent.prop([fc.nat()])",
        "test.skipIf(ci)",
        "test.runIf(ci)",
        "test.skipIf(ci).each(rows)",
        "test.each<number>(rows)",
        "test.each<Array<() => void>>(rows)",
        "test.each`a | b\n${1} | ${`x`}\n`",
        "test.each<{ a: number }>`a\n${1}\n`",
    ],
)
def test_a_test_s_own_arguments_end_its_chain(head: str) -> None:
    """However the test is built, the last call's third argument is its timeout."""
    found = tp.time_bounds("a.prop.test.ts", f'{head}("x", f, 5000);\nf(1, 2, 3);\n')
    line = head.count("\n") + 1
    assert found == [
        (
            f"a.prop.test.ts:{line}: restates a per-test timeout (test()'s third"
            " argument); the belt's seed, run count and time bound own every"
            " property"
        )
    ]


def test_a_comment_across_lines_keeps_its_newline() -> None:
    """A block comment over two lines blanks to spaces, the newline kept."""
    assert tp.masked("a /* b\nc */ d") == "a     \n     d"


def test_a_nested_group_is_one_argument() -> None:
    """`(a(b), c)`: the inner call is inside the first argument."""
    assert tp.arguments_of("(a(b), c)", 0) == ([(1, 5), (6, 8)], 9)


def test_only_brackets_and_commas_split_a_group() -> None:
    """Letters, whatever their case, are an argument's text."""
    assert tp.arguments_of("(X, b)", 0) == ([(1, 2), (3, 5)], 6)


def test_a_timeout_on_its_own_line_is_named_there() -> None:
    """The finding's line is the timeout's, not the comma's before it."""
    found = tp.time_bounds("a.prop.test.ts", 'test("x", f,\n  5000);\n')
    assert found == [
        (
            "a.prop.test.ts:2: restates a per-test timeout (test()'s third"
            " argument); the belt's seed, run count and time bound own every"
            " property"
        )
    ]


@pytest.mark.parametrize(
    ("config", "expression"),
    [("vitest.config.mts", "repo.default"), (None, "{}")],
    ids=["a config", "no config"],
)
def test_the_stage_writes_the_wrapper_and_the_setup(
    config: str | None,
    expression: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wrapper imports the repository's config, or none, and lists the files."""
    monkeypatch.chdir(tmp_path)
    staged: list[str] = ["a.prop.test.ts", "b.prop.test.ts"]
    written = tp.stage(tmp_path, config, staged)
    assert written == tmp_path / "org-property.config.mts"
    lines = written.read_text().splitlines()
    assert lines[1] == (
        f"import * as repo from {json.dumps(str(tmp_path / config))};"
        if config
        else "// The repository has no vitest config."
    )
    assert f"  let config: any = {expression};" in lines
    assert f"const files = {json.dumps(staged)};" in lines
    setup = tmp_path / "org-property-setup.mts"
    assert f"const setup = {json.dumps(str(setup))};" in lines
    assert not [line for line in lines if line.startswith("import {")]
    assert not [line for line in lines if "plugins" in line]
    assert f"      {REPORTERS}" in lines
    assert setup.read_text() == tp.SETUP


def test_the_setup_sets_two_bounds_and_records() -> None:
    """The seed and the count alone, no option fast-check 5 dropped (#3057)."""
    assert "reporter" not in tp.SETUP
    assert "verbose" not in tp.SETUP
    assert "fc.configureGlobal({ seed, numRuns });" in tp.SETUP
    assert "fc.installGlobalPlugin(() => {" in tp.SETUP


def test_a_report_entry_with_no_name_is_no_file_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing or empty name is skipped, and the entries after it are read."""
    monkeypatch.chdir(tmp_path)
    report = {
        "testResults": [
            {"assertionResults": [{}]},
            {"name": "", "assertionResults": [{}]},
            {"name": "a.prop.test.ts", "assertionResults": [{}, {}]},
        ]
    }
    want = {"a.prop.test.ts": 2}
    assert want == tp.report_runs(report)


@pytest.mark.parametrize("report", [{}, {"testResults": []}], ids=["missing", "empty"])
def test_a_report_with_no_results_ran_no_file(report: dict[str, object]) -> None:
    """Vitest leaves the list out, or empty: no file ran."""
    assert tp.report_runs(report) == {}


@pytest.mark.parametrize(
    "tests", [{}, {"assertionResults": []}], ids=["missing", "empty"]
)
def test_a_file_reported_with_no_tests_ran_none(
    tests: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file is in the report, and its count is 0."""
    monkeypatch.chdir(tmp_path)
    report = {"testResults": [{"name": "a.prop.test.ts", **tests}]}
    assert tp.report_runs(report) == {"a.prop.test.ts": 0}


def test_a_file_outside_the_working_directory_is_named_from_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sibling directory's file: up with `..`, then down."""
    (tmp_path / "repo").mkdir()
    monkeypatch.chdir(tmp_path / "repo")
    outside = tmp_path / "other" / "a.prop.test.ts"
    assert tp.relative(str(outside)) == "../other/a.prop.test.ts"


@pytest.fixture
def dealt(tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch) -> tp.Ran:
    """Plant a tree with the stub runner and deal it a run of no file.

    Returns:
        The run, for `held`: 2 runs at seed 1.

    """
    root = tmp_path / "repo"
    plant(root, {}, runner=True, env=env)
    monkeypatch.chdir(root)
    monkeypatch.setenv("STUB_OUT", str(tmp_path))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    vitest = root / tp.RUNNER
    wrapper = tp.stage(scratch, None, [])
    return tp.Ran("x", tp.Share(2, 1), [], None, vitest, wrapper, scratch)


def test_the_header_is_flushed_before_vitest_runs(
    dealt: tp.Ran, flushed: Callable[[], support.Flushed]
) -> None:
    """The run's line reaches the log ahead of anything vitest prints."""
    out = flushed()
    assert tp.held(dealt, audit=False) == 0
    assert out.at[0] == "x: seed 1, 2 runs per property, no vitest config\n"


def test_every_record_is_flushed_before_the_refusal(
    dealt: tp.Ran,
    flushed: Callable[[], support.Flushed],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal is on stderr, and "above" is where the records must be."""
    monkeypatch.setenv("STUB_RECORDS", json.dumps(FIELDS | {"failed": True}))
    monkeypatch.setenv("STUB_EXIT", "1")
    out = flushed()
    with pytest.raises(findings.RefusedError, match="each counterexample above"):
        tp.held(dealt, audit=True)
    assert out.at[-1].endswith(
        "fast-check: x: 200 runs, seed 1336, examples 0123456789abcdef\n"
        "failed: b.prop.test.ts: x: replay with { seed: 1336 }\n"
    )


def record(
    file: str = "a.prop.test.ts",
    *,
    runs: int = 200,
    seed: int = 1336,
    interrupted: bool = False,
) -> tp.Record:
    """Give a record of a property that held, as dealt but for what is named.

    Returns:
        The record.

    """
    return tp.Record(
        file=file,
        test="x",
        runs=runs,
        seed=seed,
        interrupted=interrupted,
        examples="0123456789abcdef",
        failed=False,
        path=None,
    )


# A record as (runs, seed, interrupted), of a run dealt 200 at 1336.
AS_DEALT = (200, 1336, False)


@pytest.mark.parametrize(
    ("ran", "left", "want"),
    [
        (["a.prop.test.ts"], [AS_DEALT], []),
        (["a.prop.test.ts"], [AS_DEALT, AS_DEALT], []),
        (
            ["a.prop.test.ts"],
            [],
            ["a.prop.test.ts: ran, and fast-check recorded no property"],
        ),
        ([], [], ["a.prop.test.ts: did not run, or ran no test"]),
        (
            ["a.prop.test.ts", "sub/a.prop.test.ts", "../a.prop.test.ts"],
            [AS_DEALT],
            [
                f"{name}: ran, and is not one of the run's property files"
                for name in ("../a.prop.test.ts", "sub/a.prop.test.ts")
            ],
        ),
        (
            ["a.prop.test.ts"],
            [(200, 7, False)],
            ["a.prop.test.ts: x: ran at seed 7, not 1336"],
        ),
        (
            ["a.prop.test.ts"],
            [AS_DEALT, (9, 1336, False)],
            ["a.prop.test.ts: x: ran 9 of its 200 runs"],
        ),
        (
            ["a.prop.test.ts"],
            [(201, 1336, False)],
            ["a.prop.test.ts: x: ran 201 of its 200 runs"],
        ),
        (
            ["a.prop.test.ts"],
            [(200, 1336, True)],
            ["a.prop.test.ts: x: was interrupted"],
        ),
    ],
    ids=[
        "as dealt",
        "two properties",
        "no record",
        "did not run",
        "ran outside",
        "another seed",
        "fewer runs",
        "more runs",
        "interrupted",
    ],
)
def test_the_run_is_held_to_what_it_was_dealt(
    ran: list[str],
    left: list[tuple[int, int, bool]],
    want: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each breach is one finding, by file and test (#3057)."""
    monkeypatch.chdir(tmp_path)
    records = [
        record(runs=runs, seed=seed, interrupted=interrupted)
        for runs, seed, interrupted in left
    ]
    got = tp.unproven(
        dict.fromkeys(ran, 1), records, ["a.prop.test.ts"], tp.Share(200, 1336)
    )
    assert got == want


def test_a_file_that_ran_no_test_did_not_run() -> None:
    """In the report with no test: said once, whatever it recorded."""
    got = tp.unproven(
        {"a.prop.test.ts": 0}, [record()], ["a.prop.test.ts"], tp.Share(200, 1336)
    )
    assert got == ["a.prop.test.ts: did not run, or ran no test"]


def test_a_property_that_cut_its_run_is_red(leg: Leg) -> None:
    """Green from vitest, 9 of 200 runs, interrupted: red, both named."""
    cut = (
        '{"file": "src/a.prop.test.ts", "test": "slow", "runs": 9, "seed": 1336,'
        ' "interrupted": true, "examples": "e", "failed": false, "path": null}\n'
    )
    done = leg(GATE, GATE_FILES, env={"STUB_RECORDS": cut})
    assert done.returncode == 1
    assert done.stderr == (
        "test:typescript-properties: the run is not what it was dealt:\n"
        "  src/a.prop.test.ts: slow: ran 9 of its 200 runs\n"
        "  src/a.prop.test.ts: slow: was interrupted\n"
    )


FIELDS: dict[str, object] = {
    "file": "b.prop.test.ts",
    "test": "x",
    "runs": 200,
    "seed": 1336,
    "interrupted": False,
    "examples": "0123456789abcdef",
    "failed": False,
    "path": None,
}


def test_the_records_are_read_file_by_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whichever file ended first; a file's own properties stay in order."""
    monkeypatch.chdir(tmp_path)
    written = [
        FIELDS,
        FIELDS | {"file": str(tmp_path / "a.prop.test.ts"), "test": "z"},
        FIELDS | {"file": "a.prop.test.ts", "test": "y", "failed": True, "path": "1:0"},
    ]
    source = "".join(f"{json.dumps(fields)}\n" for fields in written).encode()
    assert tp.recorded(source) == [
        replace(record(), test="z"),
        replace(record(), test="y", failed=True, path="1:0"),
        record("b.prop.test.ts"),
    ]


@pytest.mark.parametrize(
    ("field", "kind"),
    [
        ("file", "a string"),
        ("test", "a string"),
        ("runs", "an integer"),
        ("seed", "an integer"),
        ("interrupted", "a boolean"),
        ("examples", "a string"),
        ("failed", "a boolean"),
        ("path", "a string"),
    ],
)
def test_a_misshapen_record_is_refused_by_name(field: str, kind: str) -> None:
    """The record by its number, and the field."""
    source = "".join(
        f"{json.dumps(fields)}\n" for fields in (FIELDS, FIELDS | {field: [1]})
    )
    with pytest.raises(decoded.UndecodableError) as refused:
        tp.recorded(source.encode())
    assert str(refused.value) == f"property record 2: {field} is not {kind}"


def test_a_record_that_is_no_object_is_refused_by_name() -> None:
    """A line of JSON that is not a record."""
    with pytest.raises(decoded.UndecodableError) as refused:
        tp.recorded(b"5\n")
    assert str(refused.value) == "property record 1 is not an object"


@pytest.mark.parametrize(
    ("listing", "want"),
    [
        ('[{"file": "a.prop.test.ts"}, {"file": "src/x.test.ts"}]', ["a.prop.test.ts"]),
        ('[{"file": "src/x.test.ts"}]', []),
    ],
    ids=["one collected", "none collected"],
)
def test_leaked_names_each_property_file_the_repository_runs(
    listing: str,
    want: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A property file the repository's own vitest collects is named."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "list.json").write_text(listing)
    got = tp.leaked(Path("list.json"), ["a.prop.test.ts", "b.prop.test.ts"])
    assert want == got


def test_a_vitest_killed_by_a_signal_keeps_the_shell_s_status(leg: Leg) -> None:
    """A vitest dead by SIGTERM: 143, as the shell's `exit "${status}"` gave."""
    done = leg(GATE, GATE_FILES, env={"STUB_SIGNAL": "1"})
    assert done.returncode == TERMINATED
    assert "every property file held" not in done.stdout


def test_the_task_is_named_where_mise_named_none(leg: Leg) -> None:
    """Run outside mise, a finding still carries the task's name (#1934)."""
    done = leg(AUDIT, AUDIT_FILES, env={"ORG_PROPERTY_SEED": "-1"})
    assert done.stderr == (
        "audit:typescript-properties: ORG_PROPERTY_SEED must be a"
        " non-negative integer, got '-1'\n"
    )


def test_a_given_task_name_wins(leg: Leg) -> None:
    """A MISE_TASK_NAME mise gave is the finding's, never replaced."""
    done = leg(
        AUDIT, AUDIT_FILES, env={"ORG_PROPERTY_SEED": "x", "MISE_TASK_NAME": "mine"}
    )
    assert done.stderr == (
        "mine: ORG_PROPERTY_SEED must be a non-negative integer, got 'x'\n"
    )


def test_an_unknown_profile_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Anything but gate, audit or lint: argparse's 2, the choices named."""
    with pytest.raises(SystemExit) as exited:
        tp.main(["deep"])
    assert exited.value.code == support.USAGE
    assert "argument profile: invalid choice: 'deep'" in capfd.readouterr().err
