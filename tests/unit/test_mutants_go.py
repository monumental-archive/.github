"""Table tests for the Go mutation leg, belt/mutants_go.py (#1356, #3237).

The leg runs in process, in a planted git tree whose files and the comments
that record a mutant are real tracked files, with `go` and `gomu` as stubs.

THE REPORTS ARE THE PINNED gomu'S OWN (tests/testdata/gomu, SOURCE.md): a
weekly run of one module unsplit and in three parts, and the gate's command on
a second commit. No row runs gomu: the
canon has no Go (#3237). A row about one field plants a report of the same
shape, with the one mutant it is about.

`go` answers `env GOROOT` with the planted GOROOT and `list` with the
planted package table; for `list` it logs the `go` its PATH finds and the
directory it runs from. The planted GOROOT holds the real `go`; a second
`go`, standing in for mise's shim, is first on PATH, so the row that asserts
which `go` gomu saw is red if the leg stops putting the real toolchain
first.

`gomu` logs its arguments, its working directory and the `go` it resolves,
says what the row planted, copies the planted report into its working
directory as `mutation-report.json` and writes `.gomu/` there, as the real
one does at a module's root.

A tool is started through systemd-run and `belt limited --scope` (#3211), as
a child: the rows stand in a systemd-run that becomes its command, and a tree
for the belt's whose `__main__.py` notes its arguments and becomes the
program, with no limit. The real ones are tests/repo/test_limited.py's.

The row on how gomu is ended (#3143) plants a shell in its place that leaves
real processes behind (tests/support/sessions.py); what a session does is
tests/unit/test_session.py's.

GIT ENVIRONMENT IS SCRUBBED (#857): git exports GIT_DIR to hooks run in
a linked worktree, and a fixture that inherited it would write into the
caller's index when this suite runs from the pre-push hook.
"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, findings, go_toolchain, launcher, limits, mutants_go
from belt.mutation_tools import GOMU
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip
from tests.support import sessions, standins, trees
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


LABEL = "audit:mutants: go"
MODULE = "example.com/p"
# The CPUs the planted machine has, so the mutants judged at once.
CPUS = 4
FORM = (
    "//mutants:<equivalent|unreachable> <type> <column> <original> <written> <reason>"
)
RED = (
    "red — delete code a survivor proves redundant, kill each survivor with an"
    " assertion, add a test for each line no test runs, or record at its site a"
    " mutant no input can tell (equivalent) or no test can reach (unreachable):"
    f" {FORM}\n"
)
RED_TAIL = f"{LABEL}: {RED}"
RECORDED = Path(__file__).parents[1] / "testdata" / "gomu"

# The recorded module's `a/a.go`, and the second commit's (SOURCE.md): `Pick`
# is all that differs.
SAME_IN_BOTH = """\
// Package a holds a function for each thing gomu says of a mutant.
package a

import (
\t"errors"
\t"strings"
)

// Greater gives the greater of two numbers.
func Greater(x, y int) int {
\t//mutants:equivalent conditional_binary 5 < <= equal numbers are one answer
\tif x < y {
\t\treturn y
\t}
\treturn x
}

// Count adds the numbers below n.
func Count(n int) int {
\ttotal := 0
\tfor i := range n {
\t\ttotal += i
\t}
\tfor total > 9 {
\t\ttotal -= 9
\t}
\treturn total
}

// Often says one thing four times.
func Often(x bool) bool {
\t//mutants:equivalent logical_binary 9 && left\\soperand x is x
\t//mutants:equivalent logical_binary 9 && right\\soperand all four are x
\t//mutants:equivalent logical_binary 9 && right\\soperand the first three are x
\t//mutants:equivalent logical_binary 9 && == the first three are x, or nothing holds
\t//mutants:equivalent logical_binary 9 && == the first two are x, or nothing holds
\treturn x && x && x && x
}

// Write writes a word to a builder, which cannot fail.
func Write(b *strings.Builder, word string) int {
\t//mutants:unreachable empty_block 47 {...} {} a builder never fails a write
\tif _, err := b.WriteString(word); err != nil {
\t\tlost := len(word) + 1
\t\treturn lost * 2
\t}
\treturn 0
}

// Each calls f, and cannot fail.
func Each(f func()) error {
\tf()
\treturn nil
}

// Calls counts how often Each calls.
func Calls() (int, error) {
\tn := 0
\t//mutants:unreachable branch_condition 2 err\\s!=\\snil false Each returns nil
\tif err := Each(func() { n++ }); err != nil {
\t\treturn n - 1, errors.Join(err, err)
\t}
\treturn n, nil
}

"""
SOURCE = f"""{SAME_IN_BOTH}// Pick gives x, and 3 at most.
func Pick(x int) int {{
\t//mutants:equivalent conditional_binary 5 > >= 3 is 3
\tif x > 3 {{
\t\treturn 3
\t}}
\treturn x
}}
"""
CHANGED_SOURCE = f"""{SAME_IN_BOTH}// Pick gives x, from 0 to 3, and a zero beside it.
func Pick(x int) (held [1 + 1]int) {{
\tfor x > 3 {{
\t\tx--
\t}}
\tif x < 0 {{
\t\tx = 0
\t}}
\theld[0] = x
\treturn held
}}
"""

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
printf 'git %s\\n' "${GIT_DIR-unset} ${GIT_INDEX_FILE-unset}" >> "${PLANT_LOG}"
[[ ! -f ${PLANT_SAID} ]] || cat "${PLANT_SAID}" >&2
[[ ! -f ${PLANT_REPORT} ]] || cp "${PLANT_REPORT}" mutation-report.json
mkdir -p .gomu
echo '{}' > .gomu/results.json
[[ -z ${PLANT_GOMU_STOPS:-} ]] || { kill -TERM "${PPID}"; exec sleep 600; }
exit "${PLANT_GOMU_STATUS:-0}"
"""
MISE_STUB = """#!/usr/bin/env bash
case "$*" in
  "which go") command -v go ;;
  "which gomu") printf '%s\\n' "${PLANT_REAL_GOMU}" ;;
  "install "*) ;;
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
IF_LINE = "\tif x < 0 {"
ABOVE = f"\t//mutants:equivalent conditional 5 < <= zero is either\n{IF_LINE}"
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


def summary_line(
    counts: tuple[int, int, int, int, int, int], *, label: str = LABEL
) -> str:
    """Spell the verdict's last line.

    `counts` is mutants, killed, survived, not covered, not viable,
    excluded.

    Returns:
        The line, newline included.

    """
    total, killed, survived, uncovered, viable, excluded = counts
    return (
        f"{label}: {total} mutants, {killed} killed, {survived} survived,"
        f" {uncovered} not covered, {viable} not viable, {excluded} excluded\n"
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
with open(os.environ["PLANT_LOG"], "a") as log:
    print(*sys.argv[1:], file=log)
os.execv(sys.argv[3], sys.argv[3:])
"""


class Row(NamedTuple):
    """One mutant of a planted report: its status, its place and its change."""

    status: str
    line: int
    kind: str = "conditional"
    column: int = 5
    original: str = "<"
    mutated: str = "<="
    path: str = "a/a.go"
    span: tuple[int, int] = (1, 2)
    error: str = ""
    output: str = ""


KILLED = Row("KILLED", 4, "arithmetic")


@dataclass(frozen=True)
class Ran:
    """One run of the leg: its status and what it printed."""

    returncode: int
    stdout: str
    stderr: str


@pytest.fixture
def stubs(tmp_path: Path, store: standins.Store) -> Path:
    """Plant the stand-ins: a row's own answers are in its environment.

    Returns:
        The directory of `goroot/bin`, `shims`, `mise` and the belt's `belt`.

    """
    folder = tmp_path / "stubs"
    for path, body in {
        "goroot/bin/go": REAL_GO_STUB,
        "shims/go": SHIM_GO_STUB,
        "shims/mise": standins.MISE,
        "shims/gomu": GOMU_STUB,
        "shims/systemd-run": SYSTEMD_STUB,
        "belt/__main__.py": BELT_STUB,
        "mise/mise": MISE_STUB,
    }.items():
        store.plant(folder / path, body)
    (folder / "mise" / "gomu").symlink_to(folder / "mise" / "mise")
    return folder


