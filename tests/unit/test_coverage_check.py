"""`belt coverage-check` in this process: coverage:check's one command (#2706).

The measurement is a stand-in for `coverage_measure.upload`, so each row
asserts what the check decides of the floor and of the lines it was
handed, in a planted working directory (test_coverage_measure.py's
`Row`). The legs' own branches are test_coverage_measure.py's; the rows
that measure a whole planted tree are tests/repo/test_coverage_tasks.py's.
"""

from decimal import Decimal
from typing import TYPE_CHECKING

import pytest

from belt import coverage_check, coverage_floor, coverage_measure, launcher
from tests.unit.test_coverage_measure import Row

if TYPE_CHECKING:
    from pathlib import Path

TASK = "coverage:check"
UPLOAD = f"{TASK}: upload /reports/coverage.txt"


@pytest.fixture
def row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> Row:
    """Give each row its own planted directory.

    Returns:
        The row.

    """
    return Row(tmp_path, monkeypatch, capfd)


@pytest.fixture
def go_floor() -> str:
    """Derive a floor for the go leg alone, measured 92.0.

    Returns:
        The file's text.

    """
    return coverage_floor.render({"go": coverage_floor.fresh(Decimal("92.0"))}, "v1")


class Uploads:
    """Stand in for `upload`: count the calls, answer the row's lines."""

    def __init__(self, *lines: str) -> None:
        """Hold the lines."""
        self.lines = list(lines)
        self.calls = 0

    def __call__(self, _leg: coverage_measure.Leg) -> list[str]:
        """Answer the lines.

        Returns:
            The row's lines.

        """
        self.calls += 1
        return self.lines


def checked(row: Row, floor: str | None, *lines: str) -> tuple[int, str, str, int]:
    """Plant `floor` (none for None), measure `lines`, and run the command.

    Returns:
        The status, the two streams, and how many measurements ran.

    """
    if floor is not None:
        (row.tree / ".coverage-floor").write_text(floor)
    uploads = Uploads(*lines)
    row.monkeypatch.setattr(coverage_measure, "upload", uploads)
    row.monkeypatch.setenv("MISE_TASK_NAME", TASK)
    row.capfd.readouterr()
    status = launcher.ended(lambda: coverage_check.main([]))
    out, err = row.capfd.readouterr()
    return status, out, err, uploads.calls


def test_no_floor_skips_unmeasured(row: Row) -> None:
    """No .coverage-floor: coverage:check's skip line, nothing measured."""
    assert checked(row, None, "go 95.0", UPLOAD) == (
        0,
        f"{TASK}: no .coverage-floor, skipped\n",
        "",
        0,
    )


def test_a_directory_named_as_the_floor_is_no_floor(row: Row) -> None:
    """The floor is a file: a directory of its name skips, as no floor does."""
    (row.tree / ".coverage-floor").mkdir()
    assert checked(row, None, "go 95.0", UPLOAD) == (
        0,
        f"{TASK}: no .coverage-floor, skipped\n",
        "",
        0,
    )


def test_a_floor_off_its_record_is_refused_unmeasured(row: Row) -> None:
    """A floor that does not hold to its law is red before anything runs."""
    status, out, err, calls = checked(row, "go 90.0\n", "go 95.0", UPLOAD)
    assert (status, out, calls) == (1, "", 0)
    assert err.startswith(f"{TASK}: .coverage-floor records no `legs:` line"), err


def test_each_leg_is_held_and_the_upload_printed_last(row: Row, go_floor: str) -> None:
    """Each leg's line is the floor's to say; the leg lines are not printed."""
    assert checked(row, go_floor, "go 95.0", UPLOAD) == (
        0,
        f"{TASK}: go leg holds its floor 90 (95.0%)\n{UPLOAD}\n",
        "",
        1,
    )


def test_below_the_floor_is_red_and_uploads_nothing(row: Row, go_floor: str) -> None:
    """A leg under its floor is red by name, and no upload line is printed."""
    assert checked(row, go_floor, "go 89.9", UPLOAD) == (
        1,
        "",
        f"{TASK}: go: 89.9% is below its derived floor 90%\n",
        1,
    )


def test_outside_mise_a_finding_is_the_checks_own(row: Row, go_floor: str) -> None:
    """No task named by mise: the finding is still coverage:check's (#1934)."""
    (row.tree / ".coverage-floor").write_text(go_floor)
    row.monkeypatch.setattr(coverage_measure, "upload", Uploads("go 89.9", UPLOAD))
    row.monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    status = launcher.ended(lambda: coverage_check.main([]))
    assert (status, row.capfd.readouterr()) == (
        1,
        ("", f"{TASK}: go: 89.9% is below its derived floor 90%\n"),
    )


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and its description, the docstring's first line."""
    with pytest.raises(SystemExit) as ended:
        coverage_check.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt coverage-check [-h] Hold the gate's coverage measurement"
        " to the committed floor (#652, #2706). "
    ), said
