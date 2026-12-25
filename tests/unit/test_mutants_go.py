"""Table tests for audit:mutants' Go leg, belt/mutants_go.py (#1356, #2191).

The leg runs in process, in a planted git tree — a module with two
packages, `a` and `b`, whose files and the comments that record a mutant
are real tracked files, because the leg reads them with `git grep` —
with `go` and `gomu` as stubs. No row runs gomu: the Mac it was chosen
on ran out of memory under a real run, and the first real run is the
audit job's.

`go` answers `env GOROOT` with the planted GOROOT, `list` with the
planted package table, and `test` (the baseline coverage run) by
writing the planted profile and printing the planted log; for `list`
and `test` it logs the `go` its PATH finds and the directory it runs
from. The planted GOROOT holds the real `go`; a second `go`, standing
in for mise's shim, is first on PATH, so the row that asserts which
`go` gomu saw is red if the leg stops putting the real toolchain first.

`gomu` logs its arguments, its working directory and the `go` it
resolves, copies the planted JSON report for the file it is given into
its working directory as `mutation-report.json` — the shape gomu v0.3.0
writes, read from its source — and writes `.gomu_history.json` there,
as the real one does whatever `--incremental` says. Every row asserts
the exact output, so a row cannot pass by stopping somewhere else.

A tool is started through systemd-run and `belt limited --scope` (#3211), as
a child: the rows stand in a systemd-run that becomes its command, and a tree
for the belt's whose `__main__.py` notes its arguments and becomes the
program, with no limit. The real ones are tests/repo/test_limited.py's.

The lines that say where the shard is (#3165) hold times, so a run keeps
them apart: `stdout` is the rest, byte for byte, and `progress` is them.
The rows about them stand in a clock and read the whole output in order.

The rows on how a tool is started and ended (#3143) plant a shell in the
tool's place that leaves real processes behind (tests/support/sessions.py).
They hold that the baseline and gomu start in a session; what a session
does is tests/unit/test_session.py's.

GIT ENVIRONMENT IS SCRUBBED (#857): git exports GIT_DIR to hooks run in
a linked worktree, and a fixture that inherited it would write into the
caller's index when this suite runs from the pre-push hook.
"""

import itertools
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from functools import partial
from itertools import starmap
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, go_toolchain, launcher, limited, mutants_go
from belt.mutation_tools import GOMU
from belt.skipped import Skip
from tests.support import sessions
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:mutants"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


LABEL = "audit:mutants: go"
MODULE = "example.com/p"
# The CPUs the planted machine has, so the suites running at once.
CPUS = 4
RED_TAIL = (
    f"{LABEL}: red — delete code a survivor proves redundant, kill each"
    " survivor with an assertion, add a test for each line no test"
    " runs, or record at its site a mutant no input can tell (equivalent)"
    " or no test can reach (unreachable):"
    " //mutants:<equivalent|unreachable>"
    " <type> <column> <original> <written> <reason>\n"
)

# A line that says where the shard is, whatever its task and its times.
PROGRESS = re.compile(r".+: go: (?:measured |\S+ \(\d+ of \d+\): ).*\n")

# What starts a test binary: the belt's tree, and the directory its CPU
# times are kept in, one per run.
STARTS = re.compile(
    r"-I \S+ (limited --data \d+)"
    r" --capped (\S+/limits)/capped --limits \2(?=\s)"
)

REAL_GO_STUB = """#!/usr/bin/env bash
printf 'go %s\\n' "$*" >> "${PLANT_LOG}"
case "$*" in
  "env GOROOT") printf '%s\\n' "${PLANT_GOROOT}" ;;
  "env GOVERSION") printf '%s\\n' "${PLANT_GO:-go1.27.4}" ;;
  "version -m -json "*)
    printf '{"GoVersion": "%s"}\\n' "${PLANT_GOMU_GO:-go1.27.4}"
    [[ -z ${PLANT_GOMU_TAIL:-} ]] \\
      || head -c "${PLANT_GOMU_TAIL}" /dev/zero | tr '\\0' '\\n'
    ;;
  list*)
    printf 'list sees %s from %s\n' "$(command -v go)" "$(pwd -P)" >> "${PLANT_LOG}"
    cat "${PLANT_LIST}"
    exit "${PLANT_LIST_STATUS:-0}"
    ;;
  test*)
    printf 'test sees %s from %s\n' "$(command -v go)" "$(pwd -P)" >> "${PLANT_LOG}"
    [[ -z ${PLANT_TEST_NOISE:-} ]] || printf '%s\n' "${PLANT_TEST_NOISE}" >&2
    for a in "$@"; do
      [[ ${a} != -coverprofile=* || ! -f ${PLANT_COVER} ]] \\
        || cp "${PLANT_COVER}" "${a#-coverprofile=}"
      [[ -z ${PLANT_BASELINE_CAPPED:-} || ${a} != *" --limits "* ]] \\
        || printf "${PLANT_BASELINE_CAPPED}" >> "${a##* }/capped"
    done
    cat "${PLANT_BASELINE}"
    exit "${PLANT_TEST_STATUS:-0}"
    ;;
  *) exit 99 ;;
esac
"""
SHIM_GO_STUB = """#!/usr/bin/env bash
case "$1" in
  env) printf '%s\\n' "${PLANT_GOROOT}" ;;
  *) echo "shim go called: $*" >&2; exit 1 ;;
esac
"""
GOMU_STUB = """#!/usr/bin/env bash
printf 'gomu %s\\n' "$*" >> "${PLANT_LOG}"
printf 'cwd %s\\n' "$(pwd -P)" >> "${PLANT_LOG}"
printf 'sees %s\\n' "$(command -v go)" >> "${PLANT_LOG}"
# gomu v0.3.0's FindIgnoreFile (internal/ignore/parser.go): from the
# target, or its directory when the target is a file, walk up to the
# first directory holding a .gomuignore; a relative target resolves
# against the CWD first (filepath.Abs).
dir=$2
[[ -d ${dir} ]] || dir=$(dirname "${dir}")
[[ ${dir} == /* ]] || dir="${PWD}/${dir}"
while [[ ! -f ${dir}/.gomuignore && ${dir} != / ]]; do dir=$(dirname "${dir}"); done
found="${dir}/.gomuignore"
[[ ! -f ${found} ]] || printf 'ignore %s\\n' "${found}" >> "${PLANT_LOG}"
base=$(basename "$2" .go)
if [[ " $* " == *" --dry-run "* ]]; then
  if [[ -f ${PLANT_REPORTS}/${base}.dry ]]; then
    cat "${PLANT_REPORTS}/${base}.dry"
  else
    printf '\\nTotal: 0 mutant(s) across 0 file(s)\\n'
  fi
  exit "${PLANT_DRY_STATUS:-0}"
fi
[[ ! -f ${PLANT_REPORTS}/${base}.log ]] || cat "${PLANT_REPORTS}/${base}.log"
[[ ! -f ${PLANT_REPORTS}/${base}.err ]] || cat "${PLANT_REPORTS}/${base}.err" >&2
json="${PLANT_REPORTS}/${base}.json"
[[ ! -f ${json} ]] || cp "${json}" mutation-report.json
[[ -z ${PLANT_CPU_ENDED:-} ]] || {
  exec_flag="${!#}"
  printf "${PLANT_CPU_ENDED}" >> "${exec_flag##* }/ended"
}
[[ -z ${PLANT_CAPPED:-} ]] || {
  exec_flag="${!#}"
  printf "${PLANT_CAPPED}" >> "${exec_flag##* }/capped"
}
[[ -z ${PLANT_GOMU_STOPS:-} ]] || { kill -TERM "${PPID}"; exec sleep 600; }
echo '{}' > .gomu_history.json
exit "${PLANT_GOMU_STATUS:-0}"
"""

COMPILE_ERROR = (
    "Compilation failed: compilation error: # example.com/p/a\n"
    "./a.go:9:9: missing return\n"
)
SHIM_ERROR = (
    "Compilation failed: compilation error: mise ERROR No version is set for shim: go\n"
)
# What gomu v0.3.0 says where it does not find what to change, and where
# Go's formatter refuses the mutant (RECORDED holds two of the second).
TARGET_ERROR = (
    "Failed to prepare mutation: failed to create mutated file: failed to"
    " apply mutant: failed to find mutation target at f.go:3:4"
)
FORMAT_ERROR = (
    "Failed to prepare mutation: failed to create mutated file: failed to"
    " apply mutant: failed to write mutated file: format.Node internal error"
    " (9:7: expected operand, found ':' (and 1 more errors))"
)
# The `output` gomu v0.3.0 gives a mutant whose test package go1.27.5 does
# not build, around the compiler's lines (recorded, #3209: a constant the
# test uses as an array's size); its `error` is `exit status 1`.
UNBUILT = (
    "# example.com/p/a [example.com/p/a.test]\n{}"
    "FAIL\texample.com/p/a [build failed]\nFAIL\n"
)
# The compiler's, of two of its mutants: `+` to `*`, and `+` to `-`.
ONE_OUT = "./a_test.go:5:24: index 1 is out of bounds (>= 1)"
BOTH_OUT = (
    "./a_test.go:5:21: index 0 is out of bounds (>= 0)\n"
    "./a_test.go:5:24: index 1 is out of bounds (>= 0)"
)
# gomu v0.3.0's own report of one `select` in a file that groups its
# imports (tests/testdata/SOURCE.md): 4 mutants, two of them ERROR.
RECORDED = Path(__file__).parents[1] / "testdata" / "gomu-0.3.0-report.json"
MISE_STUB = """#!/usr/bin/env bash
case "$*" in
  "which gomu") printf '%s\\n' "${PLANT_REAL_GOMU}" ;;
  *) echo "mise ERROR shim refused: $*" >&2; exit 2 ;;
esac
"""

A_GO = """package a

func Add(x, y int) int {
\treturn x + y
}

func Sign(x int) int {
\tif x < 0 {
\t\treturn -1
\t}
\treturn 1
}
"""
ABOVE = (
    "\t//mutants:equivalent conditional 9 < <= zero takes either branch\n\tif x < 0 {"
)
IF_LINE = "\tif x < 0 {"
B_GO = """package b

func Twice(x int) int {
\treturn x * 2
}
"""


def clean_env(*, env: support.Env) -> dict[str, str]:
    """Copy the environment without git's own variables.

    Returns:
        os.environ minus every GIT_* key.

    """
    return env(MISE_TASK_NAME=TASK)


def limits_line(
    cpu: int = 0, capped: int = 0, timed_out: int = 0, *, label: str = LABEL
) -> str:
    """Spell the line that says what ended at a limit (#3176).

    Returns:
        The line, newline included.

    """
    return (
        f"{label}: ended at a limit: {cpu} test runs by the CPU limit,"
        f" {capped} by the memory cap,"
        f" {timed_out} mutants by the tool's own timeout\n"
    )


def summary_line(
    counts: tuple[int, int, int, int, int, int],
    *,
    cpu: int = 0,
    capped: int = 0,
    timed_out: Sequence[str] = (),
) -> str:
    """Spell the leg's last lines for a whole (unsharded) run.

    They are its summary, and what ended at a limit.

    `counts` is mutants, killed, survived, not covered, not viable,
    excluded.

    Returns:
        The lines, newlines included.

    """
    total, killed, survived, uncovered, viable, excluded = counts
    return (
        f"{LABEL}: {total} mutants, {killed} killed, {survived} survived,"
        f" {uncovered} not covered, {viable} not viable, {excluded} excluded\n"
        f"{''.join(f'{LABEL}: timed out: {site}\n' for site in timed_out)}"
        f"{limits_line(cpu, capped, len(timed_out))}"
    )


def measuring(count: int = 2) -> str:
    """Spell the coverage line for a whole run.

    Returns:
        The line, newline included.

    """
    return f"{LABEL}: measuring coverage of {count} package(s)\n"


def each_test() -> str:
    """Spell what starts each test binary, in `Planted.calls`' words.

    Returns:
        go's `-exec` and the belt's `limited`, as the stub log joins them.

    """
    held = "--data 2147483648 --capped LIMITS/capped --limits LIMITS"
    return f"-exec {sys.executable} -I BELT limited {held}"


def called(file: Path, seconds: int, at_once: int = CPUS) -> str:
    """Spell the stub log's line for one file's `gomu run`.

    A mutant's `go test` stops at its first failing test (#3136) and ends
    itself at the limit; gomu's own timeout is twice that (#3164).

    Returns:
        The line, for mutants limited to `seconds`.

    """
    return (
        f"gomu run {file} --workers {at_once} --timeout {2 * seconds}"
        " --incremental=false --output json --fail-on-gate=false"
        f" -- -failfast -timeout {seconds}s {each_test()}"
    )


# systemd-run as a child: it becomes the command after its own options.
SYSTEMD_STUB = """#!/usr/bin/env bash
while [[ $1 != -- ]]; do shift; done
shift
exec "$@"
"""
# The belt as a child: what it is asked is logged, and it becomes the
# program, whose path follows `limited --scope`.
BELT_STUB = """\
import os, sys
with open({log!r}, "a") as log:
    print(*sys.argv[1:], file=log)
os.execv(sys.argv[3], sys.argv[3:])
"""


class Row(NamedTuple):
    """One mutant of a planted report: its status, its place and its change."""

    status: str
    line: int
    kind: str
    column: int = 9
    original: str = "<"
    mutated: str = "<="


@dataclass(frozen=True)
class Ran:
    """One run of the leg: its status and what it printed.

    `stdout` is without the lines that say where the shard is, which are
    `progress`.
    """

    returncode: int
    stdout: str
    stderr: str
    progress: str


def parted(out: str) -> tuple[str, str]:
    """Part the lines that say where the shard is from the rest.

    Returns:
        The rest, and those lines, each in the order printed.

    """
    lines = out.splitlines(keepends=True)
    said = [line for line in lines if PROGRESS.fullmatch(line)]
    rest = [line for line in lines if not PROGRESS.fullmatch(line)]
    return "".join(rest), "".join(said)