class Planted:
    """A planted module, a real GOROOT, a shim first on PATH, stub gomu."""

    def __init__(
        self,
        tmp_path: Path,
        stubs: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant the adopting module, the stubs and the default answers."""
        self.make_env = env
        self.monkeypatch = monkeypatch
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(os, "process_cpu_count", lambda: CPUS)
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        (self.tree / "a").mkdir(parents=True)
        (self.tree / "b").mkdir()
        self.root = self.tree.resolve()
        self.goroot = stubs / "goroot"
        self.shims = stubs / "shims"
        self.mise = stubs / "mise"
        # What gomu says, and the report it leaves.
        self.said = self.tmp / "said"
        self.planned = self.tmp / "report.json"
        self.kept = self.tmp / "deep" / "kept"
        self.log = self.tmp / "log"
        self.log.touch()
        monkeypatch.setattr(limits, "ROOT", stubs / "belt")
        self.listing = self.tmp / "list"
        self.listing.write_text(
            f"{MODULE}/a\t{self.root}/a\ta.go\n{MODULE}/b\t{self.root}/b\tb.go\n"
        )
        # What the row's environment adds to the suite's.
        self.env = {
            "PATH": f"{self.shims}{os.pathsep}{os.environ['PATH']}",
            "PLANT_GOROOT": str(self.goroot),
            "PLANT_LOG": str(self.log),
            "PLANT_LIST": str(self.listing),
            "PLANT_SAID": str(self.said),
            "PLANT_REPORT": str(self.planned),
        }
        # The commit a change starts from, once there is one.
        self.base = ""
        self.git("init", "-q")
        self.write("go.mod", f"module {MODULE}\n")
        self.write("mise.go.toml", "")
        self.write("a/a.go", A_GO)
        self.write("b/b.go", B_GO)
        self.write(".gomuignore", "# no patterns: records live at their sites\n")

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=clean_env(env=self.make_env), check=True
        )

    def write(self, name: str, text: str) -> None:
        """Write and track one file in the planted tree."""
        (self.tree / name).write_text(text)
        self.git("add", name)

    def commit(self, subject: str) -> None:
        """Commit what is tracked."""
        self.git("commit", "-q", "-m", subject)

    def above(self, *records: str, trailing: str = "") -> None:
        """Write records over a/a.go's `if`, and text after it."""
        lines = "".join(f"\t{record}\n" for record in records)
        self.write("a/a.go", A_GO.replace(IF_LINE, f"{lines}{IF_LINE}{trailing}"))

    def report(self, *rows: Row) -> None:
        """Plant gomu's report of one part: a `Row`'s fields per mutant."""
        self.planned.write_text(
            json.dumps({
                "totalMutants": len(rows),
                "results": [
                    {
                        "mutant": {
                            "filePath": row.path,
                            "line": row.line,
                            "column": row.column,
                            "type": row.kind,
                            "original": row.original,
                            "mutated": row.mutated,
                            "startOffset": row.span[0],
                            "endOffset": row.span[1],
                        },
                        "status": row.status,
                        # gomu leaves out each of the two that is empty.
                        **({"error": row.error} if row.error else {}),
                        **({"output": row.output} if row.output else {}),
                    }
                    for row in rows
                ],
            })
        )

    def recorded(self, name: str) -> None:
        """Plant a recorded report, and the source it was made of."""
        text = decoded.text_file(RECORDED / name)
        self.planned.write_text(text.replace("/probe", str(self.root)))
        self.write("a/a.go", SOURCE)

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
        return Ran(status, out, err)

    def calls(self, prefix: str) -> list[str]:
        """Read the stub log's lines that start with `prefix`.

        Returns:
            The matching lines.

        """
        lines = self.log.read_text().splitlines()
        return [line for line in lines if line.startswith(prefix)]

    def branch(self) -> None:
        """Make what is tracked the change's base."""
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        said = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=self.tree,
            env=clean_env(env=self.make_env),
            text=True,
        )
        self.base = said.strip()

    def since(self, got: Ran) -> str:
        """Take the line that names the change's base off what a run printed.

        Returns:
            The rest.

        """
        line = f"{GATED}: judging what changed since {self.base}\n"
        assert got.stdout.startswith(line)
        return got.stdout.removeprefix(line)

    def listed(self, runners: int = 4) -> tuple[Ran, dict[str, str]]:
        """Run `listing` as its job does.

        Returns:
            The run, and what it wrote to the step's output.

        """
        output = self.tmp / "output"
        output.touch()
        self.env["GITHUB_OUTPUT"] = str(output)
        got = self.run_leg("listing", str(runners))
        pairs = (line.split("=", 1) for line in output.read_text().splitlines())
        return got, dict(pairs)


@pytest.fixture
def planted(
    tmp_path: Path,
    stubs: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, stubs, env=env, monkeypatch=monkeypatch, capfd=capfd)


# --- adoption, and what takes a mutant out of the count ---


def test_no_gomuignore_skips_clean_by_name(planted: Planted) -> None:
    """Without the adoption file nothing runs."""
    planted.git("rm", "-qf", ".gomuignore")
    got = planted.run_leg()
    line = f"{LABEL}: no .gomuignore tracked, skipped\n"
    assert got == Ran(0, line, "")
    assert not planted.log.read_text()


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


@pytest.mark.parametrize(
    ("path", "text", "where"),
    [
        (".gomuignore", "# reason\nb/\n", "pattern in .gomuignore:2: b/"),
        ("a/.gomuignore", "a.go\n", "pattern in a/.gomuignore:1: a.go"),
        ("a/a.go", f"{A_GO}//gomu:ignore\n", "//gomu:ignore at a/a.go:13"),
        (
            "a/a_test.go",
            "package a\n\nvar x = 1 //gomu:ignore:branch why\n",
            "//gomu:ignore at a/a_test.go:3",
        ),
    ],
    ids=["root", "nested", "comment", "comment-of-a-mutator"],
)
def test_what_takes_a_mutant_out_of_the_count_is_red_by_name(
    planted: Planted, path: str, text: str, where: str
) -> None:
    """A pattern, or gomu's own comment, by its file and line; gomu never runs."""
    planted.write(path, text)
    got = planted.run_leg()
    assert got == Ran(
        1,
        "",
        f"{LABEL}: {where}\n"
        "  it takes mutants out of the run and the count, with no reason\n"
        f"  asked; record the mutant at its site instead: {FORM}\n",
    )
    assert planted.calls("gomu") == []


def test_every_line_that_leaves_mutants_out_is_named(planted: Planted) -> None:
    """The patterns, then the comments."""
    planted.write(".gomuignore", "b/\nc/\n")
    planted.write("a/a.go", "package a //gomu:ignore\n")
    got = planted.run_leg()
    assert [line for line in got.stderr.splitlines() if line.startswith(LABEL)] == [
        f"{LABEL}: pattern in .gomuignore:1: b/",
        f"{LABEL}: pattern in .gomuignore:2: c/",
        f"{LABEL}: //gomu:ignore at a/a.go:1",
    ]


def test_a_word_that_starts_as_gomus_comment_is_not_one(planted: Planted) -> None:
    """As gomu reads it; vendored code is not the tree's to answer for."""
    planted.write("a/a.go", f"{A_GO}//gomu:ignored is another word\n")
    planted.write("NOTES.md", "//gomu:ignore quoted in prose\n")
    (planted.tree / "vendor" / "v").mkdir(parents=True)
    planted.write("vendor/v/v.go", "package v //gomu:ignore\n")
    planted.report(KILLED)
    assert planted.run_leg() == Ran(0, summary_line((1, 1, 0, 0, 0, 0)), "")


# --- how gomu is run ---

WEEKLY = (
    "gomu run --incremental=false --fresh --shard {} --verify 20 --output json"
    " --fail-on-gate=false --workers {}"
)


def test_the_weekly_run_is_one_gomu_at_the_module_root(planted: Planted) -> None:
    """Every mutant, nothing after `--`, the real go first, in a bare scope."""
    planted.report(KILLED)
    got = planted.run_leg()
    assert got == Ran(0, summary_line((1, 1, 0, 0, 0, 0)), "")
    asked = WEEKLY.format("1/1", CPUS)
    assert planted.calls("gomu ") == [asked]
    assert planted.calls("limited") == [f"limited --scope {planted.shims}/{asked}"]
    assert planted.calls("cwd ") == [f"cwd {planted.root}"]
    go = f"{planted.goroot}/bin/go"
    assert planted.calls("sees ") == [f"sees {go}"]
    # What gives its tests the variables that name no repository (#3943).
    assert planted.calls("git ") == [f"git {' '.join(NO_REPOSITORY.values())}"]
    # The packages are asked of the same go, in the same place.
    assert planted.calls("go list") == [f"go list -f {mutants_go.LISTING} ./..."]
    assert planted.calls("list sees") == [f"list sees {go} from {planted.root}"]


def test_one_worker_on_a_developers_machine(planted: Planted) -> None:
    """Anywhere but Linux, and the log says so."""
    planted.monkeypatch.setattr(sys, "platform", "darwin")
    planted.report(KILLED)
    got = planted.run_leg()
    assert got.stdout == (
        f"{LABEL}: one mutant at a time on darwin: a developer's machine\n"
        + summary_line((1, 1, 0, 0, 0, 0))
    )
    assert planted.calls("gomu ") == [WEEKLY.format("1/1", 1)]


def test_an_uncounted_machine_has_one_worker(planted: Planted) -> None:
    """Python cannot always count the CPUs."""
    planted.monkeypatch.setattr(os, "process_cpu_count", lambda: None)
    planted.report(KILLED)
    assert planted.run_leg().returncode == 0
    assert planted.calls("gomu ") == [WEEKLY.format("1/1", 1)]


@pytest.mark.parametrize("had", [False, True], ids=["none", "stored-results"])
def test_what_gomu_writes_is_taken_away(planted: Planted, *, had: bool) -> None:
    """Its report, an older one too, and `.gomu/` unless it was the clone's."""
    store = planted.tree / ".gomu"
    if had:
        store.mkdir()
    (planted.tree / "mutation-report.json").write_text("an older run's")
    planted.report(KILLED)
    assert planted.run_leg().returncode == 0
    assert not (planted.tree / "mutation-report.json").exists()
    assert store.exists() is had


def test_an_older_report_is_not_this_runs(planted: Planted) -> None:
    """Gomu that writes none leaves none to read."""
    (planted.tree / "mutation-report.json").write_text('{"totalMutants": 0}')
    got = planted.run_leg()
    assert got == Ran(1, "", f"{LABEL}: gomu exited 0 and wrote no report\n")


