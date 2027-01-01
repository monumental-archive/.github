"""`belt coverage-go-branches` in this process: the Go condition floor (#1546).

`audit:coverage-go-branches` holds the `go-branches` line of
`.coverage-floor` in the deep tests, measured with gobco by
`belt coverage-go-branches` (belt/coverage_go_branches.py), whose task's
file is this one command (#2706); `coverage:adopt` writes that line.
These rows call its `main` in this process from a planted git tree, the
floor read for real through coverage_floor.py. Only `go` and `gobco` are
stubs, and no row runs gobco or a Go suite. The rows that run the
coverage tasks' files on the same stubs are
tests/repo/test_coverage_go_branches.py's.

The `go` stub answers what the leg asks of it (GOROOT, GOVERSION, the
build version of a binary, the package list, and the gate leg's
`go test` and `go tool cover`). The planted GOROOT's `bin/go` is the
same stub, so a row can tell which `go` gobco found first on PATH.
`gobco` logs each call (its directory, its arguments, and the `go` it
resolves) and prints the condition count the row planted for that
package.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import os
import subprocess
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

from belt import coverage_go_branches, launcher
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip
from tests.support import shared as support
from tests.support import standins
from tests.support.coverage_go_branches import BRANCH, EMPTY, MAIN, Plant, planted

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


TASK = "audit:coverage-go-branches"
SKIP = f"{TASK}: no go-branches line in .coverage-floor, skipped\n"
REMEDY = "    MISE_ENV=go mise install go:github.com/rillig/gobco\n"
REBUILD = "    MISE_ENV=go mise install --force go:github.com/rillig/gobco\n"


# A go-branches line held at 0.0, measured 2.0: any figure holds it.
LOW = """\
# go-branches measured: 2.0
go-branches 0.0
"""
HELD = f"{TASK}: go-branches holds its floor 80.0 (84%)\n"


class Measured(TypedDict):
    """What one in-process run of the command left."""

    status: int
    out: str
    err: str
    tmp: Path
    calls: list[str]


class Run(Protocol):
    """The command, run in a row's own planted tree."""

    def __call__(self, **plant: Unpack[Plant]) -> Measured:
        """Plant, run, and read what it left."""
        ...


def measure(
    store: standins.Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
    **plant: Unpack[Plant],
) -> Measured:
    """Run `belt coverage-go-branches` in process, in a planted Go tree.

    Ended as the launcher ends it, so a refusal is its finding.

    Returns:
        Its status, stdout and stderr, the temporary directory, and one
        line per gobco call: the package, its arguments, and its `go`.

    """
    added = planted(store, tmp_path, os.environ.get("PATH", ""), **plant)
    for name, value in added.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path / "tree")
    as_task(TASK)
    status = launcher.ended(lambda: coverage_go_branches.main([]))
    out, err = capfd.readouterr()
    calls = (tmp_path / "gobco.log").read_text().splitlines()
    return {"status": status, "out": out, "err": err, "tmp": tmp_path, "calls": calls}


@pytest.fixture
def run(
    store: standins.Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Run:
    """Give a row the command, run in its own planted tree.

    Returns:
        The runner: `run(**plant)`.

    """

    def ran(**plant: Unpack[Plant]) -> Measured:
        return measure(store, tmp_path, monkeypatch, capfd, as_task, **plant)

    return ran


def test_a_suite_is_given_git_s_variables_naming_no_repository(run: Run) -> None:
    """Under gobco, as anywhere (#3943)."""
    done = run()
    assert done["status"] == 0, done["err"]
    given = (done["tmp"] / "gobco.log.git").read_text().splitlines()
    assert given == [*NO_REPOSITORY.values()]


def test_below_the_floor_is_red_by_name(run: Run) -> None:
    """39 of 50 is 78%, under the 80.0 line: red, naming both numbers."""
    done = run(counts="a=5/8 b=34/42")
    assert (done["status"], done["out"]) == (1, "")
    assert done["err"].endswith(
        "Condition coverage: 34/42\n"
        f"{TASK}: go-branches: 78% is below its derived floor 80.0%\n"
    )


@pytest.mark.parametrize(
    ("plant", "said"),
    [
        pytest.param({"go_mod": False}, f"{TASK}: no go.mod, skipped\n", id="go.mod"),
        pytest.param({"floor": MAIN}, SKIP, id="no line"),
        pytest.param({"floor": None}, SKIP, id="no floor"),
    ],
)
def test_a_tree_the_audit_does_not_apply_to_skips_unmeasured(
    run: Run, plant: Plant, said: str
) -> None:
    """No go.mod tracked, or a floor with no go-branches line: nothing run."""
    done = run(**plant)
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        0,
        said,
        "",
        EMPTY,
    )