class Planted:
    """A planted module, a real GOROOT, a shim first on PATH, stub gomu."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant the module, the stubs and the default answers."""
        self.make_env = env
        self.monkeypatch = monkeypatch
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(os, "process_cpu_count", lambda: CPUS)
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        (self.tree / "a").mkdir(parents=True)
        (self.tree / "b").mkdir()
        self.goroot = self.tmp / "goroot"
        (self.goroot / "bin").mkdir(parents=True)
        shims = self.tmp / "shims"
        shims.mkdir()
        self.shims = shims
        for path, body in {
            self.goroot / "bin" / "go": REAL_GO_STUB,
            shims / "go": SHIM_GO_STUB,
            shims / "gomu": GOMU_STUB,
            shims / "systemd-run": SYSTEMD_STUB,
        }.items():
            path.write_text(body)
            path.chmod(0o755)
        self.reports = self.tmp / "reports"
        self.reports.mkdir()
        # (package, line) to the `error` gomu writes for that mutant.
        self.errors: dict[tuple[str, int], str] = {}
        # The same, for its `output`.
        self.outputs: dict[tuple[str, int], str] = {}
        self.summary = self.tmp / "summary"
        self.summary.mkdir()
        self.log = self.tmp / "log"
        self.log.touch()
        belt = self.tmp / "belt"
        belt.mkdir()
        (belt / "__main__.py").write_text(BELT_STUB.format(log=str(self.log)))
        monkeypatch.setattr(limited, "ROOT", belt)
        self.listing = self.tmp / "list"
        self.cover = self.tmp / "cover.out"
        self.baseline = self.tmp / "baseline"
        # What the row's environment adds to the suite's.
        self.env = {
            "PATH": f"{shims}{os.pathsep}{os.environ['PATH']}",
            "PLANT_GOROOT": str(self.goroot),
            "PLANT_LOG": str(self.log),
            "PLANT_LIST": str(self.listing),
            "PLANT_COVER": str(self.cover),
            "PLANT_BASELINE": str(self.baseline),
            "PLANT_REPORTS": str(self.reports),
        }
        self.git("init", "-q")
        root = self.tree.resolve()
        self.root = root
        self.listing.write_text(
            f"{MODULE}/a\t{root}/a\ta.go\n{MODULE}/b\t{root}/b\tb.go\n"
        )
        self.cover_lines(a=[(3, 5, 1), (7, 12, 1)], b=[(3, 5, 1)])
        self.baseline.write_text(
            f"ok  \t{MODULE}/a\t0.5s\tcoverage: 100.0% of statements\n"
            f"ok  \t{MODULE}/b\t12.3s\tcoverage: 100.0% of statements\n"
        )
        self.write("go.mod", f"module {MODULE}\n")
        self.write("a/a.go", A_GO)
        self.write("b/b.go", B_GO)

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=clean_env(env=self.make_env), check=True
        )

    def write(self, name: str, text: str) -> None:
        """Write and track one file in the planted tree."""
        (self.tree / name).write_text(text)
        self.git("add", name)

    def adopt(
        self, ignore: str = "# no patterns: records live at their sites\n"
    ) -> None:
        """Track the adoption file at the root."""
        self.write(".gomuignore", ignore)

    def cover_lines(self, **files: list[tuple[int, int, int]]) -> None:
        """Plant the profile: per package, (first line, last line, count)."""
        lines = ["mode: set"]
        for pkg, blocks in files.items():
            lines.extend(
                f"{MODULE}/{pkg}/{pkg}.go:{first}.1,{last}.2 1 {count}"
                for first, last, count in blocks
            )
        self.cover.write_text("\n".join(lines) + "\n")

    def report(
        self,
        pkg: str,
        *results: tuple[str, int, str] | Row,
        total: int | None = None,
    ) -> None:
        """Plant gomu's report for one file: a `Row`'s fields per mutant."""
        body = {
            "totalFiles": 1,
            "processedFiles": 1,
            "totalMutants": len(results) if total is None else total,
            "results": [
                {
                    "mutant": {
                        "id": f"{pkg}-{i}",
                        "filePath": f"{self.root}/{pkg}/{pkg}.go",
                        "line": row.line,
                        "column": row.column,
                        "type": row.kind,
                        "original": row.original,
                        "mutated": row.mutated,
                    },
                    "status": row.status,
                    # gomu leaves out each of the two that is empty.
                    **{
                        name: text
                        for name, said in (
                            ("error", self.errors),
                            ("output", self.outputs),
                        )
                        if (text := said.get((pkg, row.line)))
                    },
                }
                for i, row in enumerate(starmap(Row, results))
            ],
        }
        (self.reports / f"{pkg}.json").write_text(json.dumps(body))

    def clean_reports(self) -> None:
        """Plant an all-killed report for both packages."""
        self.report("a", ("KILLED", 4, "arithmetic"), ("KILLED", 8, "conditional"))
        self.report("b", ("KILLED", 4, "arithmetic"))

    def run_leg(self, *argv: str) -> Ran:
        """Run the leg in the planted tree, in this process.

        Returns:
            Its status and what it printed.

        """
        for name, value in self.env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.chdir(self.tree)
        self.capfd.readouterr()
        status = launcher.ended(lambda: mutants_go.main([*argv]))
        out, err = self.capfd.readouterr()
        rest, progress = parted(out)
        return Ran(status, rest, err, progress)

    def calls(self, prefix: str) -> list[str]:
        """Read the stub log's lines that start with `prefix`.

        The belt's tree and the run's directory of CPU times are the row's
        own, so each is one word.

        Returns:
            The matching lines.

        """
        lines = STARTS.sub(
            r"-I BELT \1 --capped LIMITS/capped --limits LIMITS",
            self.log.read_text(),
        ).splitlines()
        return [line for line in lines if line.startswith(prefix)]


def weekly(root: Path) -> int:
    """Run the whole leg on a root that need not be the working directory.

    Returns:
        Its status.

    """
    whole = (1, 1)
    work = partial(mutants_go.mutated, root, whole, gating=False)
    return mutants_go.run(root, whole, work)


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd)


def test_no_gomuignore_skips_clean_by_name(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """Without the adoption file nothing runs, and the totals hear so.

    The summary directory is made with every parent it lacks.
    """
    folder = planted.summary / "deep" / "er"
    planted.env["MUTANTS_SUMMARY_DIR"] = str(folder)
    out = flushed()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    line = f"{LABEL}: no .gomuignore tracked, skipped\n"
    assert (out.at, out.getvalue()) == ([line], line)
    assert not got.stderr
    assert not planted.log.read_text()
    assert (folder / "go.tsv").read_text() == "1/1\tskipped\n"


def test_the_adopting_file_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2895): the tracked file, or its skip, here and at a root."""
    bare, adopting = tmp_path / "bare", tmp_path / "adopting"
    for tree in (bare, adopting):
        tree.mkdir()
    (adopting / ".gomuignore").touch()
    track(bare)
    track(adopting)
    monkeypatch.chdir(bare)
    assert GOMU.adoption() == Skip("no .gomuignore tracked")
    assert GOMU.adoption(adopting) == ".gomuignore"
    monkeypatch.chdir(adopting)
    assert GOMU.adoption() == ".gomuignore"
    assert GOMU.adoption(bare) == Skip("no .gomuignore tracked")


def test_a_pattern_in_the_root_gomuignore_is_red_by_name(planted: Planted) -> None:
    """A pattern drops whole files from the run and the count."""
    planted.adopt("# reason\nb/\n")
    got = planted.run_leg()
    assert got.returncode == 1
    assert not got.stdout
    assert got.stderr == (
        f"{LABEL}: pattern in .gomuignore:2: b/\n"
        "  a .gomuignore pattern drops whole files from the run and the count;\n"
        "  record the mutant at its site instead:"
        " //mutants:<equivalent|unreachable>"
        " <type> <column> <original> <written> <reason>\n"
    )
    assert planted.calls("gomu") == []


def test_a_pattern_in_a_nested_gomuignore_is_red_by_name(planted: Planted) -> None:
    """Gomu walks up from each file, so a nested file applies too."""
    planted.adopt()
    planted.write("a/.gomuignore", "a.go\n")
    got = planted.run_leg()
    assert got.returncode == 1
    assert f"{LABEL}: pattern in a/.gomuignore:1: a.go\n" in got.stderr
    assert planted.calls("gomu") == []


def test_clean_run_is_green_with_the_summary(planted: Planted) -> None:
    """Killed and timed out are killed; not viable is its own count."""
    planted.adopt()
    planted.errors["a", 9] = COMPILE_ERROR
    planted.errors["a", 10] = COMPILE_ERROR
    planted.report(
        "a",
        ("KILLED", 4, "arithmetic"),
        ("TIMED_OUT", 8, "conditional"),
        ("NOT_VIABLE", 9, "return"),
        ("NOT_VIABLE", 10, "return"),
    )
    planted.report("b", ("KILLED", 4, "arithmetic"))
    planted.env["MUTANTS_SUMMARY_DIR"] = str(planted.summary)
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert got.stdout == (
        measuring()
        + summary_line((5, 3, 0, 0, 2, 0), timed_out=["a/a.go:8:9 conditional < -> <="])
    )
    assert not got.stderr
    assert (planted.summary / "go.tsv").read_text() == "1/1\t5\t3\t0\t0\twhole\n"


def test_one_survivor_is_red_with_file_and_line(planted: Planted) -> None:
    """A covered survivor is named with its site and mutator."""
    planted.adopt()
    planted.report("a", ("KILLED", 4, "arithmetic"), ("SURVIVED", 8, "boundary_value"))
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:8:9 boundary_value < -> <=\n"
        + summary_line((3, 2, 1, 0, 0, 0))
    )
    assert got.stderr == RED_TAIL
    # The leg's own status: `belt mutants` reads it in process.
    assert mutants_go.main([]) == 1


def test_a_survivor_no_test_runs_is_not_covered(planted: Planted) -> None:
    """Gomu says SURVIVED; the profile says no test executed the line."""
    planted.adopt()
    planted.cover_lines(a=[(3, 5, 1), (7, 12, 0)], b=[(3, 5, 1)])
    planted.report(
        "a",
        ("KILLED", 4, "arithmetic"),
        ("SURVIVED", 9, "return"),
        ("SURVIVED", 10, "return"),
    )
    planted.report("b", ("SURVIVED", 4, "arithmetic"))
    planted.env["MUTANTS_SUMMARY_DIR"] = str(planted.summary)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: b/b.go:4:9 arithmetic < -> <=\n"
        + f"{LABEL}: not covered: a/a.go:9:9 return < -> <=\n"
        + f"{LABEL}: not covered: a/a.go:10:9 return < -> <=\n"
        + summary_line((4, 1, 1, 2, 0, 0))
    )
    assert got.stderr == RED_TAIL
    # Red is survived and not covered together: 1 + 2.
    assert (planted.summary / "go.tsv").read_text() == "1/1\t4\t1\t3\t0\twhole\n"


def test_a_survivor_the_profile_is_silent_about_is_a_survivor(
    planted: Planted,
) -> None:
    """A line in no block, run or not: no word that a test misses it."""
    planted.adopt()
    planted.cover_lines(a=[(3, 5, 1), (7, 7, 1), (9, 12, 0)], b=[(3, 5, 1)])
    planted.report(
        "a",
        ("SURVIVED", 8, "conditional_binary"),
        ("SURVIVED", 9, "return"),
    )
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:8:9 conditional_binary < -> <=\n"
        + f"{LABEL}: not covered: a/a.go:9:9 return < -> <=\n"
        + summary_line((3, 1, 1, 1, 0, 0))
    )
    assert got.stderr == RED_TAIL


@pytest.mark.parametrize(
    "blocks",
    [[(3, 9, 1), (9, 12, 0)], [(3, 9, 0), (9, 12, 1)]],
    ids=["ran-first", "ran-last"],
)
def test_a_survivor_in_a_run_and_an_unrun_block_is_covered(
    planted: Planted, blocks: list[tuple[int, int, int]]
) -> None:
    """Two blocks share a line: a test ran one, so a test ran the line."""
    planted.adopt()
    planted.cover_lines(a=blocks, b=[(3, 5, 1)])
    planted.report("a", ("SURVIVED", 9, "return"))
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:9:9 return < -> <=\n"
        + summary_line((2, 1, 1, 0, 0, 0))
    )


@pytest.mark.parametrize(
    ("status", "error", "output", "why"),
    [
        ("ERROR", TARGET_ERROR, "", f"gomu did not judge it: {TARGET_ERROR}"),
        (
            "ERROR",
            COMPILE_ERROR,
            "",
            f"gomu did not judge it: {COMPILE_ERROR.splitlines()[0]}",
        ),
        ("ERROR", "", "", "gomu did not judge it: no error given"),
        (
            "ERROR",
            "exit status 1",
            UNBUILT.format(f"{ONE_OUT}\n"),
            f"gomu did not judge it: exit status 1: {ONE_OUT}",
        ),
        (
            "ERROR",
            "exit status 1",
            UNBUILT.format(f"{BOTH_OUT}\n"),
            f"gomu did not judge it: exit status 1: {BOTH_OUT.splitlines()[0]}",
        ),
        (
            "ERROR",
            "exit status 1",
            UNBUILT.format(""),
            "gomu did not judge it: exit status 1",
        ),
        ("NOT_VIABLE", SHIM_ERROR, "", f"not the compiler: {SHIM_ERROR.rstrip()}"),
        ("NOT_VIABLE", FORMAT_ERROR, "", f"not the compiler: {FORMAT_ERROR}"),
        ("NOT_VIABLE", "", "", "not the compiler: no error given"),
        ("SKIPPED", "no tests\nin a", "", "gomu did not judge it: no tests"),
    ],
    ids=[
        "error-no-target",
        "error-with-the-compilers-words",
        "error-with-none",
        "error-in-the-output",
        "error-in-the-output-twice",
        "error-whose-output-names-no-place",
        "not-viable-by-a-shim",
        "not-viable-with-the-formatters-words",
        "not-viable-with-none",
        "a-status-the-leg-does-not-name",
    ],
)
def test_a_result_that_judged_nothing_is_red_and_says_why(
    planted: Planted, status: str, error: str, output: str, why: str
) -> None:
    """Not viable is the status and Go's own words for it together (#3209)."""
    planted.adopt()
    planted.errors["a", 9] = error
    planted.outputs["a", 9] = output
    planted.report("a", ("KILLED", 4, "arithmetic"), (status, 9, "return"))
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + summary_line((3, 2, 0, 0, 0, 0))
    assert got.stderr == (
        f"{LABEL}: not judged: {status}: a/a.go:9:9 return < -> <= — {why}\n" + RED_TAIL
    )


def test_a_mutant_gos_formatter_refused_is_not_viable(planted: Planted) -> None:
    """Both cases of the recorded `select`, which gomu gives ERROR (#3209)."""
    planted.adopt()
    recorded_report = RECORDED.read_text().replace("/probe", str(planted.root))
    (planted.reports / "a.json").write_text(recorded_report)
    planted.report("b", ("KILLED", 4, "arithmetic"))
    planted.env["MUTANTS_SUMMARY_DIR"] = str(planted.summary)
    got = planted.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((5, 3, 0, 0, 2, 0))
    assert (planted.summary / "go.tsv").read_text() == "1/1\t5\t3\t0\t0\twhole\n"


def test_a_count_gomu_did_not_report_is_not_judged(planted: Planted) -> None:
    """Mutants counted but missing from results were never run."""
    planted.adopt()
    planted.report("a", ("KILLED", 4, "arithmetic"), total=5)
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: not judged: 1.json: gomu counted 5 mutants and reported 1\n"
        + RED_TAIL
    )


def test_a_file_gomu_skipped_with_an_error_is_red(planted: Planted) -> None:
    """Gomu prints "(error: ...)" for a file it skipped, and exits 0."""
    planted.adopt()
    planted.clean_reports()
    (planted.reports / "b.log").write_text("[1/1] b.go (error: parse failed)\n")
    (planted.reports / "b.json").unlink()
    planted.env["MUTANTS_SUMMARY_DIR"] = str(planted.summary)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: not judged: [1/1] b.go (error: parse failed)\n"
        f"{LABEL}: not judged: b/b.go: gomu wrote no report\n" + RED_TAIL
    )
    assert not (planted.summary / "go.tsv").exists()