def test_what_gomu_says_is_in_the_log_as_it_is_said(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """Flushed, so a shard that is cut off shows how far it came (#3165)."""
    planted.said.write_bytes(b"gomu: testing 1 mutants\nhalf a\rline \xe9")
    planted.report(KILLED)
    out = flushed()
    assert planted.run_leg().returncode == 0
    said = "gomu: testing 1 mutants\nhalf a\\rline \\xe9\n"
    assert out.getvalue() == said + summary_line((1, 1, 0, 0, 0, 0))
    assert said in out.at


def test_a_line_of_the_legs_own_is_flushed_as_it_is_said(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Out before the finding or the gomu output that follows it."""
    out = flushed()
    mutants_go.say("a line")
    assert out.at == [f"{LABEL}: a line\n"]


@pytest.mark.usefixtures("outer_stops")
def test_a_leg_that_is_stopped_leaves_no_file_of_gomus(planted: Planted) -> None:
    """The stop's own status, and the tree as it was."""
    planted.env["PLANT_GOMU_STOPS"] = "1"
    planted.report(KILLED)
    with pytest.raises(SystemExit) as ended:
        planted.run_leg()
    assert ended.value.code == 143
    assert not (planted.tree / "mutation-report.json").exists()
    assert not (planted.tree / ".gomu").exists()


def test_nothing_gomu_started_outlives_it(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Gomu returned: the two sleeps it left are ended, and its status kept."""
    sessions.bare(monkeypatch)
    tool = session_tree.tool(f"{sessions.TWO_SLEEPS}exit 3\n")
    tools = go_toolchain.Toolchain(tool, tool, session_tree.env)
    with pytest.raises(go_toolchain.GoRefusedError) as refused:
        mutants_go.gomu(tools, ["run"])
    assert str(refused.value) == "gomu exited 3; the end of its output:"
    assert refused.value.detail == ("started",)
    assert capfd.readouterr().out == "started\n"
    assert session_tree.left() == []


def test_gomu_is_waited_for_to_its_end(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is looked at every tick, and ended by nothing but itself."""
    sessions.bare(monkeypatch)
    tool = session_tree.tool("echo first\nsleep 0.5\necho last\n")
    tools = go_toolchain.Toolchain(tool, tool, session_tree.env)
    assert mutants_go.gomu(tools, ["run"]) == "first\nlast\n"


def test_a_line_gomu_writes_in_two_is_one_line_of_the_log(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its first half is read alone, and waits for the rest (#3700)."""
    sessions.bare(monkeypatch)
    tool = session_tree.tool("printf 'one '\nsleep 0.5\necho line\n")
    tools = go_toolchain.Toolchain(tool, tool, session_tree.env)
    assert mutants_go.gomu(tools, ["run"]) == "one line\n"
    assert capfd.readouterr().out == "one line\n"


def test_a_lone_carriage_return_of_gomus_is_in_its_line(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """In the log and in what is read, beside a byte that is no text (#3679)."""
    sessions.bare(monkeypatch)
    tool = session_tree.tool("printf 'a\\rb \\377\\n'\n")
    tools = go_toolchain.Toolchain(tool, tool, session_tree.env)
    assert mutants_go.gomu(tools, ["run"]) == "a\rb \\xff\n"
    assert capfd.readouterr().out == "a\\rb \\xff\n"


def test_a_gomu_that_could_not_tell_is_red_with_its_output(planted: Planted) -> None:
    """Its exit 2: the last 40 lines, whatever report it left."""
    planted.said.write_bytes(b"\n".join(b"line %d \xe9" % n for n in range(50)))
    planted.env["PLANT_GOMU_STATUS"] = "2"
    planted.report(KILLED)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: gomu exited 2; the end of its output:\n"
        + "".join(f"  line {n} \\xe9\n" for n in range(10, 50))
    )


# What gomu's source spells where its engines differ (pkg execution, run.go).
DISAGREE = (
    "schemata and overlay disagree on /r/a/a.go:4:9 (Replace + with -):"
    " schemata SURVIVED, overlay KILLED; using the overlay's result"
)


@pytest.mark.parametrize("keeps", [False, True], ids=["whole", "shard"])
def test_a_verdict_gomus_engines_differ_on_is_red(
    planted: Planted, *, keeps: bool
) -> None:
    """Each by gomu's words, in the shard that ran it; its report is kept."""
    if keeps:
        planted.env |= {
            "MUTANTS_SHARD": "2/3",
            "MUTANTS_SUMMARY_DIR": str(planted.kept),
        }
    planted.said.write_text(
        f"Warning: {DISAGREE}\nVerified 20 mutant(s): 2 disagreed\n"
        f"2026/12/25 21:41:48 Warning: {DISAGREE}\n"
    )
    planted.report(KILLED)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == f"{LABEL}: gomu's {DISAGREE}\n" * 2
    # The leg's own status, as `belt mutants` reads it.
    assert mutants_go.main([]) == 1
    assert (planted.kept / "mutation-report.json").exists() is keeps


# What gomu said in stele's weekly shard 2, 2026-12-26 (job 160360510049).
TIMED_OUT_ONCE = (
    "schemata and overlay disagree on"
    " /home/runner/work/stele/stele/internal/gitrepo/ledger.go:122:20"
    " (Remove all statements in block): schemata TIMED_OUT, overlay KILLED;"
    " using the overlay's result"
)


@pytest.mark.parametrize(
    "words",
    [
        TIMED_OUT_ONCE,
        DISAGREE.replace("overlay KILLED", "overlay NOT_COVERED"),
    ],
    ids=["killed-and-timed-out", "not-covered-and-survived"],
)
def test_engines_that_differ_within_one_verdict_are_not_red(
    planted: Planted, words: str
) -> None:
    """No verdict moves, so it is said in the log and is no finding (#3262)."""
    warning = f"Warning: {words}\n"
    planted.said.write_text(warning)
    planted.report(KILLED)
    assert planted.run_leg() == Ran(
        0,
        f"{warning}{LABEL}: gomu's {words} — the same verdict by both engines\n"
        + summary_line((1, 1, 0, 0, 0, 0)),
        "",
    )


@pytest.mark.parametrize(
    "words",
    [
        "schemata and overlay disagree on /r/a/a.go:4:9",
        TIMED_OUT_ONCE.replace(" TIMED_OUT,", " ,"),
        TIMED_OUT_ONCE.replace(" KILLED;", " ;"),
    ],
    ids=["neither", "no-first", "no-second"],
)
def test_a_warning_whose_statuses_cannot_be_read_is_red(
    planted: Planted, words: str
) -> None:
    """By gomu's words, with no word that the verdict is the same."""
    planted.said.write_text(f"Warning: {words}\n")
    planted.report(KILLED)
    assert planted.run_leg() == Ran(
        1,
        f"Warning: {words}\n" + summary_line((1, 1, 0, 0, 0, 0)),
        f"{LABEL}: gomu's {words}\n",
    )


@pytest.mark.parametrize(
    ("status", "want"),
    [
        ("KILLED", "killed"),
        ("TIMED_OUT", "killed"),
        ("SURVIVED", "survived"),
        ("NOT_COVERED", "survived"),
        ("NOT_VIABLE", "NOT_VIABLE"),
    ],
)
def test_one_function_names_the_verdict_of_every_status(status: str, want: str) -> None:
    """Killed, survived, or the status itself where it is neither."""
    assert mutants_go.judged(status) == want


# --- the toolchain ---


def test_a_mise_shim_is_resolved_to_the_binary(planted: Planted) -> None:
    """The binary runs, not the shim, so its go children see real go."""
    planted.report(KILLED)
    planted.env["PATH"] = f"{planted.mise}{os.pathsep}{planted.env['PATH']}"
    planted.env["PLANT_REAL_GOMU"] = f"{planted.shims}/gomu"
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert len(planted.calls("gomu run")) == 1


def test_a_gomu_built_with_an_older_go_is_refused(planted: Planted) -> None:
    """The v0.3.0 release binary (Go 1.24.13) under Go 1.27 is red."""
    planted.report(KILLED)
    planted.env["PLANT_GOMU_GO"] = "go1.24.13"
    got = planted.run_leg()
    assert got.returncode == 1
    assert not got.stdout
    assert got.stderr == (
        f"{LABEL}: {planted.shims}/gomu was built with go1.24.13, older than the"
        " go1.27.4 it runs under —\n"
        "  rebuild it with the repository's go:\n"
        "    MISE_ENV=go mise install --force"
        " go:github.com/sivchari/gomu/cmd/gomu\n"
    )
    assert planted.calls("gomu") == []


def test_a_gomu_built_with_the_same_go_runs(planted: Planted) -> None:
    """Equal build and toolchain versions pass the check."""
    planted.report(KILLED)
    planted.env |= {"PLANT_GOMU_GO": "go1.27.4", "PLANT_GO": "go1.27.4"}
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr


def test_a_long_build_report_is_read_to_the_end(planted: Planted) -> None:
    """A `version -m -json` past a pipe buffer cannot kill the leg (#1637).

    A reader that stopped at the first line closed the pipe on a go
    still writing its dependency list, and pipefail turned the
    SIGPIPE into a silent 141; the object is read whole.
    """
    planted.report(KILLED)
    planted.env["PLANT_GOMU_TAIL"] = "200000"
    got = planted.run_leg()
    assert got.returncode == 0, got.stderr
    assert not got.stderr
    assert len(planted.calls("gomu run")) == 1


def test_a_failing_go_list_is_red(planted: Planted) -> None:
    """A tree go cannot list is named, go's own words above."""
    planted.report(KILLED)
    planted.env["PLANT_LIST_STATUS"] = "1"
    got = planted.run_leg()
    assert got.returncode == 1
    assert not got.stdout
    assert got.stderr == f"{LABEL}: go list exited 1\n"


def test_a_line_that_is_no_package_is_red(planted: Planted) -> None:
    """A path and no directory: go's line in the refusal (#3660)."""
    planted.report(KILLED)
    planted.listing.write_text(f"{MODULE}\n")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == f"{LABEL}: go list named no directory: {MODULE}\n"


def test_a_file_no_path_can_hold_is_red(planted: Planted) -> None:
    """A NUL in a name go lists (#3685)."""
    planted.report(KILLED)
    planted.listing.write_text(f"{MODULE}/a\t{planted.root}/a\ta\0.go\n")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == "audit:mutants: a file go list names is not a path\n"


def isolated(planted: Planted, *names: str) -> str:
    """Make a PATH holding only mise and the named stubs from the shims.

    Returns:
        The directory, as a PATH.

    """
    alone = planted.tmp / "alone"
    path = support.git_only(alone)
    for name in ("mise", *names):
        (alone / name).symlink_to(planted.shims / name)
    return path


def test_a_missing_go_is_red_by_name(planted: Planted) -> None:
    """Adopted with no go pinned: refused, naming it."""
    planted.env["PATH"] = isolated(planted, "gomu")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == standins.refused("audit:mutants", "go")


def test_a_missing_gomu_is_red_with_its_install(planted: Planted) -> None:
    """Gomu is lazy: one no install brings is named, with that install."""
    planted.env["PATH"] = isolated(planted, "go")
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: gomu missing — the belt pins it lazy; install it by name:\n"
        "    MISE_ENV=go mise install go:github.com/sivchari/gomu/cmd/gomu\n"
    )


def test_a_mise_shim_naming_no_binary_is_red(planted: Planted) -> None:
    """`mise which gomu` printing nothing after a start leaves none to run."""
    planted.env["PATH"] = f"{planted.mise}{os.pathsep}{planted.env['PATH']}"
    planted.env["PLANT_REAL_GOMU"] = ""
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        "mise ERROR shim refused: version\n"
        f"{LABEL}: gomu missing — the belt pins it lazy; install it by name:\n"
        "    MISE_ENV=go mise install go:github.com/sivchari/gomu/cmd/gomu\n"
    )


def test_a_go_outside_the_goroot_is_refused(planted: Planted) -> None:
    """With no go in GOROOT/bin, the shim would answer: red, both named."""
    planted.goroot = planted.tmp / "goroot"
    planted.env["PLANT_GOROOT"] = str(planted.goroot)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: go resolves to {planted.shims}/go, not {planted.goroot}/bin/go\n"
    )


def test_an_unreadable_gomu_build_is_refused_by_name(planted: Planted) -> None:
    """A `GoVersion` that is no Go release is no build information."""
    # A blank, not an empty value: the stub defaults an empty one.
    planted.env["PLANT_GOMU_GO"] = " "
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: {planted.shims}/gomu carries no Go build information —\n"
        "  rebuild it with the repository's go:\n"
        "    MISE_ENV=go mise install --force"
        " go:github.com/sivchari/gomu/cmd/gomu\n"
    )


def test_the_packages_are_split_on_tabs_and_sorted(planted: Planted) -> None:
    """A directory may hold a space: only go's tab separates the fields."""
    planted.listing.write_text(
        f"{MODULE}/b\t/r/b c\tb.go\tc.go\n{MODULE}/a\t/r/a\ta.go\n"
    )
    env = planted.make_env(**planted.env)
    tools = go_toolchain.Toolchain(f"{planted.goroot}/bin/go", "", env)
    assert mutants_go.listing(tools) == [
        mutants_go.Package(f"{MODULE}/a", "/r/a", ("a.go",)),
        mutants_go.Package(f"{MODULE}/b", "/r/b c", ("b.go", "c.go")),
    ]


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


def test_a_path_is_spelled_from_the_root() -> None:
    """A file below the root loses the root; the root itself is ""."""
    assert mutants_go.relative("/r/a/a.go", "/r") == "a/a.go"
    assert mutants_go.relative("/r", "/r") == ""


# --- one mutant's class ---


NOT_BUILT = "Compilation failed: /r/a/a.go:9:9: missing return"
NO_TESTS = "failed to build the tests: exit status 1"
UNBUILT = (
    "# example.com/p/a [example.com/p/a.test]\n"
    "./a_test.go:5:24: index 1 is out of bounds (>= 1)\n[build failed]\n"
)


def test_a_survivor_and_a_mutant_no_test_runs_are_red(planted: Planted) -> None:
    """Each by its file, line and change; what ended at a limit is killed."""
    planted.report(
        KILLED,
        Row("TIMED_OUT", 4, "arithmetic", error="The mutated code ran in a loop"),
        Row("SURVIVED", 8),
        Row("NOT_COVERED", 9, "return", 3, "-1", "0"),
        Row("NOT_VIABLE", 11, "return", error=NOT_BUILT),
    )
    got = planted.run_leg()
    assert got == Ran(
        1,
        f"{LABEL}: timed out: a/a.go:4:5 arithmetic < -> <=\n"
        f"{LABEL}: survived: a/a.go:8:5 conditional < -> <=\n"
        f"{LABEL}: not covered: a/a.go:9:3 return -1 -> 0\n"
        + summary_line((5, 2, 1, 1, 1, 0)),
        RED_TAIL,
    )
    # The leg's own status: `belt mutants` reads it in process.
    assert mutants_go.main([]) == 1


@pytest.mark.parametrize(
    ("row", "why"),
    [
        (Row("ERROR", 4), "no error given"),
        (Row("ERROR", 4, error="exit status 1\nmore"), "exit status 1"),
        (
            Row("ERROR", 4, error="exit status 1", output=UNBUILT),
            "exit status 1: ./a_test.go:5:24: index 1 is out of bounds (>= 1)",
        ),
        (
            Row("ERROR", 4, error=f"mise: {NO_TESTS}", output=UNBUILT),
            (f"mise: {NO_TESTS}: ./a_test.go:5:24: index 1 is out of bounds (>= 1)"),
        ),
        (Row("ERROR", 4, error=NO_TESTS, output="signal: killed\n"), NO_TESTS),
        (Row("PENDING", 4, error=NO_TESTS), NO_TESTS),
        (Row("ERROR", 4, error=NOT_BUILT), NOT_BUILT),
        (
            Row("NOT_VIABLE", 4, error="Compilation failed: mise ERROR"),
            "Compilation failed: mise ERROR",
        ),
        (Row("PENDING", 4), "no error given"),
    ],
    ids=[
        "bare",
        "said",
        "another-error",
        "not-its-start",
        "no-compiler",
        "another-status",
        "compiler-in-the-error",
        "not-the-compiler",
        "unknown",
    ],
)
def test_a_result_that_judged_nothing_is_red_and_says_why(
    planted: Planted, row: Row, why: str
) -> None:
    """Gomu's first line, then the compiler's; its status is the first word."""
    planted.report(row)
    got = planted.run_leg()
    assert got == Ran(
        1,
        summary_line((1, 0, 0, 0, 0, 0)),
        f"{LABEL}: not judged: {row.status}: a/a.go:4:5 conditional < -> <= — {why}\n"
        + RED_TAIL,
    )


PLACED = {
    "filePath": "a/a.go",
    "line": 1,
    "column": 1,
    "type": "t",
    "original": "o",
    "mutated": "m",
    "startOffset": 1,
    "endOffset": 2,
}


def one(mutant: object, **result: object) -> str:
    """Spell a report of one result.

    Returns:
        Its JSON.

    """
    return json.dumps({"totalMutants": 1, "results": [{"mutant": mutant, **result}]})


@pytest.mark.parametrize(
    ("report", "why"),
    [
        ("nope", "Expecting value: line 1 column 1 (char 0)"),
        ("[]", "the report is not an object"),
        ('{"totalMutants": 0, "results": {}}', "results is not a list"),
        ('{"results": []}', "totalMutants is not an integer"),
        ('{"totalMutants": 2}', "gomu counted 2 mutants and reported 0"),
        ('{"totalMutants": 1, "results": [1]}', "results[0] is not an object"),
        (one(None), "results[0].mutant is not an object"),
        (one({}), "results[0].mutant.filePath is not a string"),
        (one({"filePath": "a"}), "results[0].mutant.line is not an integer"),
        (one(PLACED), "results[0].status is not a string"),
        (one(PLACED, status="KILLED", error=1), "results[0].error is not a string"),
        (one(PLACED, status="KILLED", output=1), "results[0].output is not a string"),
    ],
)
def test_a_report_of_another_shape_is_refused(
    planted: Planted, report: str, why: str
) -> None:
    """By the field, never read as a run with no survivor."""
    planted.planned.write_text(report)
    got = planted.run_leg()
    assert got == Ran(1, "", f"{LABEL}: gomu's report does not read: {why}\n")


@pytest.mark.parametrize("said", ["", "No files to mutate\n"], ids=["report", "none"])
def test_a_weekly_run_of_no_mutant_is_red(planted: Planted, said: str) -> None:
    """An empty report, or gomu's word that no file is there."""
    planted.said.write_text(said)
    if not said:
        planted.planned.write_text('{"totalMutants": 0, "results": null}')
    got = planted.run_leg()
    assert got == Ran(
        1,
        said + summary_line((0, 0, 0, 0, 0, 0)),
        f"{LABEL}: not judged: gomu made no mutant of the whole tree\n" + RED_TAIL,
    )


# --- records ---

SURVIVED = Row("SURVIVED", 9)
UNRUN = SURVIVED._replace(status="NOT_COVERED")
SAME = "//mutants:equivalent conditional 5 < <= zero is either"
NEVER = "//mutants:unreachable conditional 5 < <= nothing calls it"
AT = f"{LABEL}: a/a.go:8:"
STALE = "is stale: nothing survives at line 9 — delete it"


@pytest.mark.parametrize(
    ("record", "row"), [(SAME, SURVIVED), (NEVER, UNRUN)], ids=["same", "never"]
)
def test_a_record_above_the_line_explains_its_mutant_and_is_counted(
    planted: Planted, record: str, row: Row
) -> None:
    """Each mark, the status it takes."""
    planted.above(record)
    planted.report(KILLED, row)
    assert planted.run_leg() == Ran(0, summary_line((2, 1, 0, 0, 0, 1)), "")


@pytest.mark.parametrize("inside", ["-", "\f", "\x85", "\u2028", "\r"])
def test_a_character_in_a_comment_moves_no_record(inside: str) -> None:
    """Go counts newlines alone, so the record's line is gomu's (#3566)."""
    source = (
        f"package p\n\n// a {inside} b\nfunc f(x, y int) bool {{\n"
        "\t//mutants:equivalent conditional_binary 11 < <= why\n"
        "\treturn x < y\n}\n"
    )
    records = mutants_go.records_in("a.go", decoded.load_text(source.encode()))
    mutant = mutants_go.Mutant("a.go", 6, 11, "conditional_binary", "<", "<=", 1, 2)
    verdict = mutants_go.classify([mutants_go.Result(mutant, "SURVIVED", "", "")])
    mutants_go.explain(mutants_go.sound(records, {"a.go"}), verdict, None)
    assert ([r.site for r in records], verdict.survived, verdict.red) == ([6], [], [])


def test_a_trailing_record_explains_its_own_line(planted: Planted) -> None:
    """Code before the comment: the record's site is its own line."""
    planted.above(trailing=f" {SAME}")
    planted.report(SURVIVED._replace(line=8))
    assert planted.run_leg() == Ran(0, summary_line((1, 0, 0, 0, 0, 1)), "")


def test_records_of_both_marks_stack_above_their_line(planted: Planted) -> None:
    """Three records, one line, its three mutants."""
    other = "//mutants:equivalent conditional 5 < != zero is either"
    planted.above(SAME, NEVER.replace("<=", ">"), other)
    planted.report(
        SURVIVED._replace(line=11),
        SURVIVED._replace(line=11, mutated="!="),
        UNRUN._replace(line=11, mutated=">"),
    )
    assert planted.run_leg() == Ran(0, summary_line((3, 0, 0, 0, 0, 3)), "")


OTHERS = "but what survives here is conditional 5 < !=, branch 2 x\\s<\\s0 \\0"


@pytest.mark.parametrize(
    ("record", "says", "excluded"),
    [
        ("", " names no mutator", 0),
        (" conditional", " conditional names no mutant: {}", 0),
        (" conditional 5 <", " conditional names no mutant: {}", 0),
        (" conditional 5 < <=", " conditional gives no reason", 0),
        (" return 5 < != why", f" return names return 5 < !=, {OTHERS}", 1),
        (
            " conditional 6 < != why",
            f" conditional names conditional 6 < !=, {OTHERS}",
            1,
        ),
        (
            " conditional 5 > != why",
            f" conditional names conditional 5 > !=, {OTHERS}",
            1,
        ),
        (
            " conditional 5 < <= why",
            f" conditional names conditional 5 < <=, {OTHERS}",
            1,
        ),
    ],
    ids=["bare", "type", "short", "reason", "kind", "column", "original", "written"],
)
def test_a_record_that_names_no_survivor_is_red_and_says_what_survived(
    planted: Planted, record: str, says: str, excluded: int
) -> None:
    """Each field tells; what survives is spelled as a record would be."""
    planted.above(f"//mutants:equivalent{record}")
    planted.report(
        SURVIVED._replace(mutated="!="),
        SURVIVED._replace(kind="branch", column=2, original="x < 0", mutated=""),
    )
    got = planted.run_leg()
    form = "write its column, what it replaced and what it wrote after its type"
    assert got.stderr == (
        f"{AT} //mutants:equivalent{says.replace('{}', form)}\n" + RED_TAIL
    )
    assert got.stdout.endswith(summary_line((2, 0, 2, 0, 0, excluded)))


def test_a_stale_record_is_red_in_the_weekly_run(planted: Planted) -> None:
    """Its mutant is killed now; the next record is read all the same."""
    planted.above(SAME)
    record = "//mutants:equivalent arithmetic 9 * + doubling"
    planted.write("b/b.go", B_GO.replace("x * 2", f"x * 2 {record}"))
    planted.report(SURVIVED._replace(status="KILLED"))
    got = planted.run_leg()
    assert got.stderr == (
        f"{AT} //mutants:equivalent conditional {STALE}\n"
        f"{LABEL}: b/b.go:4: //mutants:equivalent arithmetic is stale: nothing"
        " survives at line 4 — delete it\n" + RED_TAIL
    )


@pytest.mark.parametrize(
    ("record", "row", "says"),
    [
        (
            SAME,
            UNRUN,
            (
                "//mutants:equivalent conditional records a mutant no test runs —"
                " untested is not equivalent; add a test, or where none can run it,"
                " record it //mutants:unreachable"
            ),
        ),
        (
            NEVER,
            SURVIVED,
            (
                "//mutants:unreachable conditional records a mutant a test runs — kill"
                " it with an assertion, or where no input can tell, record it"
                " //mutants:equivalent"
            ),
        ),
    ],
    ids=["untested", "tested"],
)
def test_a_record_under_the_other_mark_is_red(
    planted: Planted, record: str, row: Row, says: str
) -> None:
    """The mark is the claim, and the mutant stays red."""
    planted.above(record)
    planted.report(row)
    got = planted.run_leg()
    assert (got.returncode, got.stderr) == (1, f"{AT} {says}\n{RED_TAIL}")


TWICE = [
    Row("SURVIVED", 0, "logical_binary", 9, "&&", "==", span=(40, 50)),
    Row("SURVIVED", 0, "logical_binary", 9, "&&", "==", span=(40, 45)),
]
AGAIN = "//mutants:equivalent logical_binary 9 && == the operands are one"


@pytest.mark.parametrize(
    ("records", "survivors", "red"),
    [(1, 2, "survivor"), (2, 2, ""), (2, 1, "record")],
    ids=["one-for-two", "two-for-two", "two-for-one"],
)
def test_two_mutants_of_one_name_take_a_record_each(
    planted: Planted, records: int, survivors: int, red: str
) -> None:
    """`a && b && c`: both operators' stand where `a` does, apart by extent."""
    planted.above(*[AGAIN] * records)
    line = 8 + records
    rows = [row._replace(line=line) for row in TWICE]
    rows[survivors:] = [row._replace(status="KILLED") for row in rows[survivors:]]
    planted.report(*rows)
    got = planted.run_leg()
    named = f"a/a.go:{line}:9 logical_binary && -> =="
    assert got.stdout == (
        (f"{LABEL}: survived: {named}\n" if red == "survivor" else "")
        + summary_line((2, 2 - survivors, int(red == "survivor"), 0, 0, records))
    )
    stale = (
        f"{LABEL}: a/a.go:9: //mutants:equivalent logical_binary is stale: another"
        " record explains logical_binary 9 && == at line 10 — delete it\n"
    )
    assert got.stderr == {"": "", "survivor": RED_TAIL, "record": stale + RED_TAIL}[red]


def test_a_record_takes_the_mutant_of_its_mark_first(planted: Planted) -> None:
    """Two of one name, one a test runs and one none does: each its own."""
    planted.above(NEVER, SAME)
    planted.report(SURVIVED._replace(line=10), UNRUN._replace(line=10))
    assert planted.run_leg() == Ran(0, summary_line((2, 0, 0, 0, 0, 2)), "")


def test_a_record_in_a_file_gomu_does_not_mutate_is_red(planted: Planted) -> None:
    """A generated file's, and a test file's; vendored and prose are not read."""
    marked = B_GO.replace("x * 2", f"x * 2 {SAME}")
    planted.write("b/b.go", f"// Code generated by hand. DO NOT EDIT.\n\n{marked}")
    planted.write("a/a_test.go", f"package a\n{SAME}\n")
    (planted.tree / "vendor" / "v").mkdir(parents=True)
    planted.write("vendor/v/v.go", f"package v {SAME}\n")
    planted.write("NOTES.md", f"{SAME}\n")
    planted.report(KILLED)
    got = planted.run_leg()
    assert got == Ran(
        1,
        summary_line((1, 1, 0, 0, 0, 0)),
        f"{LABEL}: a/a_test.go:2: //mutants:equivalent is in no mutated file\n"
        f"{LABEL}: b/b.go:6: //mutants:equivalent is in no mutated file\n" + RED_TAIL,
    )


def test_a_source_gone_from_the_tree_holds_no_record() -> None:
    """Deleted and not staged: passed over, and the next is read (#3704)."""
    with trees.standing({"a.go": None, "b.go": f"package b {SAME}\n"}):
        assert [record.path for record in mutants_go.read_records()] == ["b.go"]


# --- the recorded runs ---

# The recorded module's weekly run: its counts, its ten records, green.
LOOPED = "".join(
    f"{LABEL}: timed out: a/a.go:{said}\n"
    for said in (
        "24:2 loop_condition total\\s>\\s9 -> true",
        "24:6 conditional_binary > -> !=",
        "24:16 empty_block {...} -> {}",
        "25:3 arithmetic_assign -= -> +=",
    )
)
GREEN = LOOPED + summary_line((63, 37, 0, 0, 3, 9))


def source_of(planted: Planted) -> str:
    """Read the planted `a/a.go`.

    Returns:
        Its text.

    """
    return (planted.tree / "a/a.go").read_text()


def test_a_recorded_run_is_judged_whole(planted: Planted) -> None:
    """Every survivor has its record, both forms of a guard's among them."""
    planted.recorded("whole.json")
    assert planted.run_leg() == Ran(0, GREEN, "")


PARTS = (1, 2, 3)


def statuses(name: str) -> dict[tuple[int, str, str], str]:
    """Read a recorded report's statuses, by line, type and what was written.

    Returns:
        Them; of two mutants alike in all three, the last.

    """
    results = mutants_go.read_report((RECORDED / name).read_bytes(), "/probe")
    return {(r.mutant.line, r.mutant.kind, r.mutant.mutated): r.status for r in results}


def test_the_recorded_parts_split_a_guard_and_a_record_from_its_mutant() -> None:
    """Why no part can judge: what the two rows after this one stand on."""
    first, second, third = (statuses(f"part-{k}.json") for k in PARTS)
    # The guard whose emptied body does not compile: its record names one
    # part's mutant, and its body is another's.
    assert first[60, "empty_block", "{}"] == "NOT_VIABLE"
    assert second[60, "branch_condition", "false"] == "SURVIVED"
    # The guard the record names by its body: mutants of it in every part.
    assert first[43, "empty_block", "{}"] == "NOT_COVERED"
    for part in (second, third):
        assert "NOT_COVERED" in {s for (line, _, _), s in part.items() if line == 45}


def test_a_part_judged_alone_would_be_red(planted: Planted) -> None:
    """The same records over one part: the body's mutants, and stale records."""
    planted.recorded("part-2.json")
    got = planted.run_leg()
    assert got.returncode == 1
    assert f"{LABEL}: not covered: a/a.go:45:" in got.stdout
    assert "is stale: nothing survives at line" in got.stderr


def gather(planted: Planted, *names: str) -> Path:
    """Lay recorded reports out as the verdict job downloads them.

    Returns:
        The directory.

    """
    results = planted.tmp / "results"
    for k, name in enumerate(names, 1):
        (results / f"go-mutants-{k}").mkdir(parents=True)
        text = decoded.text_file(RECORDED / name)
        (results / f"go-mutants-{k}" / "mutation-report.json").write_text(text)
    return results


def test_the_parts_are_joined_by_gomu_and_judged_once(planted: Planted) -> None:
    """The recorded parts, green once gomu has joined them (SOURCE.md)."""
    planted.recorded("whole.json")
    results = gather(planted, *(f"part-{k}.json" for k in PARTS))
    assert planted.run_leg("verdict", str(results)) == Ran(0, GREEN, "")
    joined = f"gomu merge --output json --fail-on-gate=false {results}"
    assert planted.calls("gomu ") == [joined]
    assert not (planted.tree / "mutation-report.json").exists()


def test_one_shards_report_is_judged_as_it_stands(planted: Planted) -> None:
    """A run of one part, which gomu refuses to merge."""
    planted.recorded("whole.json")
    results = gather(planted, "whole.json")
    text = (RECORDED / "whole.json").read_text().replace("/probe", str(planted.root))
    (results / "go-mutants-1" / "mutation-report.json").write_text(text)
    assert planted.run_leg("verdict", str(results)) == Ran(0, GREEN, "")
    assert planted.calls("gomu ") == []


# gomu's own words for parts that are not all there (recorded).
MISSING = (
    "Error: merge failed: cannot merge the reports: missing part(s) 3 of 3: did"
    " their jobs fail or upload nothing?"
)
NONE = "Error: merge failed: failed to load the reports: no mutation-report.json in d"


@pytest.mark.parametrize(
    ("names", "said"),
    [
        (("part-1.json", "part-2.json"), MISSING),
        (("part-1.json",), MISSING),
        ((), NONE),
    ],
    ids=["two-of-three", "one-of-three", "none"],
)
def test_parts_gomu_does_not_join_are_red_in_its_words(
    planted: Planted, names: tuple[str, ...], said: str
) -> None:
    """The leg checks none of that itself, and judges nothing."""
    planted.said.write_text(f"{said}\n")
    planted.env["PLANT_GOMU_STATUS"] = "2"
    got = planted.run_leg("verdict", str(gather(planted, *names)))
    assert got == Ran(
        1,
        f"{said}\n",
        f"{LABEL}: gomu exited 2; the end of its output:\n  {said}\n",
    )


# --- guards, on the recorded two ---

# The guard whose emptied body compiles, and the one whose does not.
BODY = "//mutants:unreachable empty_block 47 {...} {} a builder never fails a write"
CONDITION = (
    "//mutants:unreachable branch_condition 2 err\\s!=\\snil false Each returns nil"
)
WIDE = "//mutants:unreachable branch_condition 2 {} false Each returns nil"


def replaced(planted: Planted, was: str, now: str) -> None:
    """Change a line of the planted source for one as long, or a comment."""
    text = source_of(planted)
    assert text.count(was) == 1
    planted.write("a/a.go", text.replace(was, now))


def altered(planted: Planted, change: Callable[[dict[str, object], str], None]) -> None:
    """Change the planted report's results, each with its mutant's place."""
    report = decoded.as_object(decoded.json_file(planted.planned), "the report")
    for item in decoded.as_array(report["results"], "results"):
        result = decoded.as_object(item, "result")
        mutant = decoded.as_object(result["mutant"], "mutant")
        change(result, f"{mutant['line']} {mutant['type']} {mutant['mutated']}")
    planted.planned.write_text(json.dumps(report))


@pytest.mark.parametrize(
    ("record", "left"),
    [(BODY, range(43, 46)), (CONDITION, range(60, 62))],
    ids=["emptied", "condition"],
)
def test_a_guards_record_explains_its_body_and_nothing_outside(
    planted: Planted, record: str, left: range
) -> None:
    """Without the record what is red is in the guard, and all of it unrun."""
    planted.recorded("whole.json")
    replaced(planted, record, "// a comment".ljust(len(record), "."))
    got = planted.run_leg()
    assert got.returncode == 1
    red = [
        line.removeprefix(f"{LABEL}: ").split(":")
        for line in got.stdout.splitlines()
        if "survived: " in line or "not covered: " in line
    ]
    assert red
    assert {int(line) for _, _, line, *_ in red} <= set(left)
    survived = [where for what, *where in red if what == "survived"]
    assert len(survived) == (record == CONDITION)


@pytest.mark.parametrize("status", ["KILLED", "TIMED_OUT", "SURVIVED"])
@pytest.mark.parametrize(
    ("inside", "at", "record"),
    [
        ("45 boundary_value 3", 42, "empty_block"),
        ("61 boundary_value 2", 59, "branch_condition"),
    ],
    ids=["emptied", "condition"],
)
def test_a_guard_over_a_body_a_test_runs_is_red(
    planted: Planted, inside: str, at: int, record: str, status: str
) -> None:
    """One mutant in the body that a test ran, however it ended."""
    planted.recorded("whole.json")

    def ran(result: dict[str, object], place: str) -> None:
        if place == inside:
            result["status"] = status

    altered(planted, ran)
    got = planted.run_leg()
    assert got.returncode == 1
    assert got.stderr == (
        f"{LABEL}: a/a.go:{at}: //mutants:unreachable {record} claims a branch no"
        " test can take, and a test runs code in its body — kill the mutant with an"
        " assertion, or record on its own each one no test can run\n" + RED_TAIL
    )


def test_a_literal_in_a_guards_init_is_not_its_body() -> None:
    """`Each(func() { n++ })` opens a block a test runs, before the condition."""
    source = SOURCE.encode()
    results = mutants_go.read_report((RECORDED / "whole.json").read_bytes(), "/probe")
    verdict = mutants_go.classify(results)
    (guard,) = [
        s.mutant
        for s in verdict.survivors
        if (s.mutant.kind, s.mutant.mutated) == mutants_go.NEVER_TAKEN
    ]
    literal, body = (b for b in verdict.blocks if b.line == guard.line)
    assert source[literal.start : literal.end] == b"{ n++ }"
    assert literal in verdict.killed
    assert mutants_go.body_of(guard, verdict.blocks, source) == body


@pytest.mark.parametrize(
    ("start", "path", "want"),
    [
        (4, "a.go", False),
        (5, "a.go", True),
        (8, "a.go", True),
        (9, "a.go", False),
        (6, "b.go", False),
    ],
    ids=["before", "its-first-byte", "its-last", "past-it", "another-file"],
)
def test_a_mutant_is_in_a_block_by_where_it_starts(
    start: int, path: str, *, want: bool
) -> None:
    """The block's first byte is in it, and the one past its last is not."""
    fields = (1, 1, "k", "o", "m")
    block = mutants_go.Mutant("a.go", *fields, 5, 9)
    assert mutants_go.Mutant(path, *fields, start, 20).within(block) is want


CLAIMS = "//mutants:unreachable branch_condition"


@pytest.mark.parametrize("does", ["f()", "<-c"], ids=["call", "receive"])
def test_a_guards_record_on_a_condition_that_acts_is_red(
    planted: Planted, does: str
) -> None:
    """`false` removes what the condition does, which no untaken branch explains."""
    planted.above(WIDE.format(does))
    planted.report(Row("SURVIVED", 9, "branch_condition", 2, does, "false"))
    got = planted.run_leg()
    assert got.stderr == (
        f"{AT} {CLAIMS} claims a branch whose condition holds a call or a receive,"
        " which `false` removes too — kill the mutant with an assertion, or where no"
        f" input can tell, record it //mutants:equivalent\n{RED_TAIL}"
    )


# A guard over a/a.go's `if`, at the offsets its text gives it.
def guard(planted: Planted, text: str, condition: str, *blocks: Row) -> str:
    """Write an `if` in a/a.go with a record of its condition, and report it.

    Each block's `span` counts from the `if`.

    Returns:
        What the leg says of the record.

    """
    word = mutants_go.word(condition)
    source = f"package a\n\nfunc F() {{\n\t{WIDE.format(word)}\n\t{text}\n}}\n"
    planted.write("a/a.go", source)
    start = source.index(text)
    planted.report(
        Row(
            *("SURVIVED", 5, "branch_condition", 2, condition, "false"),
            span=(start, start + len(text)),
        ),
        *(
            row._replace(span=(start + row.span[0], start + row.span[1]))
            for row in blocks
        ),
    )
    said = planted.run_leg().stderr.removesuffix(RED_TAIL)
    return said.removeprefix(f"{LABEL}: a/a.go:4: {CLAIMS} ").rstrip("\n")


def block(text: str, inside: str, status: str = "NOT_VIABLE") -> Row:
    """Spell the mutant that empties one block of a guard's text.

    Returns:
        Its row, the span counted from the text's start.

    """
    start = text.index(inside)
    return Row(
        *(status, 5, "empty_block", 9, "{...}", "{}"),
        span=(start, start + len(inside)),
        error=NOT_BUILT,
    )


UNPLACED = (
    "claims a branch whose body gomu names no mutant of — kill the mutant with an"
    " assertion, or where no input can tell, record it //mutants:equivalent"
)
NESTED = "if e := g(); e != nil { x() }"


@pytest.mark.parametrize(
    ("text", "condition", "body"),
    [
        ("if e != nil { x() }", "e != nil", "{ x() }"),
        ("if e := f(); e != nil { x() }", "e != nil", "{ x() }"),
        ("if e != nil ||\n\t\tbad { x() }", "e != nil ||\n\tbad", "{ x() }"),
        (
            f"if e := f(func() {{ {NESTED} }}); e != nil {{ y() }}",
            "e != nil",
            "{ y() }",
        ),
        (f"if e != nil {{ {NESTED} }}", "e != nil", f"{{ {NESTED} }}"),
        (f"if e != nil {{ y() }} else {NESTED}", "e != nil", "{ y() }"),
    ],
    ids=["bare", "init", "two-lines", "in-the-init", "in-the-body", "in-the-else"],
)
def test_a_guards_body_is_the_block_after_its_condition(
    text: str, condition: str, body: str
) -> None:
    """Not one of the same condition inside it, before it or after it.

    Whatever order the report names them in.
    """
    guard = mutants_go.Mutant("a.go", 1, 1, "k", condition, "false", 0, len(text))
    blocks = [
        mutants_go.Mutant("a.go", 1, 1, "k", "", "", start, start + len(inside))
        for inside in (body, "{ x() }")
        if (start := text.find(inside)) >= 0
    ]
    for named in (blocks, blocks[::-1]):
        assert mutants_go.body_of(guard, named, text.encode()) == blocks[0]


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        ("if e != nil {}", ()),
        ("if e != nil /* why */ { x() }", ("{ x() }",)),
        ("if e := f(func() { x() }); e != nil {}", ("{ x() }",)),
        ("if ok; !e != nil { x() }", ("{ x() }",)),
    ],
    ids=["empty", "comment", "literal", "another-condition"],
)
def test_a_guard_with_no_body_in_the_report_is_red(
    planted: Planted, text: str, blocks: tuple[str, ...]
) -> None:
    """Nothing says where the body is, so the record claims nothing."""
    assert (
        guard(planted, text, "e != nil", *(block(text, b) for b in blocks)) == UNPLACED
    )


