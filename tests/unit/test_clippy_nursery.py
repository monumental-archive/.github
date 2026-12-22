"""Table tests for audit:clippy-nursery (#2931).

Each row plants a stub `clippy-driver`, alone on PATH, that answers
`--version` and `-W help` as the row says, and a ladder of three named
lints, then asserts the exit status and every line printed: no
clippy-driver, one that fails, help with no nursery group (each red by
name), a nursery lint the ladder does not name, a named lint that is
not in the group, both at once, and everything named, a lint named off
included. The help is laid out as clippy 0.1.100 prints it: the group's
line, its lints' names in dashes, between other groups that hold lints
of their own. Every row calls the command's `main` in this process,
ended as the launcher ends it.
"""

import sys
from typing import TYPE_CHECKING

import pytest

from belt import clippy_ladder, clippy_nursery, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "audit:clippy-nursery"
VERSION = "clippy 0.1.100 (20ddd01716 2026-11-25)"
UNNAMED = [
    f"{TASK}: {VERSION} has nursery lints the ladder does not name:",
    "  new_lint",
    "  other_lint",
    (
        "  read each one's page and probe its remedy on a real tree, then name it in"
        " belt/clippy_ladder.py: on in NURSERY, or off with its reason in NURSERY_OFF"
    ),
]
ABSENT = [
    f"{TASK}: the ladder names lints {VERSION} does not have in nursery:",
    "  use_self",
    "  while_float",
    ("  clippy promoted, moved or removed each: take it out of belt/clippy_ladder.py"),
]


@pytest.fixture
def _task(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every row as the task does, under a ladder of two lints on and one off."""
    as_task(TASK)
    monkeypatch.setattr(clippy_ladder, "NURSERY", ("while_float", "use_self"))
    monkeypatch.setattr(clippy_ladder, "NURSERY_OFF", {"doc_link_code": "a reason"})


pytestmark = pytest.mark.usefixtures("_task")


class Clippy:
    """A stub `clippy-driver`, alone on PATH."""

    def __init__(self, directory: Path) -> None:
        """Name where the stub goes."""
        self.path = directory / "clippy-driver"

    def lists(self, *lints: str) -> None:
        """Make its nursery group hold these lints, as clippy spells them."""
        group = ", ".join(f"clippy::{lint}" for lint in lints)
        self.answers(
            "Lint groups loaded by this crate:\n\n"
            f"{'name':>45}  sub-lints\n"
            f"{'----':>45}  ---------\n"
            f"{'clippy::complexity':>45}  clippy::bind-instead-of-map\n"
            f"{'clippy::nursery':>45}  {group}\n"
            f"{'clippy::pedantic':>45}  clippy::inline-always\n"
        )

    def answers(self, described: str, status: int = 0) -> None:
        """Make `-W help` print this and exit with this."""
        self.path.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            'if sys.argv[1:] == ["--version"]:\n'
            f"    print({VERSION!r})\n"
            'elif sys.argv[1:] == ["-W", "help"]:\n'
            f"    sys.stdout.write({described!r})\n"
            f"    sys.stderr.write({'it broke' if status else ''!r})\n"
            f"    sys.exit({status})\n"
            "else:\n"
            "    sys.exit(9)\n"
        )
        self.path.chmod(0o755)


@pytest.fixture
def clippy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Clippy:
    """Give each row a PATH that holds its stub alone.

    Returns:
        The row's Clippy, not yet written.

    """
    monkeypatch.setenv("PATH", str(tmp_path))
    return Clippy(tmp_path)


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, list[str]]:
    """Run the command under the planted clippy.

    Returns:
        Its status, its stdout and its stderr's lines.

    """
    status = launcher.ended(lambda: clippy_nursery.main([]))
    out, err = capfd.readouterr()
    return status, out, err.splitlines()


@pytest.mark.usefixtures("clippy")
def test_no_clippy_is_red(capfd: pytest.CaptureFixture[str]) -> None:
    """No clippy-driver to ask: red by name."""
    said = f"{TASK}: clippy-driver --version cannot start: No such file or directory"
    assert run(capfd) == (1, "", [said])


def test_a_failing_clippy_is_red(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """`-W help` exits non-zero: red, its status and its words given."""
    clippy.answers("", 3)
    said = [f"{TASK}: clippy-driver -W help exited 3", "  it broke"]
    assert run(capfd) == (1, "", said)


def test_help_with_no_nursery_group_is_red(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """Help this does not read: red, never an empty group held as true."""
    clippy.answers("\nclippy::pedantic  clippy::nursery\n")
    said = f"{TASK}: clippy-driver -W help lists no clippy::nursery group"
    assert run(capfd) == (1, "", [said])


def test_an_unnamed_nursery_lint_is_red(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """Lints the group has and the ladder does not name: red, sorted."""
    clippy.lists("use-self", "other-lint", "while-float", "new-lint", "doc-link-code")
    assert run(capfd) == (1, "", UNNAMED)


def test_a_named_lint_not_in_nursery_is_red(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """Lints the ladder names and the group does not have: red, sorted."""
    clippy.lists("doc-link-code")
    assert run(capfd) == (1, "", ABSENT)


def test_a_lint_named_off_and_not_in_nursery_is_red(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lint named off leaves the list as one named on does."""
    clippy.lists("use-self", "while-float")
    said = [ABSENT[0], "  doc_link_code", ABSENT[-1]]
    assert run(capfd) == (1, "", said)


def test_both_directions_are_said_in_one_run(
    clippy: Clippy, capfd: pytest.CaptureFixture[str]
) -> None:
    """One finding does not hide the other (#2500)."""
    clippy.lists("new-lint", "other-lint", "doc-link-code")
    assert run(capfd) == (1, "", UNNAMED + ABSENT)


def test_every_lint_named_passes(
    clippy: Clippy, flushed: Callable[[], support.Flushed]
) -> None:
    """The same lints both ways, one of them off: the count, flushed."""
    clippy.lists("doc-link-code", "use-self", "while-float")
    out = flushed()
    assert launcher.ended(lambda: clippy_nursery.main([])) == 0
    said = f"{TASK}: every one of the 3 nursery lints of {VERSION} is named\n"
    assert out.getvalue() == said
    assert out.at[-1] == said


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """A file handed it: argparse's exit 2, usage and error."""
    with pytest.raises(SystemExit) as ended:
        clippy_nursery.main(["x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt clippy-nursery [-h]",
        "belt clippy-nursery: error: unrecognized arguments: x",
    ]


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage line and the description, as argparse prints them."""
    with pytest.raises(SystemExit) as ended:
        clippy_nursery.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "usage: belt clippy-nursery [-h]"
    assert lines[2] == (
        "Hold the ladder's nursery lints against the toolchain's clippy"
    )