def test_a_failing_gomu_shows_its_own_output_once(planted: Planted) -> None:
    """Exit 2 on every file, as on stele's first run: the cause is shown.

    A panic is written to stderr, which is read with the rest.
    """
    planted.adopt()
    planted.env["PLANT_GOMU_STATUS"] = "2"
    (planted.reports / "a.log").write_text("panic: boom\n")
    (planted.reports / "a.err").write_text("goroutine 1 [running]:\n")
    (planted.reports / "b.err").write_text("panic: boom\n")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: gomu ({planted.shims}/gomu) exited 2 on a/a.go; its output:\n"
        "    panic: boom\n"
        "    goroutine 1 [running]:\n"
        f"{LABEL}: not judged: a/a.go: gomu exited 2\n"
        f"{LABEL}: not judged: b/b.go: gomu exited 2\n" + RED_TAIL
    )


def test_the_verdict_counts_results_never_the_reports_totals(planted: Planted) -> None:
    """The report said killedMutants 0 beside nine KILLED results (0.3.0)."""
    planted.adopt()
    planted.clean_reports()
    text = (planted.reports / "a.json").read_bytes()
    body = decoded.as_object(decoded.load_json(text), "a.json")
    body |= {"killedMutants": 0, "statistics": {"killed": 0, "survived": 9}}
    (planted.reports / "a.json").write_text(json.dumps(body))
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert got.stdout == measuring() + summary_line((3, 3, 0, 0, 0, 0))


def test_a_report_of_the_wrong_shape_is_not_judged(planted: Planted) -> None:
    """Each field the verdict reads is refused by name, never a crash."""
    typed = '"filePath": "/x", "line": 4, "column": 9, "type": "t"'
    mutant = f'{typed}, "original": "<", "mutated": "<="'
    rows = (
        ("[]", "the report is not an object"),
        ('{"results": "x"}', "results is not a list"),
        ('{"totalMutants": "1"}', "totalMutants is not an integer"),
        ('{"results": [5]}', "results[0] is not an object"),
        ('{"results": [{"mutant": 3}]}', "results[0].mutant is not an object"),
        (
            '{"results": [{"mutant": {"line": 4}}]}',
            "results[0].mutant.filePath is not a string",
        ),
        (
            '{"results": [{"mutant": {"filePath": "/x", "line": true}}]}',
            "results[0].mutant.line is not an integer",
        ),
        (
            '{"results": [{"mutant": {"filePath": "/x", "line": 4}}]}',
            "results[0].mutant.column is not an integer",
        ),
        (
            '{"results": [{"mutant": {"filePath": "/x", "line": 4, "column": 9}}]}',
            "results[0].mutant.type is not a string",
        ),
        (
            f'{{"results": [{{"mutant": {{{typed}}}}}]}}',
            "results[0].mutant.original is not a string",
        ),
        (
            f'{{"results": [{{"mutant": {{{typed}, "original": "<"}}}}]}}',
            "results[0].mutant.mutated is not a string",
        ),
        (
            f'{{"results": [{{"mutant": {{{mutant}}}}}]}}',
            "results[0].status is not a string",
        ),
        (
            f'{{"results": [{{"mutant": {{{mutant}}},"status": "","error": 1}}]}}',
            "results[0].error is not a string",
        ),
        (
            f'{{"results": [{{"mutant": {{{mutant}}},"status": "","output": 1}}]}}',
            "results[0].output is not a string",
        ),
        ('{"results": [], "results": []}', 'duplicate key "results"'),
    )
    planted.adopt()
    planted.report("b", ("KILLED", 4, "arithmetic"))
    for text, why in rows:
        (planted.reports / "a.json").write_text(text)
        got = planted.run_leg()
        assert got.returncode == 1
        assert got.stderr == f"{LABEL}: not judged: 1.json: {why}\n" + RED_TAIL


@pytest.mark.parametrize(
    "said",
    [
        pytest.param("FAIL\texample.com/p/a\n", id="a failing test"),
        pytest.param("signal: killed\nFAIL\texample.com/p/a\n", id="at the memory cap"),
    ],
)
@pytest.mark.parametrize(
    ("capped", "count"), [("", 0), ("a.test\\nb.test\\n", 2)], ids=["none", "two"]
)
def test_a_red_baseline_is_red_before_any_mutant(
    planted: Planted, said: str, capped: str, count: int
) -> None:
    """A suite that already fails cannot judge a mutant; the cap's part is said."""
    planted.env["PLANT_BASELINE_CAPPED"] = capped
    planted.adopt()
    planted.clean_reports()
    planted.env["PLANT_TEST_STATUS"] = "1"
    planted.baseline.write_text(said)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{said}{LABEL}: the suite fails before any mutant (go test exited 1;"
        f" the memory cap ended {count} test runs)\n"
    )
    assert planted.calls("gomu") == []


def test_a_baseline_with_no_profile_is_red_before_any_mutant(
    planted: Planted,
) -> None:
    """No profile is not a silent one: nothing is judged without it."""
    planted.adopt()
    planted.cover.unlink()
    planted.report("a", ("SURVIVED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring()
    assert got.stderr == (f"{LABEL}: go test passed and wrote no coverage profile\n")
    assert planted.calls("gomu") == []


class Records(Planted):
    """A record at its mutant's site, and only there."""

    def survive_at_sign(self, line: int, kind: str = "conditional") -> None:
        """Plant one covered survivor in a/a.go."""
        self.report("a", ("KILLED", 4, "arithmetic"), ("SURVIVED", line, kind))
        self.report("b", ("KILLED", 4, "arithmetic"))


@pytest.fixture
def records(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Records:
    """Give each row its own Records.

    Returns:
        The row's Records.

    """
    return Records(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd)


def test_a_record_above_the_line_explains_it_and_is_counted(records: Records) -> None:
    """The comment on the line above names the mutant and says why."""
    records.adopt()
    records.write(
        "a/a.go",
        A_GO.replace(IF_LINE, ABOVE),
    )
    records.survive_at_sign(9)
    got = records.run_leg()
    assert got.returncode == 0, got.stderr
    assert got.stdout == measuring() + summary_line((3, 2, 0, 0, 0, 1))


def test_a_trailing_record_explains_its_own_line(records: Records) -> None:
    """Code before the comment: the record's site is its own line."""
    records.adopt()
    records.write(
        "a/a.go",
        A_GO.replace(
            "\tif x < 0 {",
            "\tif x < 0 { //mutants:equivalent conditional 9 < <= zero is either",
        ),
    )
    records.survive_at_sign(8)
    got = records.run_leg()
    assert got.returncode == 0, got.stderr
    assert summary_line((3, 2, 0, 0, 0, 1)) in got.stdout


def test_a_record_with_no_reason_is_red(records: Records) -> None:
    """An exclusion that does not say why explains nothing."""
    records.adopt()
    records.write(
        "a/a.go",
        A_GO.replace(
            "\tif x < 0 {", "\t//mutants:equivalent conditional 9 < <=\n\tif x < 0 {"
        ),
    )
    records.survive_at_sign(9)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:9:9 conditional < -> <=\n"
        + summary_line((3, 2, 1, 0, 0, 0))
    )
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent conditional gives no reason\n"
        + RED_TAIL
    )


def test_a_record_of_the_wrong_type_is_red(records: Records) -> None:
    """The record must name the surviving mutant's type."""
    records.adopt()
    records.write(
        "a/a.go",
        A_GO.replace(
            "\tif x < 0 {",
            "\t//mutants:equivalent return 9 < <= the sign is total\n\tif x < 0 {",
        ),
    )
    records.report(
        "a",
        ("KILLED", 4, "arithmetic"),
        ("SURVIVED", 9, "conditional"),
        ("SURVIVED", 9, "branch"),
    )
    records.report("b", ("KILLED", 4, "arithmetic"))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent return names return 9 < <=,"
        " but what survives here is branch 9 < <=, conditional 9 < <=\n" + RED_TAIL
    )


def test_a_stale_record_is_red(records: Records) -> None:
    """A record whose mutant is now killed, or gone, must be deleted."""
    records.adopt()
    records.write(
        "a/a.go",
        A_GO.replace(IF_LINE, ABOVE),
    )
    records.clean_reports()
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent conditional is stale:"
        " nothing survives at line 9 — delete it\n" + RED_TAIL
    )


def test_a_record_on_a_not_covered_mutant_is_still_red(records: Records) -> None:
    """Untested is not equivalent: a test fixes it, or the other mark."""
    records.adopt()
    records.cover_lines(a=[(3, 5, 1), (7, 13, 0)], b=[(3, 5, 1)])
    records.write(
        "a/a.go",
        A_GO.replace(IF_LINE, ABOVE),
    )
    records.survive_at_sign(9)
    got = records.run_leg()
    assert got.returncode == 1
    assert f"{LABEL}: not covered: a/a.go:9:9 conditional < -> <=\n" in got.stdout
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent conditional records a mutant"
        " no test runs — untested is not equivalent; add a test, or where none"
        " can run the line, record it //mutants:unreachable\n" + RED_TAIL
    )


def test_a_record_on_a_line_in_no_block_explains_its_survivor(
    records: Records,
) -> None:
    """The profile's silence is no word that the mutant is untested."""
    records.adopt()
    records.cover_lines(a=[(3, 5, 1), (7, 7, 1), (10, 13, 0)], b=[(3, 5, 1)])
    records.write("a/a.go", A_GO.replace(IF_LINE, ABOVE))
    records.survive_at_sign(9)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((3, 2, 0, 0, 0, 1))


# Survivors of one comparison, as gomu v0.3.0 reports `len(a) == 0`.
EQUIVALENT = Row("SURVIVED", 9, "conditional_binary", 5, "==", "<=")
GAP = Row("SURVIVED", 9, "conditional_binary", 5, "==", "!=")
SITE = f"{LABEL}: a/a.go:8: //mutants:equivalent"
AT = f"{LABEL}: survived: a/a.go:9"


def recorded(records: Records, above: list[str], trailing: str = "") -> None:
    """Write lines over a/a.go's `if`, and text after it, and adopt."""
    lines = "".join(f"\t{line}\n" for line in above)
    records.adopt()
    records.write("a/a.go", A_GO.replace(IF_LINE, f"{lines}{IF_LINE}{trailing}"))
    records.report("b", ("KILLED", 4, "arithmetic"))


@pytest.mark.parametrize(
    ("record", "survivors", "left"),
    [
        (
            "conditional_binary 5 == <= a length is never negative",
            [EQUIVALENT, GAP],
            ["5 conditional_binary == -> !="],
        ),
        (
            "conditional_binary 5 == <= a length is never negative",
            [EQUIVALENT._replace(column=20), EQUIVALENT],
            ["20 conditional_binary == -> <="],
        ),
        (
            "conditional_binary 5 == <= a length is never negative",
            [EQUIVALENT._replace(kind="other"), EQUIVALENT],
            ["5 other == -> <="],
        ),
        (
            "arithmetic_binary 9 + * the factor is one",
            [
                Row("SURVIVED", 9, "arithmetic_binary", 9, "-", "*"),
                Row("SURVIVED", 9, "arithmetic_binary", 9, "+", "*"),
            ],
            ["9 arithmetic_binary - -> *"],
        ),
        (
            r"logical_not_removal 5 ! \0 both ways end the same",
            [
                Row("SURVIVED", 9, "logical_not_removal", 5, "!", "-"),
                Row("SURVIVED", 9, "logical_not_removal", 5, "!", ""),
            ],
            ["5 logical_not_removal ! -> -"],
        ),
        (
            r"statement_removal 2 f(\s\\d) \n\t nothing reads it",
            [Row("SURVIVED", 9, "statement_removal", 2, r"f( \d)", "\n\t")],
            [],
        ),
        (
            r"""return_zero_value 2 "a\sb" "" nothing reads it""",
            [
                Row("SURVIVED", 9, "return_zero_value", 2, '"a b"', '""'),
                Row("SURVIVED", 9, "return_zero_value", 2, '"ab"', '""'),
            ],
            ['2 return_zero_value "ab" -> ""'],
        ),
    ],
    ids=[
        "another-operator",
        "another-column",
        "another-type",
        "another-original",
        "nothing-written",
        "escapes",
        "a-space-apart",
    ],
)
def test_a_record_explains_the_one_mutant_it_names(
    records: Records, record: str, survivors: list[Row], left: list[str]
) -> None:
    """Every other survivor on its line is a survivor still (#3130)."""
    recorded(records, [f"//mutants:equivalent {record}"])
    records.report("a", *survivors)
    got = records.run_leg()
    assert got.stdout == (
        measuring()
        + "".join(f"{AT}:{each}\n" for each in left)
        + summary_line((len(survivors) + 1, 1, len(left), 0, 0, 1))
    )
    assert (got.returncode, got.stderr) == ((1, RED_TAIL) if left else (0, ""))


# Two survivors of one line no test runs, and the record of the first.
UNRUN = Row("SURVIVED", 9, "error_nilify", 3, "err", "nil")
BESIDE = UNRUN._replace(column=20)
UNREACHABLE = "//mutants:unreachable error_nilify 3 err nil"
WHY = "Setenv takes this constant key"


def unrun(records: Records) -> None:
    """Plant a profile in which no test runs a/a.go past its first function."""
    records.cover_lines(a=[(3, 5, 1), (7, 14, 0)], b=[(3, 5, 1)])


def test_an_unreachable_record_explains_a_not_covered_survivor(
    records: Records,
) -> None:
    """A line no test can run: green, and counted with the excluded (#3134)."""
    recorded(records, [f"{UNREACHABLE} {WHY}"])
    unrun(records)
    records.report("a", UNRUN)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((2, 1, 0, 0, 0, 1))


def test_an_unreachable_record_leaves_another_column_not_covered(
    records: Records,
) -> None:
    """It explains the one mutant it names, as every record does."""
    recorded(records, [f"{UNREACHABLE} {WHY}"])
    unrun(records)
    records.report("a", UNRUN, BESIDE)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring()
        + f"{LABEL}: not covered: a/a.go:9:20 error_nilify err -> nil\n"
        + summary_line((3, 1, 0, 1, 0, 1))
    )


@pytest.mark.parametrize(
    "blocks",
    [[(3, 5, 1), (7, 13, 1)], [(3, 5, 1), (7, 7, 1), (10, 13, 0)]],
    ids=["ran", "silent"],
)
def test_an_unreachable_record_on_a_survivor_is_red(
    records: Records, blocks: list[tuple[int, int, int]]
) -> None:
    """The profile does not say the line is unrun, and the survivor stays one."""
    recorded(records, [f"{UNREACHABLE} {WHY}"])
    records.cover_lines(a=blocks, b=[(3, 5, 1)])
    records.report("a", UNRUN)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{AT}:3 error_nilify err -> nil\n"
        + summary_line((2, 1, 1, 0, 0, 1))
    )
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:unreachable error_nilify records a mutant"
        " the leg does not report NOT COVERED — kill it with an assertion, or"
        " where no input can tell, record it //mutants:equivalent\n" + RED_TAIL
    )