def test_a_block_outside_the_guard_is_not_its_body(planted: Planted) -> None:
    """One past the `if`'s end, and one in another file at the same bytes."""
    text = "if e != nil {}"
    after = Row(
        "NOT_VIABLE", 5, "empty_block", 9, span=(len(text), 40), error=NOT_BUILT
    )
    elsewhere = after._replace(path="b/b.go", span=(12, 14))
    assert guard(planted, text, "e != nil", after, elsewhere) == UNPLACED


def test_a_guard_whose_emptied_body_compiles_is_named_by_its_body(
    planted: Planted,
) -> None:
    """The condition is then a survivor like any other, an `else` over it."""
    text = "if e != nil { x() } else { y() }"
    said = guard(planted, text, "e != nil", block(text, "{ x() }", "NOT_COVERED"))
    assert said == (
        "records a mutant a test runs — kill it with an assertion, or where no input"
        " can tell, record it //mutants:equivalent"
    )


def test_a_condition_no_test_reaches_is_one_mutant(planted: Planted) -> None:
    """Its record explains it alone, a body beside it or not."""
    planted.above(WIDE.format("x\\s<\\s0"))
    named = Row("NOT_COVERED", 9, "branch_condition", 2, "x < 0", "false", span=(1, 9))
    planted.report(named, UNRUN._replace(line=10, span=(5, 6)))
    got = planted.run_leg()
    assert got == Ran(
        1,
        f"{LABEL}: not covered: a/a.go:10:5 conditional < -> <=\n"
        + summary_line((2, 0, 0, 1, 0, 1)),
        RED_TAIL,
    )


