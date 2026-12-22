"""Table tests for `belt coverage-adopt`, coverage:adopt's two steps (#1667, #2191).

Each row plants a git tree, a stand-in for `coverage_measure.lines`
(called in this process, #2444) and one for
`coverage_go_branches.measure`; both log how they were called and
print the row's planted lines. The row ends the command's `main` in
this process from the tree as the launcher does, and asserts its
status, stdout and stderr.
The floor itself is written by coverage_floor's writer, for real:
`start`'s refusal and its empty floor, `write`'s nothing-to-measure,
each leg it adds by what the tree tracks, a measurement's failure, a
git that cannot answer, and the step a caller must name.

The whole measurement, through the real scripts, is held by the
coverage:adopt rows of tests/repo/test_coverage_tasks.py,
tests/repo/test_coverage_branches.py and
tests/repo/test_coverage_go_branches.py, which run the task's file.
"""

import os
import sys
from pathlib import Path

import pytest

from belt import (
    coverage_adopt,
    coverage_go_branches,
    coverage_measure,
    findings,
    go_toolchain,
    launcher,
)
from tests.support import shared as support

# The lines each selector `coverage_measure.lines` is asked for answers,
# as the planted variable names them.
PLANTED_OUTPUT = {"probe": "STUB_PROBE", "all": "STUB_LEGS", "pgrx": "STUB_PGRX"}
MEASURE_FAILED = 3


def measure(label: str, selector: str = "all") -> list[str]:
    """Stand in for `coverage_measure.lines`.

    Logs its arguments, ORG_COVERAGE_DISCOVER and the task it reports
    for, answers the lines planted for its selector, and fails where the
    row names its selector in STUB_FAIL.

    Returns:
        The planted lines.

    Raises:
        findings.RefusedError: STUB_FAIL names the selector, with
            MEASURE_FAILED.

    """
    named = label if selector == "all" else f"{label} {selector}"
    with Path(os.environ["STUB_LOG"]).open("a") as log:
        log.write(
            f"coverage-measure {named}"
            f" discover={os.environ.get('ORG_COVERAGE_DISCOVER', '')}"
            f" task={os.environ.get('MISE_TASK_NAME', '')}\n"
        )
    if os.environ.get("STUB_FAIL") == selector:
        raise findings.RefusedError(
            f"planted: {selector} refused", status=MEASURE_FAILED
        )
    if selector == "rust-branches":
        return ["rust-branches 77.0"]
    return os.environ.get(PLANTED_OUTPUT[selector], "").splitlines()


def go_branches() -> str:
    """Stand in for `coverage_go_branches.measure`, logging its call.

    Returns:
        The planted line.

    Raises:
        go_toolchain.GoRefusedError: the row names go-branches in
            STUB_FAIL.

    """
    with Path(os.environ["STUB_LOG"]).open("a") as log:
        log.write(f"measured task={os.environ.get('MISE_TASK_NAME', '')}\n")
    if os.environ.get("STUB_FAIL") == "go-branches":
        raise go_toolchain.GoRefusedError(
            "planted: go-branches refused", ["its detail"]
        )
    return "go-branches 80.0"


# `mise tasks ls --hidden --json`: the planted test task, where there is
# one; a mise that cannot answer where the row says so.
MISE = f"""\
#!{sys.executable}
import os, sys
TEST = '[{{"name": "test", "run": ["pytest"]}}]'
if sys.argv[1:] == ["tasks", "ls", "--hidden", "--json"] and not os.environ.get(
    "STUB_MISE_FAILS"
):
    print(TEST if os.environ.get("STUB_TEST") else "[]")
    sys.exit(0)
print("mise ERROR could not load the config", file=sys.stderr)
sys.exit(1)
"""


class Planted:
    """A git tree, the two measurements stood in for, and a stub mise."""

    def __init__(
        self,
        tmp_path: Path,
        track: support.Track,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Plant the tree and the stand-ins, and run from the tree under no task."""
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.log = tmp_path / "calls.log"
        self.monkeypatch = monkeypatch
        self.track = track
        monkeypatch.setattr(coverage_go_branches, "measure", go_branches)
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "mise").write_text(MISE)
        (bin_dir / "mise").chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("STUB_LOG", str(self.log))
        monkeypatch.setenv("ORG_FINDINGS", "")
        # Recorded first, so the name `main` defaults is undone.
        monkeypatch.setenv("MISE_TASK_NAME", "")
        monkeypatch.delenv("MISE_TASK_NAME")
        monkeypatch.chdir(self.tree)
        monkeypatch.setattr(coverage_measure, "lines", measure)

    def files(self, *names: str) -> None:
        """Plant and track `names` in the tree."""
        for name in names:
            (self.tree / name).write_text("planted\n")
        self.track(self.tree)

    def calls(self) -> list[str]:
        """Read the measurements' log.

        Returns:
            One line per call, in order.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def floor(self) -> str | None:
        """Read the tree's floor file.

        Returns:
            Its text, or None when there is none.

        """
        path = self.tree / ".coverage-floor"
        return path.read_text() if path.exists() else None


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, track, monkeypatch)


