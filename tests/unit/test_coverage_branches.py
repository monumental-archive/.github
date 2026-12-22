"""`belt coverage-branches` in this process: the Rust branch floor (#1359).

`main` is called itself (#1872), in a tree the row makes and tracks:
the floor is read for real from the working directory, and
`coverage_measure.lines` is a stand-in that records its arguments and
answers the row's measurement (#2444). The task's file is this one
command (#2706), so its skips are rows here. The rows that run the task
file on stub tools are tests/repo/test_coverage_branches.py's.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_branches, coverage_measure, findings, launcher
from belt.skipped import Skip
from tests.support.coverage_branches import BRANCH, MAIN, SKIP, TASK

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

# The words a planted refusal of the measurement carries.
PLANTED = "planted refusal"


class Measured:
    """A planted floor and a stand-in measurement, from the working directory."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Run from `tmp_path`, with nothing measured yet."""
        self.calls: list[list[str]] = []
        self.out = ""
        self.status = 0
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(coverage_measure, "lines", self.measure)

    def measure(self, label: str, selector: str) -> list[str]:
        """Stand in for `coverage_measure.lines`.

        Returns:
            The row's measurement, as lines.

        Raises:
            findings.RefusedError: the row's status, when it is not 0.

        """
        self.calls.append([label, selector])
        if self.status:
            raise findings.RefusedError(PLANTED, status=self.status)
        return self.out.splitlines()

    def run(self, floor: str | None, out: str) -> tuple[int, list[list[str]]]:
        """Plant `floor` (none for None), measure `out`, and call `main`.

        Returns:
            The status, and each measurement's argv.

        """
        if floor is not None:
            Path(".coverage-floor").write_text(floor)
        self.out = out
        return launcher.ended(lambda: coverage_branches.main([])), self.calls


@pytest.fixture
def measured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Measured:
    """Give each row its own Measured, running as the audit in a Rust tree.

    Returns:
        The row's Measured.

    """
    as_task(TASK)
    (tmp_path / "Cargo.toml").write_text("[workspace]\n")
    track(tmp_path)
    return Measured(tmp_path, monkeypatch)


ASKED = [[TASK, "rust-branches"]]
NO_FIGURE = (
    f"{TASK}: the measurement printed no rust-branches figure — a check that"
    " reads nothing must not pass\n"
)


@pytest.mark.parametrize(
    ("out", "figure"),
    [("rust-branches 75.5\n", "75.5"), ("rust-branches 70.0\n", "70.0")],
)
def test_a_figure_at_or_above_holds(
    out: str, figure: str, measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """At the floor holds, as above it does: the floor is the least it may be."""
    assert measured.run(MAIN + BRANCH, out) == (0, ASKED)
    assert capfd.readouterr() == (
        f"{TASK}: rust-branches holds its floor 70.0 ({figure}%)\n",
        "",
    )


def test_below_the_floor_is_red_by_name(
    measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """One tenth below: red, naming the leg, the figure and the floor."""
    assert measured.run(MAIN + BRANCH, "rust-branches 69.9\n") == (1, ASKED)
    assert capfd.readouterr() == (
        "",
        f"{TASK}: rust-branches: 69.9% is below its derived floor 70.0%\n",
    )


@pytest.mark.parametrize(
    "out",
    [
        "",
        "rust-branches\n",
        "rust 75.5\n",
        "rust-branches lots\n",
        "rust-branches NaN\n",
    ],
)
def test_no_figure_is_red(
    out: str, measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing, the leg alone, another leg's line, or no number: no figure read."""
    assert measured.run(MAIN + BRANCH, out) == (1, ASKED)
    assert capfd.readouterr() == ("", NO_FIGURE)


@pytest.mark.parametrize("floor", [MAIN, None], ids=["no line", "no floor"])
def test_no_line_skips_and_measures_nothing(
    floor: str | None, measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """A floor with no rust-branches line, or none: skipped by name, nothing run."""
    assert measured.run(floor, "rust-branches 75.5\n") == (0, [])
    assert capfd.readouterr() == (SKIP, "")


def test_no_cargo_toml_skips_and_measures_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tree that tracks no Cargo.toml has no Rust branch to measure (#2706)."""
    as_task(TASK)
    (tmp_path / "go.mod").write_text("module example.com/m\n")
    track(tmp_path)
    measured = Measured(tmp_path, monkeypatch)
    assert measured.run(MAIN + BRANCH, "rust-branches 75.5\n") == (0, [])
    assert capfd.readouterr() == (f"{TASK}: no Cargo.toml, skipped\n", "")


def test_a_floor_off_its_record_measures_nothing(
    measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """A typed line is refused by the floor's reader, before any measurement."""
    typed = MAIN + "# rust-branches measured: 72.0\nrust-branches 60.0\n"
    assert measured.run(typed, "rust-branches 75.5\n") == (1, [])
    out, err = capfd.readouterr()
    assert not out
    assert "rust-branches floor 60.0 disagrees with its own record" in err, err


def test_a_failed_measurement_is_red(
    measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """The measurement's status and words are the audit's; nothing is judged."""
    measured.status = 3
    assert measured.run(MAIN + BRANCH, "rust-branches 75.5\n") == (3, ASKED)
    assert capfd.readouterr() == ("", f"{TASK}: {PLANTED}\n")


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and its description, the docstring's first line (#1872)."""
    with pytest.raises(SystemExit) as ended:
        coverage_branches.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt coverage-branches [-h]"
        " Hold the Rust branch-coverage floor on the Monday cron (#1359). "
    ), said


def test_the_floor_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): the leg's floor, or either skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert coverage_branches.floor() == Skip("no Cargo.toml")
    (tmp_path / "Cargo.toml").write_text("")
    track(tmp_path)
    assert coverage_branches.floor() == Skip("no rust-branches line in .coverage-floor")
    (tmp_path / ".coverage-floor").write_text(MAIN + BRANCH)
    assert coverage_branches.floor() == Decimal("70.0")