def test_an_equivalent_record_of_an_emptied_body_is_its_one_mutants(
    planted: Planted,
) -> None:
    """A test runs the body, and no input tells: nothing else follows."""
    planted.above("//mutants:equivalent empty_block 11 {...} {} it only logs")
    emptied = Row("SURVIVED", 9, "empty_block", 11, "{...}", "{}", span=(1, 9))
    planted.report(emptied, SURVIVED._replace(line=10, span=(5, 6)))
    got = planted.run_leg()
    assert (got.returncode, got.stderr) == (1, RED_TAIL)
    assert got.stdout.startswith(f"{LABEL}: survived: a/a.go:10:5 ")


# --- shards ---


def test_a_shard_keeps_its_report_and_judges_nothing(planted: Planted) -> None:
    """A survivor, an ERROR and a stale record are the verdict's."""
    planted.above(SAME)
    planted.report(SURVIVED._replace(line=4), Row("ERROR", 4))
    planted.env |= {"MUTANTS_SHARD": "2/3", "MUTANTS_SUMMARY_DIR": str(planted.kept)}
    assert planted.run_leg() == Ran(0, "", "")
    assert planted.calls("gomu ") == [WEEKLY.format("2/3", CPUS)]
    kept = planted.kept / "mutation-report.json"
    assert kept.read_text() == planted.planned.read_text()