@pytest.mark.parametrize(
    ("record", "says", "excluded"),
    [
        ("", "names no mutator", 0),
        (
            " error_nilify err nil the key is constant",
            (
                "error_nilify names no mutant: write its column, what it replaced"
                " and what it wrote after its type"
            ),
            0,
        ),
        (" error_nilify 3 err nil", "error_nilify gives no reason", 0),
        (
            " error_nilify 3 err nil the key is constant",
            "error_nilify is stale: nothing survives at line 9 — delete it",
            1,
        ),
    ],
    ids=["no-type", "no-column", "no-reason", "stale"],
)
def test_an_unreachable_record_that_explains_nothing_is_red(
    records: Records, record: str, says: str, excluded: int
) -> None:
    """Held to the form and the site an equivalent one is."""
    recorded(records, [f"//mutants:unreachable{record}"])
    unrun(records)
    records.report("a", UNRUN._replace(status="KILLED"))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + summary_line((2, 2, 0, 0, 0, excluded))
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:unreachable {says}\n" + RED_TAIL
    )


def test_a_second_unreachable_record_of_one_mutant_is_red(records: Records) -> None:
    """The first explains the mutant, and the second is stale."""
    recorded(records, [f"{UNREACHABLE} {WHY}"] * 2)
    unrun(records)
    records.report("a", UNRUN._replace(line=10))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:9: //mutants:unreachable error_nilify is stale:"
        " another record explains error_nilify 3 err nil at line 10"
        " — delete it\n" + RED_TAIL
    )


@pytest.mark.parametrize(
    ("count", "refused"),
    [
        (
            1,
            (
                "9: //mutants:unreachable error_nilify records a mutant the leg"
                " does not report NOT COVERED — kill it with an assertion, or"
                " where no input can tell, record it //mutants:equivalent"
            ),
        ),
        (
            0,
            (
                "8: //mutants:equivalent conditional_binary records a mutant no test"
                " runs — untested is not equivalent; add a test, or where none can"
                " run the line, record it //mutants:unreachable"
            ),
        ),
    ],
    ids=["line-runs", "line-does-not"],
)
def test_records_of_both_marks_stacked_are_each_held_to_their_own_mutant(
    records: Records, count: int, refused: str
) -> None:
    """One site for both; a line runs or does not, so one mark is right there."""
    recorded(records, [STACK[0], f"{UNREACHABLE} {WHY}"])
    records.cover_lines(a=[(3, 5, 1), (7, 14, count)], b=[(3, 5, 1)])
    records.report("a", *(row._replace(line=10) for row in (EQUIVALENT, UNRUN)))
    got = records.run_leg()
    assert got.returncode == 1
    red = (1, 0) if count else (0, 1)
    assert got.stdout.endswith(summary_line((3, 1, *red, 0, 2)))
    assert got.stderr == f"{LABEL}: a/a.go:{refused}\n" + RED_TAIL


# An error guard no test can take, and what gomu v0.3.0 and go1.27.5's
# profile say of it (#3155): the `if` and its brace on line 9, the return
# on line 10, the body's end on line 11.
ERR_GUARD = r"//mutants:unreachable branch_condition 2 err\s!=\snil false"
NEVER = "Executable cannot fail in a running test binary"
FORCED = Row("SURVIVED", 9, "branch_condition", 2, "err != nil", "false")
EMPTIED = Row("SURVIVED", 9, "empty_block", 16, "{...}", "{}")
RETURNED = Row("SURVIVED", 10, "error_nilify", 14, "err", "nil")
GUARD_RAN = "7.2,9.16 2 1"
FORCED_LINE = (
    f"{LABEL}: survived: a/a.go:9:2 branch_condition err\\s!=\\snil -> false\n"
)
EMPTIED_LINE = f"{LABEL}: survived: a/a.go:9:16 empty_block {{...}} -> {{}}\n"
RETURNED_LINE = f"{LABEL}: not covered: a/a.go:10:14 error_nilify err -> nil\n"
CLAIM = f"{LABEL}: a/a.go:8: //mutants:unreachable branch_condition"
EXPLAINED_TWICE = "is stale: another record explains"
NOT_PLACED = (
    "claims a branch the coverage profile does not place: more than an"
    " init and the condition stands between the `if` and the end of its block,"
    " a function literal or a comment — kill the mutant with an assertion, or"
    " where no input can tell, record it //mutants:equivalent"
)


def guarded(
    records: Records,
    *blocks: str,
    code: str = "\tif err != nil {",
    above: tuple[str, ...] = (f"{ERR_GUARD} {NEVER}",),
) -> None:
    """Record a guard over its source, and a profile given block by block."""
    recorded(records, list(above))
    text = (records.tree / "a/a.go").read_text()
    records.write("a/a.go", text.replace(IF_LINE, code))
    records.cover.write_text(
        "mode: set\n" + "".join(f"{MODULE}/a/a.go:{block}\n" for block in blocks)
    )


def test_a_guard_record_explains_what_follows_from_it(records: Records) -> None:
    """The condition, the emptied body and what is in it: one record (#3155).

    Whatever order the report and the profile give them in.
    """
    guarded(records, "12.2,14.1 1 1", "10.3,11.1 1 0", GUARD_RAN)
    records.report("a", RETURNED, EMPTIED, FORCED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((4, 1, 0, 0, 0, 1))


def test_a_guard_record_after_another_record_explains_its_branch(
    records: Records,
) -> None:
    """A record that claims no guard does not end the reading."""
    guarded(records, "3.1,5.2 1 1", GUARD_RAN, "10.3,11.1 1 0")
    text = (records.tree / "a/a.go").read_text()
    sum_ = "return x + y"
    records.write(
        "a/a.go",
        text.replace(sum_, f"{sum_} //mutants:equivalent arithmetic 9 < <= the same"),
    )
    records.report("a", Row("SURVIVED", 4, "arithmetic"), FORCED, EMPTIED, RETURNED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((5, 1, 0, 0, 0, 2))


def test_a_guard_is_read_in_the_tree_the_leg_is_handed(records: Records) -> None:
    """Its source is found from the root, whatever the working directory."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    records.report("a", FORCED, EMPTIED, RETURNED)
    for name, value in records.env.items():
        records.monkeypatch.setenv(name, value)
    records.monkeypatch.chdir(records.tmp)
    assert weekly(records.root) == 0


@pytest.mark.parametrize(
    ("start", "end", "want"),
    [
        ((2, 2), (2, 10), b"if a &&"),
        ((2, 5), (3, 4), b"a &&\n\tb "),
        ((1, 4), (3, 4), "é;\n\tif a &&\n\tb ".encode()),
        ((1, 6), (1, 7), b";"),
    ],
    ids=["one-line", "two-lines", "three-lines", "after-two-bytes"],
)
def test_source_is_cut_at_gos_places(
    start: tuple[int, int], end: tuple[int, int], want: bytes
) -> None:
    """From the first place up to the last, which is left out, by bytes."""
    source = "a, é;\n\tif a &&\n\tb {\n".encode()
    first, last = mutants_go.Place(*start), mutants_go.Place(*end)
    assert mutants_go.between(source, first, last) == want


def test_a_guard_record_over_a_branch_a_test_takes_is_red(records: Records) -> None:
    """The body ran, so it can be reached, and nothing is explained."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 1")
    records.report("a", FORCED, EMPTIED, RETURNED)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + FORCED_LINE
        + EMPTIED_LINE
        + f"{AT.replace(':9', ':10')}:14 error_nilify err -> nil\n"
        + summary_line((4, 1, 3, 0, 0, 1))
    )
    assert got.stderr == (
        f"{CLAIM} claims a branch no test can take, and a test takes the branch"
        " — kill the mutant with an assertion, or where no input can tell,"
        " record it //mutants:equivalent\n" + RED_TAIL
    )


@pytest.mark.parametrize("does", ["f()", "<-c"], ids=["call", "receive"])
def test_a_guard_record_on_a_condition_that_acts_is_red(
    records: Records, does: str
) -> None:
    """`false` removes a call or a receive, which no untaken branch explains."""
    guarded(
        records,
        GUARD_RAN,
        "10.3,11.1 1 0",
        code=f"\tif {does} != nil {{",
        above=(ERR_GUARD.replace("err", does) + f" {NEVER}",),
    )
    records.report("a", FORCED._replace(original=f"{does} != nil"), EMPTIED)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + FORCED_LINE.replace("err", does)
        + EMPTIED_LINE
        + summary_line((3, 1, 2, 0, 0, 1))
    )
    assert got.stderr == (
        f"{CLAIM} claims a branch whose condition holds a call or a receive,"
        " which `false` removes too — kill the mutant with an assertion, or"
        " where no input can tell, record it //mutants:equivalent\n" + RED_TAIL
    )


@pytest.mark.parametrize("ran", [1, 0], ids=["literal-ran", "literal-did-not"])
@pytest.mark.parametrize(
    ("code", "condition", "blocks"),
    [
        (
            "\tif err := walk(func() error {\n\t\treturn nil\n\t}); err != nil {",
            "err != nil",
            ["9.2,9.30 1 1", "10.3,11.1 1 {}", "12.3,13.1 1 1"],
        ),
        (
            "\tif err := walk(func() error { return nil }); err != nil {",
            "err != nil",
            ["9.2,9.30 1 1", "9.32,9.44 1 {}", "10.3,11.1 1 1"],
        ),
        (
            "\tif r := walk(func() error {\n\t\treturn nil\n\t}) != nil; r {",
            "r",
            ["9.2,9.28 1 1", "10.3,11.1 1 {}", "12.3,13.1 1 1"],
        ),
    ],
    ids=["several-lines", "one-line", "a-suffix-of-the-result-type"],
)
def test_a_guard_record_over_a_literal_in_its_init_is_red(
    records: Records, code: str, condition: str, blocks: list[str], ran: int
) -> None:
    """The block that starts next is the literal's, and says nothing of the branch.

    The profiles are go1.27.5's; a test takes each of these branches.
    """
    name = f"branch_condition 2 {mutants_go.word(condition)} false"
    guarded(
        records,
        *(block.format(ran) for block in blocks),
        code=code,
        above=(f"//mutants:unreachable {name} {NEVER}",),
    )
    records.report("a", FORCED._replace(original=condition))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout.endswith(" -> false\n" + summary_line((2, 1, 1, 0, 0, 1)))
    assert got.stderr == f"{CLAIM} {NOT_PLACED}\n" + RED_TAIL


def test_a_guard_record_over_a_comment_in_its_condition_is_red(
    records: Records,
) -> None:
    """The comment is no part of the condition gomu names, so it is refused."""
    guarded(
        records,
        "7.2,11.5 2 1",
        "12.3,13.1 1 0",
        code="\tif a &&\n\t\t// why\n\t\tb {",
        above=(ERR_GUARD.replace(r"err\s!=\snil", r"a\s&&\sb") + f" {NEVER}",),
    )
    records.report("a", FORCED._replace(original="a && b"))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout.endswith(" -> false\n" + summary_line((2, 1, 1, 0, 0, 1)))
    assert got.stderr == f"{CLAIM} {NOT_PLACED}\n" + RED_TAIL