def test_a_typed_line_is_refused_as_drift(run: Run) -> None:
    """A go-branches number typed over its record reds before measuring."""
    done = run(floor=MAIN + "# go-branches measured: 82.0\ngo-branches 60.0\n")
    assert (done["status"], done["out"], done["calls"]) == (1, "", EMPTY)
    assert (
        "go-branches floor 60.0 disagrees with its own record: measured"
        " 82.0 under band 2 and the cap 90 derives 80.0."
    ) in done["err"]


def test_one_gobco_call_per_package_under_the_real_go(run: Run) -> None:
    """42 of 50 is 84; each package its own gobco call, real go first."""
    done = run()
    go = done["tmp"] / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert (done["status"], done["out"], done["calls"]) == (0, HELD, both)


def test_a_fraction_is_printed_as_awk_printed_it(run: Run) -> None:
    """1 of 3 is printed to 16 significant digits, as `%.16g` did."""
    done = run(counts="a=1/3", pkgs="a", floor=MAIN + LOW)
    assert (done["status"], done["out"]) == (
        0,
        f"{TASK}: go-branches holds its floor 0.0 (33.33333333333334%)\n",
    )


def test_gobcos_own_output_goes_to_stderr(run: Run) -> None:
    """Only the audit's line is on stdout; gobco's report is on stderr."""
    done = run()
    assert done["out"] == HELD
    assert "ok  \texample/a\t0.1s\n\nCondition coverage: 5/8\n" in done["err"]


def test_a_shim_is_resolved_to_the_binary(run: Run) -> None:
    """A gobco found as a mise shim runs as the binary `mise which` names."""
    done = run(gobco="shim")
    go = done["tmp"] / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert (done["status"], done["calls"]) == (0, both)