def test_one_shard_that_keeps_its_report_judges_nothing_either(
    planted: Planted,
) -> None:
    """The verdict job judges it, once; the directory may be there."""
    planted.kept.mkdir(parents=True)
    planted.report(SURVIVED)
    planted.env["MUTANTS_SUMMARY_DIR"] = str(planted.kept)
    assert planted.run_leg() == Ran(0, "", "")
    assert (planted.kept / "mutation-report.json").is_file()


def test_a_shard_with_nowhere_to_keep_its_report_is_red(planted: Planted) -> None:
    """Before gomu runs: its verdict would be lost."""
    planted.env["MUTANTS_SHARD"] = "2/2"
    assert planted.run_leg() == Ran(
        1,
        "",
        f"{LABEL}: shard 2/2 judges nothing, and MUTANTS_SUMMARY_DIR does not say"
        " where to keep its report\n",
    )
    assert planted.calls("gomu") == []


@pytest.mark.parametrize("bad", ["0/2", "3/2", "1", "a/2"])
def test_a_malformed_shard_is_red(planted: Planted, bad: str) -> None:
    """A typo must not read as "run everything": the reader's message."""
    planted.env["MUTANTS_SHARD"] = bad
    got = planted.run_leg()
    want = f"{TASK}: MUTANTS_SHARD='{bad}' is not a shard (k/n, 1 <= k <= n)\n"
    assert (got.returncode, got.stderr) == (1, want)
    assert not planted.calls("gomu")