@pytest.mark.parametrize(
    "code",
    ['\tif err := f("x"); err != nil {', '\tif err := f("é\u2028"); err != nil {'],
    ids=["ascii", "bytes-are-not-characters"],
)
def test_a_guard_record_after_an_init_explains_its_branch(
    records: Records, code: str
) -> None:
    """The condition is what follows the init, by go's columns: bytes."""
    brace = len(code.encode())
    guarded(records, f"7.2,9.{brace} 2 1", "10.3,11.1 1 0", code=code)
    records.report("a", FORCED, EMPTIED._replace(column=brace), RETURNED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((4, 1, 0, 0, 0, 1))


def test_a_guard_record_whose_mutant_does_not_compile_is_red(
    records: Records,
) -> None:
    """Forced to `false`, a condition alone in reading a variable: NOT_VIABLE."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    records.errors["a", 9] = COMPILE_ERROR
    records.report("a", FORCED._replace(status="NOT_VIABLE"), EMPTIED)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + EMPTIED_LINE + summary_line((3, 1, 1, 0, 1, 1))
    assert got.stderr == (
        rf"{CLAIM} names branch_condition 2 err\s!=\snil false,"
        " but what survives here is empty_block 16 {...} {}\n" + RED_TAIL
    )


@pytest.mark.parametrize("mark", ["unreachable", "equivalent"])
def test_a_record_of_what_a_guard_record_explains_is_red(
    records: Records, mark: str
) -> None:
    """One claim, one place, under whichever mark it is written again."""
    guarded(records, GUARD_RAN, "11.3,12.1 1 0")
    records.write(
        "a/a.go",
        (records.tree / "a/a.go")
        .read_text()
        .replace(
            "\t\treturn -1",
            f"\t\t//mutants:{mark} error_nilify 14 err nil {NEVER}\n\t\treturn -1",
        ),
    )
    records.report("a", FORCED, EMPTIED, RETURNED._replace(line=11))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + summary_line((4, 1, 0, 0, 0, 2))
    assert got.stderr == (
        f"{LABEL}: a/a.go:10: //mutants:{mark} error_nilify {EXPLAINED_TWICE}"
        " error_nilify 14 err nil at line 11 — delete it\n" + RED_TAIL
    )


@pytest.mark.parametrize(
    ("again", "names"),
    [
        (f"{ERR_GUARD} {NEVER}", r"branch_condition 2 err\s!=\snil false"),
        (
            f"//mutants:equivalent empty_block 16 {{...}} {{}} {NEVER}",
            "empty_block 16 {...} {}",
        ),
    ],
    ids=["the-guard", "its-body-emptied"],
)
def test_a_second_record_on_a_recorded_guard_is_red(
    records: Records, again: str, names: str
) -> None:
    """A guard's own two mutants are explained once, too."""
    first = f"{ERR_GUARD} {NEVER}"
    guarded(records, "7.2,10.16 2 1", "11.3,12.1 1 0", above=(first, again))
    records.report("a", FORCED._replace(line=10), EMPTIED._replace(line=10))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + summary_line((3, 1, 0, 0, 0, 2))
    mark, kind = again.split()[:2]
    assert got.stderr == (
        f"{LABEL}: a/a.go:9: {mark} {kind} {EXPLAINED_TWICE} {names}"
        " at line 10 — delete it\n" + RED_TAIL
    )


def test_a_guard_record_leaves_the_else_body_a_survivor(records: Records) -> None:
    """`} else {` ends the body and opens another, on one line."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0", "12.3,13.1 1 1")
    records.report("a", FORCED, EMPTIED, EMPTIED._replace(line=11, column=9))
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring()
        + f"{LABEL}: not covered: a/a.go:11:9 empty_block {{...}} -> {{}}\n"
        + summary_line((4, 1, 0, 1, 0, 1))
    )


@pytest.mark.parametrize(
    ("line", "column"),
    [(10, 13), (11, 4), (12, 3)],
    ids=["the-brace-that-ends-it", "a-nested-body", "after-the-nested-body"],
)
def test_a_guard_record_leaves_a_later_block_of_the_body_not_covered(
    records: Records, line: int, column: int
) -> None:
    """The body branches: what stands past its first block has its own record."""
    guarded(records, GUARD_RAN, "10.3,10.13 1 0", "11.4,12.1 1 0", "12.3,13.1 1 0")
    later = RETURNED._replace(line=line, column=column)
    records.report("a", FORCED, EMPTIED, RETURNED._replace(column=3), later)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring()
        + f"{LABEL}: not covered: a/a.go:{line}:{column} error_nilify err -> nil\n"
        + summary_line((5, 1, 0, 1, 0, 1))
    )


@pytest.mark.parametrize(
    ("code", "blocks", "guard", "brace"),
    [
        (
            "\t} else if err != nil {",
            ["7.2,7.12 1 1", "8.3,9.1 1 1", "9.9,9.23 1 1", "10.3,11.1 1 0"],
            Row("SURVIVED", 9, "branch_condition", 9, "err != nil", "false"),
            (9, 23),
        ),
        (
            "\tif err !=\n\t\tnil {",
            ["7.2,10.7 2 1", "11.3,12.1 1 0"],
            Row("SURVIVED", 9, "branch_condition", 2, "err != nil", "false"),
            (10, 7),
        ),
    ],
    ids=["else-if", "two-lines"],
)
def test_a_guard_record_explains_an_else_if_and_a_long_condition(
    records: Records,
    code: str,
    blocks: list[str],
    guard: Row,
    brace: tuple[int, int],
) -> None:
    """Each `if` has its own block, which ends at its own brace."""
    guarded(records, *blocks, code=code)
    text = (records.tree / "a/a.go").read_text()
    records.write(
        "a/a.go",
        text.replace("branch_condition 2", f"branch_condition {guard.column}"),
    )
    line, column = brace
    records.report(
        "a",
        guard,
        EMPTIED._replace(line=line, column=column),
        RETURNED._replace(line=line + 1),
    )
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((4, 1, 0, 0, 0, 1))


def test_a_guard_record_over_a_body_with_no_mutant_is_not_stale(
    records: Records,
) -> None:
    """`return err` has none: the guard's own two are explained."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    records.report("a", FORCED, EMPTIED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((3, 1, 0, 0, 0, 1))


@pytest.mark.parametrize(
    ("kind", "written"),
    [("branch_condition", "true"), ("return_bool", "false")],
    ids=["forced-true", "another-type"],
)
def test_an_unreachable_record_of_another_covered_mutant_is_red(
    records: Records, kind: str, written: str
) -> None:
    """Only the condition forced to `false` is a guard's claim."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    text = (records.tree / "a/a.go").read_text()
    records.write(
        "a/a.go",
        text.replace("branch_condition", kind).replace("nil false", f"nil {written}"),
    )
    records.report("a", FORCED._replace(kind=kind, mutated=written), EMPTIED)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout.endswith(EMPTIED_LINE + summary_line((3, 1, 2, 0, 0, 1)))
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:unreachable {kind} records a mutant the"
        " leg does not report NOT COVERED — kill it with an assertion, or"
        " where no input can tell, record it //mutants:equivalent\n" + RED_TAIL
    )


def test_an_equivalent_record_of_a_guard_explains_its_one_mutant(
    records: Records,
) -> None:
    """The claim is the mark's: the emptied body and the return still stand."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    text = (records.tree / "a/a.go").read_text()
    records.write("a/a.go", text.replace("unreachable", "equivalent"))
    records.report("a", FORCED, EMPTIED, RETURNED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring() + EMPTIED_LINE + RETURNED_LINE + summary_line((4, 1, 1, 1, 0, 1))
    )


def test_a_record_of_a_guard_no_test_reaches_is_its_one_mutants(
    records: Records,
) -> None:
    """The `if` did not run: the record explains what it did at v3.0.0."""
    guarded(records, GUARD_RAN.replace("2 1", "2 0"), "10.3,11.1 1 0")
    records.report("a", FORCED, EMPTIED, RETURNED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring()
        + EMPTIED_LINE.replace("survived", "not covered")
        + RETURNED_LINE
        + summary_line((4, 1, 0, 2, 0, 1))
    )


def test_a_guard_record_explains_nothing_in_another_file(records: Records) -> None:
    """The same places in b/b.go are another guard's."""
    guarded(records, GUARD_RAN, "10.3,11.1 1 0")
    with records.cover.open("a") as profile:
        profile.write(f"{MODULE}/b/b.go:{GUARD_RAN}\n{MODULE}/b/b.go:10.3,11.1 1 0\n")
    records.report("a", FORCED, EMPTIED, RETURNED)
    records.report("b", EMPTIED, RETURNED)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout == (
        measuring()
        + (EMPTIED_LINE + RETURNED_LINE).replace("a/a.go", "b/b.go")
        + summary_line((5, 0, 1, 1, 0, 1))
    )


@pytest.mark.parametrize(
    "blocks",
    [[], ["1.1,2.1 1 1"], [GUARD_RAN]],
    ids=["file-not-named", "no-block-holds-it", "no-block-follows"],
)
def test_a_guard_record_the_profile_is_silent_about_is_red(
    records: Records, blocks: list[str]
) -> None:
    """No body to read, so no word that the branch never ran."""
    guarded(records, *blocks)
    records.report("a", FORCED)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == measuring() + FORCED_LINE + summary_line((2, 1, 1, 0, 0, 1))
    assert got.stderr == (
        f"{CLAIM} records a mutant the leg does not report NOT COVERED — kill"
        " it with an assertion, or where no input can tell, record it"
        " //mutants:equivalent\n" + RED_TAIL
    )


# The three equivalent mutants of a line of three guards.
GUARDS = [EQUIVALENT._replace(column=column) for column in (5, 20, 35)]
STACK = [
    f"//mutants:equivalent conditional_binary {column} == <= never negative"
    for column in (5, 20, 35)
]


def test_records_stack_above_their_line(records: Records) -> None:
    """Three records, one line, its three survivors."""
    recorded(records, STACK)
    records.report("a", *(row._replace(line=11) for row in GUARDS))
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((4, 1, 0, 0, 0, 3))


@pytest.mark.parametrize("between", ["", "// a length"], ids=["blank", "comment"])
def test_a_record_not_directly_above_code_has_no_site(
    records: Records, between: str
) -> None:
    """What stands between ends the run: the record explains nothing below."""
    recorded(records, [STACK[0], between, STACK[1]])
    records.report("a", *(row._replace(line=11) for row in GUARDS[:2]))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:11:5 conditional_binary == -> <=\n"
        + summary_line((3, 1, 1, 0, 0, 2))
    )
    assert got.stderr == (
        f"{SITE} conditional_binary is stale: nothing survives at line 9"
        " — delete it\n" + RED_TAIL
    )


def test_results_alike_are_one_mutant(records: Records) -> None:
    """`a && b && c`: gomu runs the first operator's change twice."""
    recorded(records, ["//mutants:equivalent logical_binary 9 && || the same"])
    records.report("a", *[Row("SURVIVED", 9, "logical_binary", 9, "&&", "||")] * 2)
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((2, 1, 0, 0, 0, 1))


@pytest.mark.parametrize(
    ("statuses", "want"),
    [
        (["KILLED", "KILLED"], "KILLED"),
        (["KILLED", "SURVIVED"], "SURVIVED"),
        (["SURVIVED", "KILLED"], "SURVIVED"),
        (["ERROR", "SURVIVED"], "SURVIVED"),
        (["SURVIVED", "ERROR"], "SURVIVED"),
        (["TIMED_OUT", "ERROR"], "ERROR"),
        (["ERROR", "KILLED"], "ERROR"),
    ],
)
def test_alike_results_are_killed_only_if_all_were(
    statuses: list[str], want: str
) -> None:
    """A survivor if any survived; one of another mutant is kept beside it."""
    mutant = mutants_go.Mutant("/r/a.go", 9, 9, "logical_binary", "&&", "||")
    other = mutants_go.Mutant("/r/a.go", 9, 9, "logical_binary", "||", "&&")
    alike = tuple(mutants_go.Result(mutant, status, "", "") for status in statuses)
    beside = mutants_go.Result(other, "KILLED", "", "")
    assert mutants_go.distinct((*alike, beside)) == [
        mutants_go.Result(mutant, want, "", ""),
        beside,
    ]


def test_a_second_record_of_one_mutant_is_red(records: Records) -> None:
    """It explains nothing, and would hide the next survivor it names."""
    recorded(records, [STACK[0]], trailing=f" {STACK[0]}")
    records.report("a", EQUIVALENT, EQUIVALENT)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:9: //mutants:equivalent conditional_binary is stale:"
        " another record explains conditional_binary 5 == <= at line 9"
        " — delete it\n" + RED_TAIL
    )


SURVIVED_HERE = (
    "but what survives here is branch_condition 2 len(a)\\s==\\s0 true,"
    " conditional_binary 5 == !=, conditional_binary 5 == <=,"
    " conditional_binary 20 == \\0"
)
NO_MUTANT = (
    "names no mutant: write its column, what it replaced and what it wrote"
    " after its type"
)


@pytest.mark.parametrize(
    ("record", "says", "excluded"),
    [
        (
            "6 == <= a length",
            f"names conditional_binary 6 == <=, {SURVIVED_HERE}",
            1,
        ),
        (
            "5 > <= a length",
            f"names conditional_binary 5 > <=, {SURVIVED_HERE}",
            1,
        ),
        (
            "5 == >= a length",
            f"names conditional_binary 5 == >=, {SURVIVED_HERE}",
            1,
        ),
        ("a length is never negative", NO_MUTANT, 0),
        ("5 ==", NO_MUTANT, 0),
        ("5 == <=", "gives no reason", 0),
    ],
    ids=["column", "original", "written", "old-form", "short", "no-reason"],
)
def test_a_record_that_names_no_survivor_says_what_survived(
    records: Records, record: str, says: str, excluded: int
) -> None:
    """By the name of each, as a record would give it."""
    recorded(records, [f"//mutants:equivalent conditional_binary {record}"])
    records.report(
        "a",
        GAP._replace(column=20, mutated=""),
        EQUIVALENT,
        GAP,
        Row("SURVIVED", 9, "branch_condition", 2, "len(a) == 0", "true"),
    )
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{AT}:20 conditional_binary == -> \\0\n"
        + f"{AT}:5 conditional_binary == -> <=\n"
        + f"{AT}:5 conditional_binary == -> !=\n"
        + f"{AT}:2 branch_condition len(a)\\s==\\s0 -> true\n"
        + summary_line((5, 1, 4, 0, 0, excluded))
    )
    assert got.stderr == f"{SITE} conditional_binary {says}\n" + RED_TAIL


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("", r"\0"),
        ("-", "-"),
        (r"\0", r"\\0"),
        ("a b", r"a\sb"),
        (r"a\sb", r"a\\sb"),
        ("\t\n\r", r"\t\n\r"),
        ("\f\u2028", r"\u000c\u2028"),
    ],
)
def test_a_text_is_one_word_no_other_text_shares(text: str, want: str) -> None:
    """Whitespace escaped, a backslash doubled, and the empty text its own."""
    assert mutants_go.word(text) == want


def test_a_statement_is_named_on_one_line(planted: Planted) -> None:
    """Gomu prints a removed statement as source, over several lines."""
    planted.adopt()
    original = "defer func() {\n\tf()\n}()"
    planted.report(
        "a", Row("SURVIVED", 8, "statement_removal", 2, original, "<removed>")
    )
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:8:2 statement_removal"
        + r" defer\sfunc()\s{\n\tf()\n}() -> <removed>"
        + "\n"
        + summary_line((2, 1, 1, 0, 0, 0))
    )


def test_gomu_runs_with_the_real_go_first_on_path(planted: Planted) -> None:
    """A shim first on PATH is put behind the toolchain's own go."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    want = {f"sees {planted.goroot}/bin/go"}
    seen = set(planted.calls("sees"))
    assert seen == want


def test_gomu_is_called_per_file_with_a_worker_per_cpu(planted: Planted) -> None:
    """Each file, absolute; the limit from its package's time and the workers."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    want = [
        called(planted.root / "a/a.go", 30),
        called(planted.root / "b/b.go", 493),
    ]
    assert planted.calls("gomu") == want


def test_one_worker_where_no_cap_is_enforced(planted: Planted) -> None:
    """Anywhere but Linux: one suite at once, the limit scaled for one, said once."""
    planted.adopt()
    planted.clean_reports()
    planted.monkeypatch.setattr(sys, "platform", "darwin")
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert planted.calls("gomu") == [
        called(planted.root / "a/a.go", 30, at_once=1),
        called(planted.root / "b/b.go", 124, at_once=1),
    ]
    line = f"{LABEL}: one mutant at a time, with no memory cap: darwin"
    said = f"{line} enforces none\n"
    assert got.stdout == measuring() + said + summary_line((3, 3, 0, 0, 0, 0))


def test_every_tool_starts_in_a_scope_with_no_cap(planted: Planted) -> None:
    """The baseline and each gomu run: only a test binary runs mutated code."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert planted.calls("limited") == [
        *(
            f"limited --scope {planted.goroot}/bin/{line}"
            for line in planted.calls("go test")
        ),
        *(f"limited --scope {planted.shims}/{line}" for line in planted.calls("gomu")),
    ]
    assert len(planted.calls("limited")) == 3


def test_a_test_binary_is_not_known_by_its_arguments() -> None:
    """The unmutated run's differ from a mutant's, which would find no record."""
    flag, starting = mutants_go.each_test(Path("/run"))
    words = shlex.split(starting)
    assert (flag, words[3]) == ("-exec", "limited")
    assert words[4:] == [
        *("--data", "2147483648", "--capped", "/run/capped"),
        *("--limits", "/run"),
    ]
    assert "--by-arguments" not in words


def test_each_test_binary_is_recorded_before_any_mutant(planted: Planted) -> None:
    """The baseline and every gomu run name one directory, there and nowhere else."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    log = planted.log.read_text().splitlines()
    tools = [line for line in log if line.startswith(("go test", "gomu "))]
    assert [line.split()[1] for line in tools] == ["test", "run", "run"]
    named = [STARTS.findall(f"{line}\n") for line in tools]
    assert len(named[0]) == 1
    assert named == [named[0]] * 3
    for started in (line for line in log if line.startswith("limited ")):
        own, _, _ = started.partition(" -exec ")
        assert "--limits" not in own


def test_what_ended_at_a_limit_is_said(planted: Planted) -> None:
    """Each limit's ends are counted over the whole shard, and change no count."""
    planted.adopt()
    planted.clean_reports()
    planted.env["PLANT_CPU_ENDED"] = "a.test\\nb.test\\n"
    planted.env["PLANT_CAPPED"] = "a.test\\n"
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert got.stdout == measuring() + summary_line((3, 3, 0, 0, 0, 0), cpu=4, capped=2)