def said(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command and read what it printed.

    Returns:
        The status, stdout and stderr.

    """
    status = launcher.ended(lambda: coverage_adopt.main(list(argv)))
    out, err = capfd.readouterr()
    return status, out, err


def logged(script: str, *args: str, discover: bool = False) -> str:
    """Render one log line the stubs write.

    Returns:
        The line, the step's label first, as the scripts are called.

    """
    named = " ".join(["coverage:adopt", *args])
    return f"{script} {named} discover={'1' if discover else ''} task=coverage:adopt"


@pytest.fixture
def started(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Planted:
    """Run the `start` step first: `write` meets the tree the task gives it.

    Returns:
        The row's Planted, its floor the empty one `start` leaves.

    """
    monkeypatch.setenv("STUB_TEST", "1")
    assert said(capfd, "start") == (0, "", "")
    return planted


WRONG = [[], ["adopt"]]
PROBED = logged("coverage-measure", "probe", discover=True)
ALL = logged("coverage-measure", discover=True)
PGRX = logged("coverage-measure", "pgrx")
GO_BRANCHES = "measured task=coverage:adopt"


def test_start_without_a_test_task_is_red_and_creates_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No `test` task: refused by name, with the command that measures."""
    planted.files("helper.py")
    want = (
        1,
        "",
        (
            "coverage:adopt: no test task — adoption measures the repository's own"
            " test run;\n"
            '  define one whose test command runs through "${ORG_PYTHON:?'
            '${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" measured\n'
        ),
    )
    assert (want, None) == (said(capfd, "start"), planted.floor())


def test_start_without_mise_is_red_by_the_readers_words(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mise on PATH: the reader's words, never "no test task" (#2677)."""
    monkeypatch.setenv("STUB_TEST", "1")
    monkeypatch.setenv("PATH", "")
    status, out, err = said(capfd, "start")
    assert (status, out, planted.floor()) == (1, "", None)
    assert err == (
        "coverage:adopt: mise is not on PATH, so 'mise tasks ls --hidden --json'"
        " cannot say which tasks exist\n"
    )


def test_start_with_a_mise_that_cannot_answer_is_red_by_its_words(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mise that cannot list the tasks: red in its words, not "no test task"."""
    monkeypatch.setenv("STUB_TEST", "1")
    monkeypatch.setenv("STUB_MISE_FAILS", "1")
    want = (
        1,
        "",
        (
            "coverage:adopt: 'mise tasks ls --hidden --json' failed (exit 1): mise"
            " ERROR could not load the config\n"
        ),
    )
    assert (want, None) == (said(capfd, "start"), planted.floor())


def test_start_leaves_an_empty_floor_to_measure(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree with a `test` task and no floor gets an empty one (#1667)."""
    monkeypatch.setenv("STUB_TEST", "1")
    assert (said(capfd, "start"), planted.floor()) == ((0, "", ""), "")


def test_start_keeps_a_floor_the_tree_has(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing floor is left as it stands; `write` re-derives it."""
    monkeypatch.setenv("STUB_TEST", "1")
    (planted.tree / ".coverage-floor").write_text("kept\n")
    assert (said(capfd, "start"), planted.floor()) == ((0, "", ""), "kept\n")


def test_write_with_nothing_measurable_says_so_and_writes_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The probe names no leg: nothing to measure, and only the probe ran."""
    planted.files("README.md")
    want = (
        0,
        (
            "coverage:adopt: no measurable language (go.mod, Cargo.toml, tracked"
            " *.py with a test task, package.json with vitest, or a floor recording"
            " its legs), nothing to measure\n"
        ),
        "",
    )
    assert (said(capfd, "write"), planted.calls(), planted.floor()) == (
        want,
        [PROBED],
        None,
    )


def test_write_derives_the_floor_from_every_leg(
    started: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Python tree: the legs, measured with discovery, written as the floor."""
    started.files("helper.py")
    monkeypatch.setenv("STUB_PROBE", "python")
    monkeypatch.setenv("STUB_LEGS", "python 90.0\npython-branches 85.0")
    want = (
        0,
        (
            "coverage-floor: wrote .coverage-floor: python 88.0 (measured 90.0),"
            " python-branches 83.0 (measured 85.0)\n"
        ),
        "",
    )
    assert (said(capfd, "write"), started.calls()) == (want, [PROBED, ALL, PGRX])
    floor = started.floor() or ""
    assert "python 88.0\n" in floor
    # The derivation is recorded as this step's (#1872).
    assert "\n# derived: coverage:adopt\n" in floor, floor


def test_write_adds_each_pgrx_major(
    started: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pgrx selector's lines join the legs (#1656)."""
    started.files("helper.py")
    monkeypatch.setenv("STUB_PROBE", "python")
    monkeypatch.setenv("STUB_LEGS", "python 90.0")
    monkeypatch.setenv("STUB_PGRX", "pgrx-pg17 95.0\n")
    status, out, _ = said(capfd, "write")
    assert (status, out) == (
        0,
        (
            "coverage-floor: wrote .coverage-floor: python 88.0 (measured 90.0),"
            " pgrx-pg17 90 (measured 95.0)\n"
        ),
    )


def test_write_without_the_nightly_writes_no_rust_branches_line(
    started: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo.toml with no FUZZ_TOOLCHAIN: said, and the selector never runs."""
    started.files("Cargo.toml")
    monkeypatch.setenv("STUB_PROBE", "rust")
    monkeypatch.setenv("STUB_LEGS", "rust 90.0")
    status, out, _ = said(capfd, "write")
    assert (status, out, started.calls()) == (
        0,
        (
            "coverage:adopt: no FUZZ_TOOLCHAIN declared, so no rust-branches line"
            " (branch coverage needs the dated nightly)\n"
            "coverage-floor: wrote .coverage-floor: rust 88.0 (measured 90.0)\n"
        ),
        [PROBED, ALL, PGRX],
    )


def test_write_with_the_nightly_adds_the_rust_branches_line(
    started: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo.toml and FUZZ_TOOLCHAIN: the rust-branches line is measured (#1359)."""
    started.files("Cargo.toml")
    monkeypatch.setenv("STUB_PROBE", "rust")
    monkeypatch.setenv("STUB_LEGS", "rust 90.0")
    monkeypatch.setenv("FUZZ_TOOLCHAIN", "nightly-2026-11-01")
    status, out, _ = said(capfd, "write")
    assert (status, out, started.calls()) == (
        0,
        (
            "coverage-floor: wrote .coverage-floor: rust 88.0 (measured 90.0),"
            " rust-branches 75.0 (measured 77.0)\n"
        ),
        [PROBED, ALL, PGRX, logged("coverage-measure", "rust-branches")],
    )


def test_write_adds_the_go_branches_line_where_go_mod_is(
    started: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Go tree: gobco's line is measured beside the legs (#1546)."""
    started.files("go.mod")
    monkeypatch.setenv("STUB_PROBE", "go")
    monkeypatch.setenv("STUB_LEGS", "go 95.0")
    status, out, _ = said(capfd, "write")
    assert (status, out, started.calls()) == (
        0,
        (
            "coverage-floor: wrote .coverage-floor: go 90 (measured 95.0),"
            " go-branches 78.0 (measured 80.0)\n"
        ),
        [PROBED, ALL, PGRX, GO_BRANCHES],
    )


@pytest.mark.parametrize(
    "failure",
    [
        ("probe", 3, [PROBED], "planted: probe refused\n"),
        ("all", 3, [PROBED, ALL], "planted: all refused\n"),
        ("pgrx", 3, [PROBED, ALL, PGRX], "planted: pgrx refused\n"),
        (
            "go-branches",
            1,
            [PROBED, ALL, PGRX, GO_BRANCHES],
            "planted: go-branches refused\n  its detail\n",
        ),
    ],
)
def test_a_failing_measurement_is_the_steps_status_and_writes_nothing(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    failure: tuple[str, int, list[str], str],
) -> None:
    """A failed measurement ends the step in its words and with its status."""
    failing, status, ran, words = failure
    planted.files("go.mod")
    monkeypatch.setenv("STUB_PROBE", "go")
    monkeypatch.setenv("STUB_LEGS", "go 95.0")
    monkeypatch.setenv("STUB_FAIL", failing)
    assert (said(capfd, "write"), planted.calls(), planted.floor()) == (
        (status, "", f"{coverage_adopt.LABEL}: {words}"),
        ran,
        None,
    )


def test_a_git_that_cannot_answer_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether Cargo.toml is tracked is never read as absent (#2013)."""
    planted.files("helper.py")
    monkeypatch.setenv("STUB_PROBE", "python")
    monkeypatch.setenv("STUB_LEGS", "python 90.0")
    monkeypatch.setenv("GIT_DIR", str(planted.tree / "nowhere"))
    status, out, err = said(capfd, "write")
    assert (status, out, planted.floor()) == (1, "", None)
    assert err.startswith(
        f"{coverage_adopt.LABEL}: git could not say whether Cargo.toml is tracked"
        f" (exit {support.GIT_FATAL}): fatal: not a git repository"
    )


def test_the_task_mise_named_is_kept(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under mise the step reports as its own task, and its scripts inherit it."""
    planted.files("README.md")
    monkeypatch.setenv("MISE_TASK_NAME", "coverage:adopt:write")
    said(capfd, "write")
    assert planted.calls() == [
        PROBED.replace("=coverage:adopt", "=coverage:adopt:write")
    ]


def test_a_step_must_be_named(capfd: pytest.CaptureFixture[str]) -> None:
    """No step, or another word: argparse's usage, status 2."""
    for argv in WRONG:
        with pytest.raises(SystemExit) as stopped:
            coverage_adopt.main(argv)
        assert stopped.value.code == support.USAGE
    _, err = capfd.readouterr()
    assert err.count("usage: belt coverage-adopt [-h] {start,write}") == len(WRONG)


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog, its description, and its one argument (#1872)."""
    with pytest.raises(SystemExit) as ended:
        coverage_adopt.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt coverage-adopt [-h] {start,write}"
        " coverage:adopt's steps either side of the repository's test "
    ), said