def test_a_shim_naming_no_binary_is_refused(run: Run) -> None:
    """A shim whose start leaves `mise which` naming nothing is red, no audit run."""
    done = run(gobco="shim", real_gobco=False)
    want = (
        "mise ERROR shim refused: -version\n"
        f"{TASK}: gobco missing — the belt pins it lazy; install it by name:\n{REMEDY}"
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


def test_go_missing_is_refused(run: Run) -> None:
    """No go pinned: red, naming it."""
    done = run(go="missing")
    want = f"{TASK}: {standins.unpinned('go')}\n"
    assert (done["status"], done["out"]) == (1, "")
    assert str(done["err"]).startswith(want)


def test_a_go_other_than_the_toolchains_is_refused(run: Run) -> None:
    """GOROOT's bin holds no go, so PATH's would run: red, naming both."""
    done = run(go="path")
    tmp = done["tmp"]
    want = f"{TASK}: go resolves to {tmp}/stubs/go, not {tmp}/goroot/bin/go\n"
    assert (done["status"], done["err"], done["calls"]) == (1, want, EMPTY)


def test_gobco_missing_reds_with_the_install_line(run: Run) -> None:
    """The belt pins it lazy; a missing gobco is named, never skipped."""
    done = run(gobco="missing")
    want = (
        f"{TASK}: gobco missing — the belt pins it lazy; install it by name:\n" + REMEDY
    )
    assert (done["status"], done["out"], done["err"]) == (1, "", want)


@pytest.mark.parametrize("built", ["go1.24.13", "go1.27.3"])
def test_a_build_go_older_than_the_running_go_is_refused(run: Run, built: str) -> None:
    """An older minor or patch release is red, unrun."""
    done = run(built=built)
    want = (
        f"{TASK}: {done['tmp']}/stubs/gobco was built with {built}, older"
        " than the go1.27.4 it runs under —\n"
        "  rebuild it with the repository's go:\n" + REBUILD
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


def test_a_build_with_no_readable_go_is_refused(run: Run) -> None:
    """A `GoVersion` that is no Go release is no build information, unrun."""
    done = run(built="")
    want = (
        f"{TASK}: {done['tmp']}/stubs/gobco carries no Go build information —\n"
        "  rebuild it with the repository's go:\n" + REBUILD
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


@pytest.mark.parametrize("built", ["go1.27.4", "go1.28.0"])
def test_a_build_go_as_new_or_newer_runs(run: Run, built: str) -> None:
    """A build Go equal to or later than the running one reads its syntax."""
    done = run(built=built)
    assert (done["status"], len(done["calls"])) == (0, 2)


def test_a_failing_go_list_is_refused(run: Run) -> None:
    """A package list go cannot give is red with go's status, unrun."""
    done = run(list_fail=True)
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        f"{TASK}: go list exited 3\n",
        EMPTY,
    )


def test_a_failing_package_reds_by_name(run: Run) -> None:
    """A suite that fails under gobco is refused, naming the package."""
    done = run(fail="a")
    assert (done["status"], done["out"], len(done["calls"])) == (1, "", 1)
    assert done["err"].endswith(
        "go test .: exit status 1\n\nCondition coverage: 5/8\n"
        f"{TASK}: gobco failed in a — a suite that does not pass\n"
        "  under measurement cannot measure a floor\n"
    )


@pytest.mark.parametrize("report", ["silent", "twice", "bare"])
def test_a_report_without_one_count_is_refused(run: Run, report: str) -> None:
    """No count, two, or an empty one: refused, never read as a figure."""
    done = run(report=report)
    assert (done["status"], done["out"], len(done["calls"])) == (1, "", 1)
    assert done["err"].endswith(
        f"{TASK}: gobco printed no condition count in a — a\n"
        "  measurement that reads nothing must not become a floor\n"
    )


@pytest.mark.parametrize(
    ("counts", "pkgs"),
    [("a=x/8", "a"), ("a=5/", "a"), (f"a=5/{'8' * 4301}", "a")],
    ids=["no number", "no total", "more digits than a number has"],
)
def test_a_count_that_is_not_two_numbers_is_refused(
    run: Run, counts: str, pkgs: str
) -> None:
    """`x/8` or `5/` is no count, nor is one no counter prints (#3662)."""
    done = run(counts=counts, pkgs=pkgs)
    assert (done["status"], done["out"]) == (1, "")
    assert f"{TASK}: gobco printed no condition count in a — a\n" in done["err"]


@pytest.mark.parametrize(("counts", "pkgs"), [("a=0/0 b=0/0", "a b"), ("", "")])
def test_no_conditions_counted_is_refused(run: Run, counts: str, pkgs: str) -> None:
    """0 of 0, or no package at all, measured nothing: never 0%."""
    done = run(counts=counts, pkgs=pkgs)
    assert (done["status"], done["out"]) == (1, "")
    assert done["err"].endswith(
        f"{TASK}: gobco counted no conditions in any package — a\n"
        "  measurement that reads nothing must not become a floor\n"
    )


def test_the_tree_is_left_untouched(run: Run) -> None:
    """The leg writes nothing into the tree it measures."""
    done = run()
    status = subprocess.run(
        ["git", "ls-files", "--others", "--modified", "--exclude-standard"],
        cwd=done["tmp"] / "tree",
        capture_output=True,
        text=True,
        check=True,
    )
    assert (done["status"], status.stdout) == (0, "")


def test_an_argument_is_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's usage, status 2."""
    with pytest.raises(SystemExit) as stopped:
        coverage_go_branches.main(["audit:coverage-go-branches"])
    assert stopped.value.code == support.USAGE
    assert "usage: belt coverage-go-branches [-h]" in capfd.readouterr().err


def test_the_floor_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): the leg's floor, or either skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert coverage_go_branches.floor() == Skip("no go.mod")
    (tmp_path / "go.mod").write_text("")
    track(tmp_path)
    assert coverage_go_branches.floor() == Skip(
        "no go-branches line in .coverage-floor"
    )
    (tmp_path / ".coverage-floor").write_text(MAIN + BRANCH)
    assert coverage_go_branches.floor() == Decimal("80.0")