# --- the gate: what a change touches (#2977), committed on origin/main's tip ---

GATE = "test:go-mutants"
GATED = f"{GATE}: go"
GATED_TAIL = f"{GATED}: {RED}"
CHANGED = "gomu run --changed-lines --base-sha {} --fresh {} --output json"
CHANGED += f" --fail-on-gate=false --workers {CPUS}"


@pytest.fixture
def gated(planted: Planted, as_task: Callable[[str], None]) -> Planted:
    """Put the planted module under the gate's task, no event named.

    Returns:
        The row's Planted.

    """
    as_task(GATE)
    planted.monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    return planted


def changing(gated: Planted, *files: str) -> None:
    """Commit one change that adds a line to each file."""
    gated.branch()
    for path in files:
        target = gated.tree / path
        text = target.read_text() if target.is_file() else ""
        gated.write(path, f"{text}// touched\n")
    gated.commit("change")


def test_a_recorded_change_is_judged_by_its_lines(gated: Planted) -> None:
    """One mutant of each status, all in the function the change rewrote.

    Three are ERROR and not viable: the array is too short for the test.
    The records in the rest of the file name mutants the run did not make,
    and are not called stale.
    """
    gated.recorded("change.json")
    gated.branch()
    gated.write("a/a.go", CHANGED_SOURCE)
    gated.commit("change")
    got = gated.run_leg("gate")
    assert got.returncode == 1
    assert gated.calls("gomu ") == [CHANGED.format(gated.base, "--shard 1/1")]
    # gomu asks git itself for those lines (#3943).
    assert gated.calls("git ") == ["git unset unset"]
    assert gated.since(got) == "".join(
        f"{GATED}: {line}\n"
        for line in (
            "timed out: a/a.go:68:2 loop_condition x\\s>\\s3 -> true",
            "timed out: a/a.go:68:6 conditional_binary > -> !=",
            "timed out: a/a.go:68:12 empty_block {...} -> {}",
            "timed out: a/a.go:69:3 arithmetic_incdec -- -> ++",
            "survived: a/a.go:67:25 boundary_value 1 -> 2",
            "survived: a/a.go:67:29 boundary_value 1 -> 2",
            "survived: a/a.go:71:5 conditional_binary < -> <=",
            "not covered: a/a.go:71:11 empty_block {...} -> {}",
            "not covered: a/a.go:72:7 boundary_value 0 -> 1",
        )
    ) + summary_line((20, 11, 3, 2, 4, 8), label=GATED)
    assert got.stderr == GATED_TAIL


def test_every_mutant_of_the_recorded_change_is_in_the_changed_function() -> None:
    """What `--changed-lines` is for: the file's other functions are not run."""
    report = decoded.as_object(decoded.json_file(RECORDED / "change.json"), "report")
    results = decoded.as_array(report["results"], "results")
    held = [
        decoded.as_object(decoded.as_object(r, "result")["mutant"], "mutant")[
            "function"
        ]
        for r in results
    ]
    assert held == ["Pick"] * 20


@pytest.mark.parametrize("touch", ["site", "elsewhere"])
def test_a_stale_record_is_red_in_the_gate_on_a_line_the_change_adds(
    gated: Planted, touch: str
) -> None:
    """On a line it leaves, that is the weekly run's to say."""
    gated.above(SAME)
    gated.branch()
    was, now = (
        (IF_LINE, "\tif x < 1 {") if touch == "site" else ("return 1", "return 2")
    )
    gated.write("a/a.go", (gated.tree / "a/a.go").read_text().replace(was, now))
    gated.commit("change")
    gated.report(KILLED)
    got = gated.run_leg("gate")
    stale = f"{GATED}: a/a.go:8: //mutants:equivalent conditional {STALE}\n"
    assert (got.returncode, got.stderr) == (
        (1, stale + GATED_TAIL) if touch == "site" else (0, "")
    )


# What gomu makes of a guard over two lines whose first alone changes: the
# condition's mutants and no block (measured).
WRAPPED = """package a

func F(n int, e, g error) error {
\t//mutants:unreachable branch_condition 2 nil\\s!=\\se\\s||\\n\\tg\\s!=\\snil false no
\tif nil != e ||
\t\tg != nil {
\t\treturn errors.New("x")
\t}
\treturn nil
}
"""
FORCED = Row(
    *("SURVIVED", 5, "branch_condition", 2, "nil != e ||\n\tg != nil", "false"),
    span=(WRAPPED.index("if nil"), WRAPPED.index("\treturn nil")),
)