def test_an_uncounted_machine_has_one_worker(planted: Planted) -> None:
    """Python answers None where it cannot count the CPUs."""
    planted.monkeypatch.setattr(os, "process_cpu_count", lambda: None)
    assert mutants_go.workers() == 1


def test_a_mutant_ended_at_its_limit_is_killed(planted: Planted) -> None:
    """The test binary's own panic, as go1.27.5 prints it, is a failed test."""
    planted.adopt()
    planted.clean_reports()
    report = {
        "totalMutants": 1,
        "results": [
            {
                "mutant": {
                    "filePath": f"{planted.root}/a/a.go",
                    "line": 8,
                    "column": 9,
                    "type": "conditional",
                    "original": "<",
                    "mutated": "<=",
                },
                "status": "KILLED",
                "output": "panic: test timed out after 2s\n\trunning tests:\n"
                "\t\tTestHangs (2s)\n\nFAIL\texample.com/p\t2.294s\nFAIL\n",
            }
        ],
    }
    (planted.reports / "a.json").write_text(json.dumps(report))
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert got.stdout == measuring() + summary_line((2, 2, 0, 0, 0, 0))


def test_gomu_finds_the_root_gomuignore_from_the_scratch_directory(
    planted: Planted,
) -> None:
    """The absolute file path, not the CWD, leads gomu to the adoption file."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    want = [f"ignore {planted.root}/.gomuignore"] * 2
    assert planted.calls("ignore") == want
    assert f"cwd {planted.root}" not in planted.calls("cwd")


def test_a_mise_shim_is_resolved_to_the_binary(planted: Planted) -> None:
    """The binary runs, not the shim, so its go children see real go."""
    planted.adopt()
    planted.clean_reports()
    misebin = planted.tmp / "misebin"
    misebin.mkdir()
    (misebin / "mise").write_text(MISE_STUB)
    (misebin / "mise").chmod(0o755)
    (misebin / "gomu").symlink_to(misebin / "mise")
    planted.env["PATH"] = f"{misebin}{os.pathsep}{planted.env['PATH']}"
    planted.env["PLANT_REAL_GOMU"] = f"{planted.shims}/gomu"
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert len(planted.calls("gomu run")) == 2


def test_a_gomu_built_with_an_older_go_is_refused(planted: Planted) -> None:
    """The v0.3.0 release binary (Go 1.24.13) under Go 1.27 is red."""
    planted.adopt()
    planted.clean_reports()
    planted.env["PLANT_GOMU_GO"] = "go1.24.13"
    got = planted.run_leg()
    assert got.returncode == 1
    assert not got.stdout
    assert got.stderr == (
        f"{LABEL}: {planted.shims}/gomu was built with go1.24.13, older than the"
        " go1.27.4 it runs under —\n"
        "  rebuild it with the repository's go:\n"
        "    mise install go:github.com/sivchari/gomu/cmd/gomu\n"
    )
    assert planted.calls("gomu") == []


def test_a_gomu_built_with_the_same_go_runs(planted: Planted) -> None:
    """Equal build and toolchain versions pass the check."""
    planted.adopt()
    planted.clean_reports()
    planted.env |= {"PLANT_GOMU_GO": "go1.27.4", "PLANT_GO": "go1.27.4"}
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr


def test_a_long_build_report_is_read_to_the_end(planted: Planted) -> None:
    """A `version -m -json` past a pipe buffer cannot kill the leg (#1637).

    A reader that stopped at the first line closed the pipe on a go
    still writing its dependency list, and pipefail turned the
    SIGPIPE into a silent 141; the object is read whole.
    """
    planted.adopt()
    planted.clean_reports()
    planted.env["PLANT_GOMU_TAIL"] = "200000"
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert not got.stderr
    assert len(planted.calls("gomu run")) == 2


def test_nothing_gomu_writes_lands_in_the_tree(planted: Planted) -> None:
    """History and report go to a scratch directory, never the tree."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    for cwd in planted.calls("cwd"):
        assert cwd != f"cwd {planted.root}"
    assert not (planted.tree / ".gomu_history.json").exists()
    assert not (planted.tree / "mutation-report.json").exists()


def test_each_gomu_run_is_in_the_legs_own_scratch_directory(
    planted: Planted,
) -> None:
    """Each file's run directory sits beside the profile, so it goes with it."""
    planted.adopt()
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    (tested,) = planted.calls("go test")
    profile = next(
        arg.removeprefix("-coverprofile=")
        for arg in tested.split()
        if arg.startswith("-coverprofile=")
    )
    scratch = Path(profile).resolve().parent
    runs = [Path(line.removeprefix("cwd ")) for line in planted.calls("cwd")]
    assert [run.parent for run in runs] == [scratch] * 2
    assert len(set(runs)) == 2


def test_a_path_is_spelled_from_the_root() -> None:
    """A file below the root loses the root; the root itself is ""."""
    assert mutants_go.relative("/r/a/a.go", "/r") == "a/a.go"
    assert mutants_go.relative("/r", "/r") == ""


def test_a_generated_file_is_not_mutated(planted: Planted) -> None:
    """Go's generated-code marker keeps a file out of the population."""
    planted.adopt()
    planted.write("b/b.go", "// Code generated by hand. DO NOT EDIT.\n\n" + B_GO)
    planted.clean_reports()
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert len(planted.calls("gomu")) == 1
    assert summary_line((2, 2, 0, 0, 0, 0)) in got.stdout


def test_the_first_shard_mutates_the_first_file(planted: Planted) -> None:
    """Shard 1/2 is a.go alone, the first in order; its package is measured."""
    planted.adopt()
    planted.report("a", ("KILLED", 4, "arithmetic"))
    planted.env |= {"MUTANTS_SHARD": "1/2", "MUTANTS_SUMMARY_DIR": str(planted.summary)}
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert (
        got.stdout
        == (
            f"{LABEL}: measuring coverage of 1 package(s), shard 1/2\n"
            f"{LABEL}: shard 1/2: 1 mutants, 1 killed, 0 survived,"
            " 0 not covered, 0 not viable, 0 excluded\n"
        )
        + limits_line()
    )
    assert len(planted.calls("gomu")) == 1
    assert (planted.summary / "go.tsv").read_text() == "1/2\t1\t1\t0\t0\twhole\n"


def test_the_last_shard_mutates_its_file_and_writes_its_counts(
    planted: Planted,
) -> None:
    """Shard 2/2 is b.go alone; excluded is the whole tree's."""
    planted.adopt()
    planted.write(
        "a/a.go",
        A_GO.replace(IF_LINE, ABOVE),
    )
    planted.report("b", ("KILLED", 4, "arithmetic"), ("SURVIVED", 4, "return"))
    planted.env |= {"MUTANTS_SHARD": "2/2", "MUTANTS_SUMMARY_DIR": str(planted.summary)}
    got = planted.run_leg()
    assert got.returncode == 1
    assert (
        got.stdout
        == (
            f"{LABEL}: measuring coverage of 1 package(s), shard 2/2\n"
            f"{LABEL}: survived: b/b.go:4:9 return < -> <=\n"
            f"{LABEL}: shard 2/2: 2 mutants, 1 killed, 1 survived,"
            " 0 not covered, 0 not viable, 1 excluded\n"
        )
        + limits_line()
    )
    assert len(planted.calls("gomu")) == 1
    assert (planted.summary / "go.tsv").read_text() == "2/2\t2\t1\t1\t1\twhole\n"


@pytest.mark.parametrize(
    ("shard", "files", "packages"),
    [
        ("1/2", ["a/a.go", "a/c.go", "b/e.go"], [f"{MODULE}/a", f"{MODULE}/b"]),
        ("2/2", ["a/b.go", "b/d.go", "b/f.go"], [f"{MODULE}/a", f"{MODULE}/b"]),
        ("6/6", ["b/f.go"], [f"{MODULE}/b"]),
    ],
)
def test_a_weekly_shard_takes_every_nth_file(
    planted: Planted, shard: str, files: list[str], packages: list[str]
) -> None:
    """Two packages of three files: cut by file, sorted, never by package."""
    planted.adopt()
    held = {"a": ["a.go", "b.go", "c.go"], "b": ["d.go", "e.go", "f.go"]}
    for name, its in held.items():
        for file in its:
            planted.write(f"{name}/{file}", f"package {name}\n")
    # As go lists a package with cgo in it: its cgo files after the rest.
    planted.listing.write_text(
        f"{MODULE}/b\t{planted.root}/b\td.go\te.go\tf.go\n"
        f"{MODULE}/a\t{planted.root}/a\tb.go\tc.go\ta.go\n"
    )
    planted.env["MUTANTS_SHARD"] = shard
    planted.run_leg()
    assert [line.split()[2] for line in planted.calls("gomu ")] == [
        f"{planted.root}/{file}" for file in files
    ]
    (measured,) = planted.calls("go test")
    assert [w for w in measured.split() if w.startswith(MODULE)] == packages


@pytest.mark.parametrize("bad", ["0/2", "3/2", "1", "a/2"])
def test_a_malformed_shard_is_red(planted: Planted, bad: str) -> None:
    """A typo must not read as "run everything": the reader's message."""
    planted.adopt()
    planted.env["MUTANTS_SHARD"] = bad
    got = planted.run_leg()
    assert got.returncode == 1
    want = f"{TASK}: MUTANTS_SHARD='{bad}' is not a shard (k/n, 1 <= k <= n)\n"
    assert got.stderr == want
    assert not planted.calls("gomu")


def test_a_failing_go_list_is_red_before_any_mutant(planted: Planted) -> None:
    """A tree go cannot list (no go.mod, say) is named, go's own words above."""
    planted.adopt()
    planted.env["PLANT_LIST_STATUS"] = "1"
    got = planted.run_leg()
    assert got.returncode == 1
    assert not got.stdout
    assert got.stderr == f"{LABEL}: go list exited 1\n"
    assert planted.calls("gomu") == []


def isolated(planted: Planted, *names: str) -> str:
    """Make a PATH holding only the named stubs from the shims.

    Returns:
        The directory, as a PATH.

    """
    alone = planted.tmp / "alone"
    path = support.git_only(alone)
    for name in names:
        (alone / name).symlink_to(planted.shims / name)
    return path


def test_a_missing_go_is_red_by_name(planted: Planted) -> None:
    """Adopted with no go on PATH: pin it."""
    planted.adopt()
    planted.env["PATH"] = isolated(planted, "gomu")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: .gomuignore is tracked but go missing — pin go in mise.toml\n"
    )


def test_a_missing_gomu_is_red_with_its_install(planted: Planted) -> None:
    """Gomu is lazy: the leg names the install that brings it."""
    planted.adopt()
    planted.env["PATH"] = isolated(planted, "go")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: gomu missing — the belt pins it lazy; install it by name:\n"
        "    mise install go:github.com/sivchari/gomu/cmd/gomu\n"
    )


def test_a_mise_shim_naming_no_binary_is_red(planted: Planted) -> None:
    """`mise which gomu` printing nothing leaves no binary to run."""
    planted.adopt()
    misebin = planted.tmp / "misebin"
    misebin.mkdir()
    (misebin / "mise").write_text(MISE_STUB)
    (misebin / "mise").chmod(0o755)
    (misebin / "gomu").symlink_to(misebin / "mise")
    planted.env["PATH"] = f"{misebin}{os.pathsep}{planted.env['PATH']}"
    planted.env["PLANT_REAL_GOMU"] = ""
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: gomu resolves to a mise shim and `mise which gomu` names no binary\n"
    )


def test_a_go_outside_the_goroot_is_refused(planted: Planted) -> None:
    """With no go in GOROOT/bin, the shim would answer: red, both named."""
    planted.adopt()
    (planted.goroot / "bin" / "go").unlink()
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: go resolves to {planted.shims}/go, not {planted.goroot}/bin/go\n"
    )


def test_an_unreadable_gomu_build_is_refused_by_name(planted: Planted) -> None:
    """A `GoVersion` that is no Go release is no build information."""
    planted.adopt()
    # A blank, not an empty value: the stub defaults an empty one.
    planted.env["PLANT_GOMU_GO"] = " "
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: {planted.shims}/gomu carries no Go build information —"
        " rebuild it with the repository's go:\n"
        "    mise install go:github.com/sivchari/gomu/cmd/gomu\n"
    )


def test_a_shard_holding_no_file_mutates_nothing(planted: Planted) -> None:
    """Shard 3/3 of two files: no baseline, no gomu, zero counts."""
    planted.adopt()
    planted.env |= {"MUTANTS_SHARD": "3/3", "MUTANTS_SUMMARY_DIR": str(planted.summary)}
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert (
        got.stdout
        == (
            f"{LABEL}: shard 3/3: 0 mutants, 0 killed, 0 survived,"
            " 0 not covered, 0 not viable, 0 excluded\n"
        )
        + limits_line()
    )
    none: list[str] = []
    assert planted.calls("go test") == none
    assert planted.calls("gomu") == none
    assert (planted.summary / "go.tsv").read_text() == "3/3\t0\t0\t0\t0\twhole\n"


# A mutant's limit: ten times its package's own test time, times the
# suites at once (two here), and never under the least it is given.
@pytest.mark.parametrize(
    ("log", "want"),
    [
        (f"ok  \t{MODULE}/a\t12.3s\n", 247),
        (f"ok  \t{MODULE}/a\t1.45s\n", 30),
        (f"ok  \t{MODULE}/a\t1.5s\n", 31),
        (f"ok  \t{MODULE}/a\t(cached)\n", 30),
        (f"ok  \t{MODULE}/b\t12.3s\nok  \t{MODULE}/a\t5s\n", 101),
        (f"FAIL\t{MODULE}/a\t12.3s\n", 30),
        (f"ok  \t{MODULE}/a\n", 30),
        ("", 30),
    ],
)
def test_the_limit_follows_the_package_test_time(log: str, want: int) -> None:
    """Only the package's own `ok` line counts; anything else is the least."""
    assert mutants_go.limit(log, f"{MODULE}/a", 30, 2) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("// Code generated by x. DO NOT EDIT.\n\npackage a\n", True),
        ("package a\n\n// Code generated by x. DO NOT EDIT.\n", False),
        ("// Code generated by x. DO NOT EDIT\npackage a\n", False),
        ("// Code generated by x. DO NOT EDIT.\n", True),
        ("// a file with no package clause\n", False),
    ],
)
def test_the_generated_marker_counts_only_before_the_package(
    tmp_path: Path, text: str, *, want: bool
) -> None:
    """Go's marker, exactly, above the package clause, and nowhere else."""
    path = tmp_path / "x.go"
    path.write_text(text)
    assert mutants_go.generated(path) is want