def wrapped(gated: Planted) -> None:
    """Commit a change of a guard's first line, and plant its report."""
    gated.write("a/a.go", WRAPPED.replace("nil != e", "e != nil"))
    gated.branch()
    gated.write("a/a.go", WRAPPED)
    gated.commit("change")
    gated.report(FORCED)


def test_a_guard_whose_body_the_change_leaves_is_explained_in_the_gate(
    gated: Planted,
) -> None:
    """No block, so no mutant in one: its record explains the mutant it names."""
    wrapped(gated)
    got = gated.run_leg("gate")
    assert (got.returncode, got.stderr) == (0, "")
    assert gated.since(got) == summary_line((1, 0, 0, 0, 0, 1), label=GATED)


def test_the_same_guard_is_refused_in_the_weekly_run(gated: Planted) -> None:
    """There every block is in the report, so one that is missing is news."""
    wrapped(gated)
    got = gated.run_leg()
    said = f"{GATED}: a/a.go:4: {CLAIMS} {UNPLACED}\n"
    assert (got.returncode, got.stderr) == (1, said + GATED_TAIL)


def test_a_condition_that_acts_is_refused_in_the_gate_too(gated: Planted) -> None:
    """With no block either: `false` removes the call."""
    gated.above(WIDE.format("f()"))
    changing(gated, "b/b.go")
    gated.write("a/a.go", (gated.tree / "a/a.go").read_text().replace("< 0", "< 1"))
    gated.commit("the guard's line")
    gated.report(Row("SURVIVED", 9, "branch_condition", 2, "f()", "false"))
    got = gated.run_leg("gate")
    assert got.returncode == 1
    assert f"{CLAIMS} claims a branch whose condition holds a call" in got.stderr


def test_a_change_with_no_mutant_is_green_with_no_report(gated: Planted) -> None:
    """Gomu's word for it, in a clone, where no listing ran before."""
    changing(gated, "a/a.go")
    said = (
        f"No mutants selected from changed lines; skipped (compared with {gated.base})"
    )
    gated.said.write_text(f"{said}\n")
    got = gated.run_leg("gate")
    assert (got.returncode, got.stderr) == (0, "")
    zero = summary_line((0, 0, 0, 0, 0, 0), label=GATED)
    assert gated.since(got) == f"{said}\n{zero}"


def test_a_gate_shard_keeps_its_report(gated: Planted) -> None:
    """The change's mutants, this shard's part of them, and no sample."""
    changing(gated, "a/a.go")
    gated.report(SURVIVED)
    gated.env |= {"MUTANTS_SHARD": "2/2", "MUTANTS_SUMMARY_DIR": str(gated.kept)}
    got = gated.run_leg("gate")
    assert (got.returncode, got.stderr, gated.since(got)) == (0, "", "")
    assert gated.calls("gomu ") == [CHANGED.format(gated.base, "--shard 2/2")]
    assert (gated.kept / "mutation-report.json").is_file()


@pytest.mark.parametrize("parts", [1, 2], ids=["one-shard", "joined"])
def test_the_gates_verdict_holds_the_records_of_the_change_alone(
    gated: Planted, parts: int
) -> None:
    """`--gate`: a stale record on a line the change leaves is not red."""
    gated.above(SAME)
    changing(gated, "b/b.go")
    gated.report(KILLED)
    results = gated.tmp / "results"
    for k in range(parts):
        kept = results / f"go-mutants-{k}" / "mutation-report.json"
        kept.parent.mkdir(parents=True)
        kept.write_text(gated.planned.read_text())
    got = gated.run_leg("verdict", "--gate", str(results))
    assert (got.returncode, got.stderr) == (0, "")
    assert gated.since(got) == summary_line((1, 1, 0, 0, 0, 1), label=GATED)
    assert gated.run_leg("verdict", str(results)).returncode == 1


def test_a_lone_report_that_is_not_one_is_refused(planted: Planted) -> None:
    """Before gomu is asked to join it."""
    results = planted.tmp / "results"
    results.mkdir()
    (results / "mutation-report.json").write_text("[]")
    said = "gomu's report does not read: the report is not an object"
    assert planted.run_leg("verdict", str(results)) == Ran(1, "", f"{LABEL}: {said}\n")


@pytest.mark.parametrize(
    "argv", [("gate",), ("listing", "4"), ("verdict", "--gate", "r")]
)
def test_an_uncommitted_edit_is_refused(gated: Planted, argv: tuple[str, ...]) -> None:
    """Gomu reads the change from HEAD, which does not hold it."""
    changing(gated, "a/a.go")
    (gated.tree / "b/b.go").write_text("package b\n")
    got = gated.run_leg(*argv)
    assert got == Ran(
        1,
        "",
        f"{GATED}: uncommitted:  M b/b.go\n"
        "  the leg runs on a clean tree only: commit the change, or restore it\n",
    )
    assert gated.calls("gomu") == []
    with pytest.RaisesGroup(findings.RefusedError, match=r"^the tree is not clean$"):
        mutants_go.since()


# --- the listing ---


def counted(count: int) -> str:
    """Spell what gomu's dry run ends in (recorded).

    Returns:
        Its total, and the line it adds of what it leaves out.

    """
    return (
        f"\nTotal: {count} mutant(s) across 1 file(s)\n"
        "Left out: 4 mutant(s) that no test is worth writing for\n"
    )


@pytest.mark.parametrize(
    ("count", "shards"),
    [(0, 0), (1, 1), (39, 1), (40, 2), (79, 3), (80, 4), (2000, 4)],
)
def test_the_listing_starts_the_shards_gomu_would_fill(
    gated: Planted, count: int, shards: int
) -> None:
    """One per 20 mutants, at least one for any, and the repository's four."""
    changing(gated, "a/a.go")
    gated.said.write_text(counted(count))
    got, said = gated.listed()
    assert (got.returncode, got.stderr) == (0, "")
    assert said == {
        "count": str(count),
        "shards": json.dumps(list(range(1, shards + 1))),
        "of": str(shards),
    }
    line = f"{GATED}: {count} mutant(s) on the lines the change adds\n"
    assert gated.since(got) == counted(count) + line
    assert gated.calls("gomu ") == [CHANGED.format(gated.base, "--dry-run")]


def test_a_change_gomu_selects_nothing_of_starts_no_shard(gated: Planted) -> None:
    """It says so, and prints no total."""
    changing(gated, "a/a.go")
    gated.said.write_text("No mutants selected from changed lines; skipped (x)\n")
    got, said = gated.listed()
    assert (got.returncode, said["count"], said["of"]) == (0, "0", "0")


def test_a_dry_run_with_no_total_is_red(gated: Planted) -> None:
    """Never read as a change with no mutant."""
    changing(gated, "a/a.go")
    gated.said.write_text("Dry run: analyzing 1 file(s)\n")
    got, said = gated.listed()
    assert (got.returncode, said) == (1, {})
    assert got.stderr == f"{GATED}: gomu's dry run says no total\n"


@pytest.mark.parametrize(
    ("count", "touched", "red"),
    [(0, "a/a.go", True), (0, "b/b.go", False), (1, "a/a.go", False)],
    ids=["stale", "on-a-line-it-leaves", "the-verdicts"],
)
def test_a_record_nothing_can_match_is_the_listings_to_name(
    gated: Planted, count: int, touched: str, *, red: bool
) -> None:
    """With no mutant no verdict runs; with one, the verdict names it."""
    recorded = f"{A_GO}\n{SAME}\nvar x = y\n"
    if touched != "a/a.go":
        gated.write("a/a.go", recorded)
    gated.branch()
    gated.write(touched, recorded if touched == "a/a.go" else f"{B_GO}// touched\n")
    gated.commit("change")
    gated.said.write_text(counted(count))
    got, said = gated.listed()
    stale = "conditional is stale: nothing survives at line 15 — delete it"
    want = f"{GATED}: a/a.go:14: //mutants:equivalent {stale}\n" if red else ""
    assert (got.stderr, got.returncode, bool(said)) == (want, int(red), not red)


def test_a_count_no_tree_has_is_no_total(gated: Planted) -> None:
    """More digits than Python reads: refused, never a traceback (#3660)."""
    changing(gated, "a/a.go")
    gated.said.write_text(f"Total: {'9' * 5000} mutant(s) across 1 file(s)\n")
    got, output = gated.listed()
    assert (got.returncode, output) == (1, {})
    assert got.stderr == f"{GATED}: gomu's dry run says no total\n"


def test_a_malformed_record_is_red_in_the_listing(gated: Planted) -> None:
    """Anywhere in the tree, whatever the change touches."""
    gated.write("b/b_test.go", f"package b\n{SAME}\n")
    changing(gated, "a/a.go")
    gated.said.write_text(counted(3))
    got, said = gated.listed()
    assert (got.returncode, said) == (1, {})
    assert got.stderr == (
        f"{GATED}: b/b_test.go:2: //mutants:equivalent is in no mutated file\n"
    )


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


def test_an_argument_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not one of the leg's modes: the words it is given, not the process's."""
    monkeypatch.setattr("sys.argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        mutants_go.main(["go"])
    assert ended.value.code == support.USAGE
    said = "invalid choice: 'go' (choose from 'listing', 'gate', 'verdict')"
    assert said in capfd.readouterr().err


@pytest.mark.parametrize("runners", ["0", "-1", "x"])
def test_the_listing_takes_a_count_of_runners(
    capfd: pytest.CaptureFixture[str], runners: str
) -> None:
    """None, or fewer, is a usage error, as in the Rust leg (#3660)."""
    with pytest.raises(SystemExit) as ended:
        mutants_go.main(["listing", runners])
    assert ended.value.code == support.USAGE
    assert "is not a positive whole number" in capfd.readouterr().err


# --- the records' text ---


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
        # A column no line has: more digits than Python reads (#3660).
        (f" return {'1' * 5000} a b", "return", f"{'1' * 5000} a b"),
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