def test_the_leg_reads_the_tree_it_is_handed_from_anywhere(planted: Planted) -> None:
    """`run` lists and measures its root, with real go first, from any CWD.

    What go test says on stderr is read with its output, never shown on
    a green run.
    """
    planted.adopt()
    planted.clean_reports()
    planted.env["PLANT_TEST_NOISE"] = "go: downloading example.com/q v1.0.0"
    for name, value in planted.env.items():
        planted.monkeypatch.setenv(name, value)
    planted.monkeypatch.chdir(planted.tmp)
    planted.capfd.readouterr()
    assert weekly(planted.root) == 0
    out, err = planted.capfd.readouterr()
    rest, _ = parted(out)
    assert (rest, err) == (measuring() + summary_line((3, 3, 0, 0, 0, 0)), "")
    go = f"{planted.goroot}/bin/go"
    assert planted.calls("go list") == [f"go list -f {mutants_go.LISTING} ./..."]
    assert planted.calls("list sees") == [f"list sees {go} from {planted.root}"]
    (tested,) = planted.calls("go test")
    # The profile goes to the leg's own scratch directory, named by tempfile.
    profile = r"-coverprofile=/\S+/cover\.out"
    module = re.escape(MODULE)
    want = rf"go test -count=1 -vet=off -covermode=set {profile} "
    want += rf"{re.escape(each_test())} {module}/a {module}/b"
    assert re.fullmatch(want, tested), tested
    assert planted.calls("test sees") == [f"test sees {go} from {planted.root}"]


def test_a_report_with_no_results_counts_none(planted: Planted) -> None:
    """Gomu leaves `results` and `totalMutants` out of an empty report."""
    planted.adopt()
    planted.clean_reports()
    (planted.reports / "a.json").write_text("{}")
    got = planted.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((1, 1, 0, 0, 0, 0))


def test_a_survivor_in_a_file_no_test_runs_is_not_covered(
    planted: Planted,
) -> None:
    """A file no test runs: go names its blocks, each with count 0."""
    planted.adopt()
    planted.cover_lines(a=[(3, 5, 0), (7, 12, 0)], b=[(3, 5, 1)])
    planted.report("a", ("SURVIVED", 4, "arithmetic"))
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: not covered: a/a.go:4:9 arithmetic < -> <=\n"
        + summary_line((2, 1, 0, 1, 0, 0))
    )


def test_a_survivor_in_a_file_of_declarations_is_a_survivor(
    planted: Planted,
) -> None:
    """Go's profile never names a file with no statement: silence, too."""
    planted.adopt()
    planted.write("a/a.go", 'package a\n\ntype D struct {\n\tN int `json:"n"`\n}\n')
    planted.cover_lines(b=[(3, 5, 1)])
    planted.report("a", Row("SURVIVED", 4, "string_literal", 8, '`json:"n"`', "``"))
    planted.report("b", ("KILLED", 4, "arithmetic"))
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stdout == (
        measuring()
        + f"{LABEL}: survived: a/a.go:4:8 string_literal"
        + ' `json:"n"` -> ``\n'
        + summary_line((2, 1, 1, 0, 0, 0))
    )


def test_a_record_of_another_type_at_an_untested_site_names_the_type(
    records: Records,
) -> None:
    """Only a record of the not-covered mutant's own type is told to test."""
    records.adopt()
    records.cover_lines(a=[(3, 5, 1), (7, 13, 0)], b=[(3, 5, 1)])
    records.write("a/a.go", A_GO.replace(IF_LINE, ABOVE))
    records.survive_at_sign(9, "branch")
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent conditional names"
        " conditional 9 < <=, but what survives here is branch 9 < <=\n" + RED_TAIL
    )


def test_every_record_after_a_used_one_is_still_held(records: Records) -> None:
    """A record that explained its survivor does not end the reading."""
    records.adopt()
    records.write("a/a.go", A_GO.replace(IF_LINE, ABOVE))
    records.write(
        "b/b.go",
        B_GO.replace("x * 2", "x * 2 //mutants:equivalent arithmetic 9 < <= doubling"),
    )
    records.survive_at_sign(9)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: b/b.go:4: //mutants:equivalent arithmetic is stale:"
        " nothing survives at line 4 — delete it\n" + RED_TAIL
    )


def test_a_bare_mark_names_no_mutator(records: Records) -> None:
    """The mark with nothing after it explains nothing."""
    records.adopt()
    records.write(
        "a/a.go", A_GO.replace(IF_LINE, "\t//mutants:equivalent\n\tif x < 0 {")
    )
    records.survive_at_sign(9)
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:8: //mutants:equivalent names no mutator\n" + RED_TAIL
    )


def test_a_record_in_a_generated_file_is_in_no_mutated_file(
    records: Records,
) -> None:
    """A file out of the population has no mutant to explain."""
    records.adopt()
    records.write(
        "b/b.go",
        "// Code generated by hand. DO NOT EDIT.\n\n"
        + B_GO.replace(
            "x * 2", "x * 2 //mutants:equivalent arithmetic 9 < <= doubling"
        ),
    )
    records.report("a", ("KILLED", 4, "arithmetic"))
    got = records.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: b/b.go:6: //mutants:equivalent is in no mutated file\n" + RED_TAIL
    )


def test_a_mark_outside_a_tracked_go_file_of_the_module_is_not_read(
    records: Records,
) -> None:
    """Vendored code and prose that quote the mark hold no record."""
    records.adopt()
    records.clean_reports()
    (records.tree / "vendor" / "v").mkdir(parents=True)
    records.write("vendor/v/v.go", "package v // //mutants:equivalent x why\n")
    records.write("NOTES.md", "//mutants:equivalent conditional quoted here\n")
    got = records.run_leg()
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == measuring() + summary_line((3, 3, 0, 0, 0, 0))


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (
            "\t//mutants:equivalent conditional 9 < <= zero takes either branch\n",
            (3, ("conditional", 9, "<", "<="), "zero takes either branch"),
        ),
        (
            "\tif x < 0 { //mutants:equivalent branch 2 ! - as //mutants:equivalent\n",
            (2, ("branch", 2, "!", "-"), "as //mutants:equivalent"),
        ),
        (
            "//mutants:equivalent  return \t 12  5   0  why  not  \n",
            (3, ("return", 12, "5", "0"), "why  not"),
        ),
        ("//mutants:equivalent return 12 5 0\n", (3, ("return", 12, "5", "0"), "")),
    ],
)
def test_a_record_is_its_mutant_its_reason_and_its_site(
    text: str, want: tuple[int, tuple[str, int, str, str], str]
) -> None:
    """Type, column, original, written, the reason; code before: own line."""
    site, name, reason = want
    assert mutants_go.records_in("x.go", f"package x\n{text}") == [
        mutants_go.Record(
            "x.go",
            2,
            site,
            mutants_go.Mark.EQUIVALENT,
            name[0],
            mutants_go.Name(*name),
            reason,
        )
    ]


@pytest.mark.parametrize(
    ("fields", "kind", "reason"),
    [
        ("", "", ""),
        (" return", "return", ""),
        (" return 12", "return", "12"),
        (" return 12 0", "return", "12 0"),
        (" return the sign is total", "return", "the sign is total"),
        (" return 2nd value is why", "return", "2nd value is why"),
    ],
)
def test_a_record_without_the_three_fields_names_no_mutant(
    fields: str, kind: str, reason: str
) -> None:
    """The type is read, and what follows it is a reason for nothing."""
    assert mutants_go.records_in("x.go", f"//mutants:equivalent{fields}\n") == [
        mutants_go.Record("x.go", 1, 2, mutants_go.Mark.EQUIVALENT, kind, None, reason)
    ]


def test_a_stack_of_records_has_the_line_below_it_as_its_site() -> None:
    """In file order, of either mark; a line with code ends the run."""
    same = "//mutants:equivalent k 1 a b c"
    unrun = "//mutants:unreachable k 1 a b c"
    text = f"{same}\n\t{unrun}\nx() {same}\n{unrun}\n\n{same}\n"
    read = [(r.line, r.site, r.mark) for r in mutants_go.records_in("x.go", text)]
    equivalent, unreachable = mutants_go.Mark
    assert read == [
        (1, 3, equivalent),
        (2, 3, unreachable),
        (3, 3, equivalent),
        (4, 5, unreachable),
        (6, 7, equivalent),
    ]


@pytest.mark.parametrize(
    ("profile", "want"),
    [
        (
            f"mode: set\n{MODULE}/a/a.go:3.14,5.2 1 1\n{MODULE}/a/a.go:7.2,12.16 3 0\n",
            {"a/a.go": [((3, 14), (5, 2), True), ((7, 2), (12, 16), False)]},
        ),
        (
            f"{MODULE}/a/a.go:7.2,12.16 3 0\n{MODULE}/a/a.go:3.14,5.2 1 2\n",
            {"a/a.go": [((7, 2), (12, 16), False), ((3, 14), (5, 2), True)]},
        ),
        (f"{MODULE}/root.go:1.1,2.2 1 1\n", {"root.go": [((1, 1), (2, 2), True)]}),
        (f"{MODULE}/a/a b.go:4.1,4.9 1 1\n", {"a/a b.go": [((4, 1), (4, 9), True)]}),
        (
            f"example.org/other/o.go:1.1,9.1 1 1\n{MODULE}/a/a.go:2.1,3.1 1 1\n",
            {"a/a.go": [((2, 1), (3, 1), True)]},
        ),
    ],
)
def test_the_profile_is_read_as_blocks_run_and_not(
    profile: str, want: dict[str, list[tuple[tuple[int, int], tuple[int, int], bool]]]
) -> None:
    """Each block's start, its end and whether it ran, by file.

    A block of a package not in the tree is dropped, and the next is
    read; the module's own package lives at the root.
    """
    packages = {MODULE: "", f"{MODULE}/a": "a"}
    assert mutants_go.read_coverage(profile, packages) == {
        path: [
            mutants_go.Block(mutants_go.Place(*start), mutants_go.Place(*end), ran)
            for start, end, ran in blocks
        ]
        for path, blocks in want.items()
    }


def test_the_listing_is_split_on_tabs_and_sorted(planted: Planted) -> None:
    """A directory may hold a space: only go's tab separates the fields."""
    planted.listing.write_text(
        f"{MODULE}/b\t/r/b c\tb.go\tc.go\n{MODULE}/a\t/r/a\ta.go\n"
    )
    env = planted.make_env(**planted.env)
    tools = go_toolchain.Toolchain(f"{planted.goroot}/bin/go", "", env)
    assert mutants_go.listing(planted.root, tools) == [
        mutants_go.Package(f"{MODULE}/a", "/r/a", ("a.go",)),
        mutants_go.Package(f"{MODULE}/b", "/r/b c", ("b.go", "c.go")),
    ]


def test_an_argument_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not one of the leg's modes: the words it is given, not the process's."""
    monkeypatch.setattr("sys.argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        mutants_go.main(["go"])
    assert ended.value.code == support.USAGE
    assert (
        "invalid choice: 'go' (choose from 'listing', 'gate')" in capfd.readouterr().err
    )


# What a change touches, judged in the gate (#2977): the leg under its
# gate task, on a change committed on origin/main's tip.
GATE = "test:go-mutants"
GATED = f"{GATE}: go"


@pytest.fixture
def gated(planted: Planted, as_task: Callable[[str], None]) -> Planted:
    """Plant the adopting module as origin/main, no event named.

    Package `a` holds a second file, and its tests take 0.2 s, which the
    weekly run would give its least limit.

    Returns:
        The row's Planted.

    """
    as_task(GATE)
    planted.monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    planted.adopt()
    planted.write("a/more.go", B_GO.replace("package b", "package a"))
    planted.listing.write_text(
        f"{MODULE}/a\t{planted.root}/a\ta.go\tmore.go\n"
        f"{MODULE}/b\t{planted.root}/b\tb.go\n"
    )
    planted.baseline.write_text(f"ok  \t{MODULE}/a\t0.2s\n")
    planted.clean_reports()
    planted.report("more", ("KILLED", 4, "arithmetic"))
    planted.git("commit", "-q", "-m", "base")
    planted.git("update-ref", "refs/remotes/origin/main", "HEAD")
    return planted


def changing(gated: Planted, *files: str) -> None:
    """Commit one change that adds a line to each file."""
    for path in files:
        target = gated.tree / path
        text = target.read_text() if target.is_file() else ""
        gated.write(path, f"{text}// touched\n")
    gated.git("commit", "-q", "-m", "change")


def test_the_gate_mutates_the_files_the_change_touches(gated: Planted) -> None:
    """The one file, its package alone measured, under the gate's least limit."""
    changing(gated, "a/a.go", "README.md")
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert gated.calls("gomu ") == [called(gated.root / "a/a.go", 300)]
    (measured,) = gated.calls("go test")
    assert measured.endswith(f" {MODULE}/a")
    first, *rest = got.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert rest == [
        f"{GATED}: measuring coverage of 1 package(s)",
        (
            f"{GATED}: 2 mutants, 2 killed, 0 survived, 0 not covered,"
            " 0 not viable, 0 excluded"
        ),
        limits_line(label=GATED).rstrip("\n"),
    ]


@pytest.mark.parametrize(("shard", "file"), [("1/2", "a.go"), ("2/2", "more.go")])
def test_a_gate_shard_takes_files_not_packages(
    gated: Planted, shard: str, file: str
) -> None:
    """Two changed files of one package go to two runners."""
    changing(gated, "a/a.go", "a/more.go")
    gated.monkeypatch.setenv("MUTANTS_SHARD", shard)
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert gated.calls("gomu ") == [called(gated.root / "a" / file, 300)]


def test_the_gate_judges_a_slow_package_under_a_longer_limit(gated: Planted) -> None:
    """200 s of tests, four suites at once: 8001 s, and none is refused (#3164)."""
    changing(gated, "a/a.go")
    gated.baseline.write_text(f"ok  \t{MODULE}/a\t200s\n")
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert gated.calls("gomu ") == [called(gated.root / "a/a.go", 8001)]


def test_a_gate_shard_is_cut_from_the_files_the_listing_handed_on(
    gated: Planted,
) -> None:
    """Three files touched, the middle one not listed: one file to each runner."""
    changing(gated, "a/a.go", "a/more.go", "b/b.go")
    gated.monkeypatch.setenv("MUTANTS_FILES", '["a/a.go", "b/b.go"]')
    for shard, file in (("1/2", "a/a.go"), ("2/2", "b/b.go")):
        gated.log.write_text("")
        gated.monkeypatch.setenv("MUTANTS_SHARD", shard)
        got = gated.run_leg("gate")
        assert got.returncode == 0, got.stderr
        assert gated.calls("gomu ") == [called(gated.root / file, 300)]


@pytest.mark.parametrize(
    ("handed", "why"),
    [("{}", "is not a list"), ("[1]", "is not a string")],
    ids=["object", "number"],
)
def test_a_handed_list_of_another_shape_is_refused_by_name(
    gated: Planted, handed: str, why: str
) -> None:
    """Never read as no list, which would be every touched file."""
    gated.monkeypatch.setenv("MUTANTS_FILES", handed)
    with pytest.raises(decoded.UndecodableError) as refused:
        mutants_go.judged()
    assert str(refused.value) == f"MUTANTS_FILES {why}"


def test_a_change_touching_no_go_file_mutates_nothing(gated: Planted) -> None:
    """Green, and no package's tests are run."""
    changing(gated, "README.md")
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert gated.calls("go test") == []
    assert gated.calls("gomu ") == []


def test_a_record_in_an_untouched_file_is_not_called_stale(gated: Planted) -> None:
    """A record is held to its site only where its file was mutated."""
    kept = f"{ABOVE.replace(IF_LINE, '')}"
    gated.write("b/b.go", f"{B_GO}{kept}\n")
    gated.git("commit", "-q", "-m", "a record")
    gated.git("update-ref", "refs/remotes/origin/main", "HEAD")
    changing(gated, "a/a.go")
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert got.stdout.endswith(f" 1 excluded\n{limits_line(label=GATED)}")


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (".gomuignore", "# touched\n"),
        (
            "mise.lock",
            '[[tools."go:github.com/sivchari/gomu/cmd/gomu"]]\nversion = "1"\n',
        ),
    ],
    ids=["adoption", "tool"],
)
def test_a_change_to_the_leg_itself_mutates_no_other_file(
    gated: Planted, path: str, text: str
) -> None:
    """The change's own files are the selection, and gomu is given none (#3059)."""
    gated.write(path, text)
    gated.git("commit", "-q", "-m", "change")
    got = gated.run_leg("gate")
    assert got.returncode == 0, got.stderr
    assert got.stdout.startswith(f"{GATED}: judging what changed since ")
    assert gated.calls("go test") == []
    assert gated.calls("gomu ") == []


def dry(gated: Planted, name: str, count: int) -> None:
    """Plant what gomu v0.3.0's dry run says of a file (recorded, #3176)."""
    lines = [f"\n../tree/{name}.go ({count} mutants)", "  L4:9  x  y\n"]
    said = lines if count else [""]
    (gated.reports / f"{name}.dry").write_text(
        "Dry run: analyzing 1 file(s) (no mutations will be executed)\n"
        + "\n".join(said)
        + f"\nTotal: {count} mutant(s) across {int(count > 0)} file(s)\n"
    )


def listing_files(gated: Planted, runners: int = 4) -> tuple[Ran, dict[str, str]]:
    """Run `listing` as its job does.

    Returns:
        The run, and what it wrote to the step's output.

    """
    output = gated.tmp / "output"
    output.touch()
    gated.env["GITHUB_OUTPUT"] = str(output)
    got = gated.run_leg("listing", str(runners))
    pairs = (line.split("=", 1) for line in output.read_text().splitlines())
    return got, dict(pairs)


def test_a_listing_of_nothing_starts_no_shard(gated: Planted) -> None:
    """A touched Go file with no mutant and no record: 0, and no test is run."""
    changing(gated, "a/a.go")
    got, said = listing_files(gated)
    assert got.returncode == 0, got.stderr
    assert said == {"files": "[]", "count": "0", "shards": "[]", "of": "0"}
    first, *rest = got.stdout.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    assert rest == [f"{GATED}: 0 of 1 touched file(s) hold a mutant or a record"]
    assert gated.calls("gomu ") == [
        f"gomu run {gated.root}/a/a.go --dry-run --incremental=false"
    ]
    assert gated.calls("go test") == []


def test_a_dry_run_starts_as_every_gomu_does(gated: Planted) -> None:
    """The real go first, in a scope with no cap, in the leg's own scratch."""
    changing(gated, "a/a.go")
    got, _ = listing_files(gated)
    assert got.returncode == 0, got.stderr
    (asked,) = gated.calls("gomu ")
    assert gated.calls("limited") == [f"limited --scope {gated.shims}/{asked}"]
    assert gated.calls("sees") == [f"sees {gated.goroot}/bin/go"]
    (where,) = gated.calls("cwd ")
    assert not Path(where.removeprefix("cwd ")).is_relative_to(gated.root)


def test_a_listing_reads_the_tree_it_is_handed(gated: Planted) -> None:
    """Its packages and records are the root's, whatever the working directory."""
    dry(gated, "a", 2)
    output = gated.tmp / "output"
    gated.monkeypatch.setattr(mutants_go, "touched", lambda: frozenset({"a/a.go"}))
    for name, value in (gated.env | {"GITHUB_OUTPUT": str(output)}).items():
        gated.monkeypatch.setenv(name, value)
    gated.monkeypatch.chdir(gated.tmp)
    assert mutants_go.list_files(gated.root, 4, gated.tmp) == 0
    assert output.read_text().startswith('files=["a/a.go"]\n')
    go = f"{gated.goroot}/bin/go"
    assert gated.calls("list sees") == [f"list sees {go} from {gated.root}"]


def test_a_listing_starts_no_more_shards_than_files(gated: Planted) -> None:
    """Five files touched, two with a mutant, a count of 4: those two, two shards."""
    more = ["c.go", "d.go"]
    for file in more:
        gated.write(f"b/{file}", "package b\n")
    gated.listing.write_text(
        f"{MODULE}/a\t{gated.root}/a\ta.go\tmore.go\n"
        f"{MODULE}/b\t{gated.root}/b\tb.go\tc.go\td.go\n"
    )
    changing(gated, "a/a.go", "a/more.go", *(f"b/{f}" for f in ["b.go", *more]))
    dry(gated, "a", 2)
    dry(gated, "c", 1)
    got, said = listing_files(gated)
    assert got.returncode == 0, got.stderr
    files = ["a/a.go", "b/c.go"]
    assert said == {
        "files": json.dumps(files),
        "count": "2",
        "shards": "[1, 2]",
        "of": "2",
    }
    assert got.stdout.splitlines()[1:] == [
        f"{GATED}: 2 of 5 touched file(s) hold a mutant or a record",
        *(f"{GATED}: listed: {file}" for file in files),
    ]


def test_a_listing_starts_no_more_shards_than_the_repository_gives(
    gated: Planted,
) -> None:
    """Two files and a count of 1: one shard judges both."""
    changing(gated, "a/a.go", "a/more.go")
    dry(gated, "a", 2)
    dry(gated, "more", 1)
    _, said = listing_files(gated, 1)
    assert (said["count"], said["shards"], said["of"]) == ("2", "[1]", "1")


def test_a_file_with_a_record_and_no_mutant_is_listed(gated: Planted) -> None:
    """The record is stale, which only a runner says."""
    gated.write("b/b.go", f"{B_GO}{ABOVE.replace(IF_LINE, '')}\n")
    gated.git("commit", "-q", "-m", "a record")
    got, said = listing_files(gated)
    assert got.returncode == 0, got.stderr
    assert said["files"] == '["b/b.go"]'
    assert said["of"] == "1"


def test_a_malformed_record_is_red_in_the_listing(gated: Planted) -> None:
    """In a test file gomu never mutates, so no runner would be given it."""
    gated.write("a/a_test.go", "package a\n//mutants:equivalent x 1 a b why\n")
    gated.git("commit", "-q", "-m", "change")
    got, said = listing_files(gated)
    assert got.returncode == 1
    assert got.stderr == (
        f"{GATED}: a/a_test.go:2: //mutants:equivalent is in no mutated file\n"
    )
    assert said == {}


def test_a_pattern_is_red_in_the_listing(gated: Planted) -> None:
    """A pattern would hide the file from the dry run."""
    changing(gated, "a/a.go")
    gated.adopt("a/a.go\n")
    got, said = listing_files(gated)
    assert got.returncode == 1
    assert got.stderr.startswith(f"{GATED}: pattern in .gomuignore:1: a/a.go\n")
    assert said == {}
    assert gated.calls("gomu ") == []


# What gomu v0.3.0 prints of a file it cannot parse, of one it takes for no
# source of its own, and of one that is not there (recorded, #3176).
UNPARSED = (
    "Dry run: analyzing 1 file(s) (no mutations will be executed)\n\n"
    "../tree/a/a.go (error: failed to parse file: 3:11: expected ')')\n\n"
    "Total: 0 mutant(s) across 0 file(s)\n"
)
NO_FILES = "Dry run: no files to analyze\n"
COUNTED = "\nTotal: 2 mutant(s) across 1 file(s)\n"


@pytest.mark.parametrize(
    ("said", "status"),
    [(UNPARSED, 0), (NO_FILES, 0), (COUNTED, 1)],
    ids=["error-line", "no-count", "exit-1"],
)
def test_a_dry_run_that_failed_is_red_by_its_file(
    gated: Planted, said: str, status: int
) -> None:
    """Never read as a file with no mutant; the rest are still asked."""
    changing(gated, "a/a.go", "a/more.go")
    (gated.reports / "a.dry").write_text(said)
    (gated.reports / "more.dry").write_text(said)
    gated.env["PLANT_DRY_STATUS"] = str(status)
    got, out = listing_files(gated)
    assert got.returncode == 1
    shown = "".join(f"  {line}\n" for line in said.splitlines())
    assert got.stderr == "".join(
        f"{GATED}: not listed: a/{file}: gomu's dry run (exit {status}) says:\n{shown}"
        for file in ("a.go", "more.go")
    )
    assert out == {}


@pytest.mark.parametrize(
    ("path", "want"),
    [("a/a.go", 3), ("README.md", 0), (".gomuignore", 0)],
    ids=["go", "another-file", "adoption"],
)
def test_the_runners_a_change_needs(gated: Planted, path: str, want: int) -> None:
    """The count where a Go file changed, else none (#3059)."""
    changing(gated, path)
    gated.monkeypatch.chdir(gated.tree)
    assert mutants_go.runners("refs/remotes/origin/main", 3) == want


def test_a_tree_without_go_mutation_needs_no_runner(gated: Planted) -> None:
    """Not adopted: none, whatever the change touches."""
    changing(gated, "a/a.go")
    gated.git("rm", "-q", ".gomuignore")
    gated.monkeypatch.chdir(gated.tree)
    assert mutants_go.runners("refs/remotes/origin/main", 3) == 0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in a clock that moves 1.5 s each time the leg reads it."""
    ticks = itertools.count(100, 1.5)
    own = SimpleNamespace(monotonic=ticks.__next__, sleep=time.sleep)
    monkeypatch.setattr(mutants_go, "time", own)


@pytest.mark.usefixtures("clock")
def test_the_log_says_where_the_shard_is(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The baseline, each file's start and end, then the verdict (#3165).

    Each line is flushed as it is written, and a file's counts are its
    report's, by status, results alike among them.
    """
    planted.adopt()
    planted.errors["a", 9] = COMPILE_ERROR
    planted.report(
        "a",
        ("KILLED", 4, "arithmetic"),
        ("KILLED", 4, "arithmetic"),
        ("TIMED_OUT", 8, "conditional"),
        ("SURVIVED", 8, "boundary_value"),
        ("NOT_VIABLE", 9, "return"),
    )
    planted.report("b", ("KILLED", 4, "arithmetic"))
    out = flushed()
    got = planted.run_leg()
    assert got.returncode == 1
    lines = [
        measuring(),
        f"{LABEL}: measured 2 package(s) in 1.5 s\n",
        f"{LABEL}: a/a.go (1 of 2): started, each mutant limited to 30 s\n",
        (
            f"{LABEL}: a/a.go (1 of 2): ended in 1.5 s: 2 killed, 1 not viable,"
            " 1 survived, 1 timed out\n"
        ),
        f"{LABEL}: b/b.go (2 of 2): started, each mutant limited to 493 s\n",
        f"{LABEL}: b/b.go (2 of 2): ended in 1.5 s: 1 killed\n",
        f"{LABEL}: survived: a/a.go:8:9 boundary_value < -> <=\n",
        (
            f"{LABEL}: 5 mutants, 3 killed, 1 survived, 0 not covered,"
            " 1 not viable, 0 excluded\n"
        ),
        f"{LABEL}: timed out: a/a.go:8:9 conditional < -> <=\n",
        limits_line(timed_out=1),
    ]
    # What ended at a limit is said as the leg ends, so nothing waits on it.
    assert out.at == list(itertools.accumulate(lines[:-2]))
    assert out.getvalue() == "".join(lines)


@pytest.mark.usefixtures("clock")
@pytest.mark.parametrize(
    ("status", "report", "why"),
    [
        ("2", '{"results": []}', "gomu exited 2"),
        ("0", "", "gomu wrote no report"),
        ("0", "[]", "the report is not an object"),
        ("0", "{}", "no mutants"),
    ],
    ids=["failed", "no-report", "unreadable", "none"],
)
def test_a_file_with_no_counts_ends_with_a_line_that_says_why(
    planted: Planted, status: str, report: str, why: str
) -> None:
    """A run that failed, one that left nothing to read, and an empty one."""
    planted.adopt()
    planted.env |= {"MUTANTS_SHARD": "1/2", "PLANT_GOMU_STATUS": status}
    (planted.reports / "a.json").write_text(report)
    assert planted.run_leg().progress == (
        f"{LABEL}: measured 1 package(s) in 1.5 s\n"
        f"{LABEL}: a/a.go (1 of 1): started, each mutant limited to 30 s\n"
        f"{LABEL}: a/a.go (1 of 1): ended in 1.5 s: {why}\n"
    )


def shell_tools(tree: sessions.Tree, body: str) -> go_toolchain.Toolchain:
    """Plant a shell that leaves processes behind as go and as gomu.

    Returns:
        The toolchain that names it.

    """
    tool = tree.tool(body)
    return go_toolchain.Toolchain(tool, tool, tree.env)


@pytest.fixture
def left_by(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> sessions.Tree:
    """Start the tools bare, so what is left is theirs alone.

    Returns:
        The row's Tree.

    """
    # The leg takes the function by name, and asks `started` for its session.
    sessions.bare(monkeypatch)
    return session_tree


def test_nothing_gomu_started_outlives_it(left_by: sessions.Tree) -> None:
    """Gomu returned: the two sleeps it left are ended, and its status kept."""
    tools = shell_tools(left_by, f"{sessions.TWO_SLEEPS}exit 3\n")
    held = mutants_go.Held(1, 1, left_by.folder)
    done = mutants_go.mutate(tools, left_by.folder, "a.go", held)
    assert done == (3, "started\n")
    assert left_by.left() == []


def test_nothing_the_baseline_started_outlives_it(left_by: sessions.Tree) -> None:
    """The baseline `go test` is started and ended the same way."""
    # What the baseline run leaves beside its output.
    (left_by.folder / "cover.out").write_text("mode: set\n")
    tools = shell_tools(left_by, sessions.TWO_SLEEPS)
    where = left_by.folder
    mutants_go.baseline(tools, where, where, ["./..."], where)
    assert left_by.left() == []


@pytest.mark.usefixtures("clock", "outer_stops")
def test_a_leg_stopped_in_a_file_has_said_which(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The file's start line is out before its run, so a stop leaves it (#3165)."""
    planted.adopt()
    planted.env["PLANT_GOMU_STOPS"] = "1"
    out = flushed()
    with pytest.raises(SystemExit) as ended:
        planted.run_leg()
    assert ended.value.code == 143
    assert out.at[-1] == (
        measuring() + f"{LABEL}: measured 2 package(s) in 1.5 s\n"
        f"{LABEL}: a/a.go (1 of 2): started, each mutant limited to 30 s\n"
    )
