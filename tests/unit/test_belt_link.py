"""Table tests for belt/belt_link.py, lint:belt-link's command (#1686, #2190).

The org hooks put a clone's belt link, its lock and its statement under
`.config/mise/`, and mise reads one lock per config directory, so the
belt claims that directory: a tracked file there is red by name. One
allowance (#2190): the canon, the tree tracking mise/config.toml, tracks
its own statement, `.config/mise/conf.d/belt-dir.toml`.

A row per branch, each in a tree it tracks, calling the command's
`main` in this process as the launcher ends it. Red rows assert the
whole message.
"""

from typing import TYPE_CHECKING

import pytest

from belt import belt_link, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

CLAIM = (
    "lint:belt-link: the belt's link and lock live in .config/mise/; a repository's\n"
    "  own config is mise.toml at its root. Tracked there:\n"
)
STATEMENT = ".config/mise/conf.d/belt-dir.toml"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task("lint:belt-link")


pytestmark = pytest.mark.usefixtures("_task")


type Lint = Callable[[list[str]], int]


@pytest.fixture
def lint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track) -> Lint:
    """Give a row the command, run in a tree holding mise.toml and the names.

    Returns:
        The runner: the names to track, in; the command's status, as the
        launcher ends it, out.

    """

    def run(names: list[str]) -> int:
        for rel in ["mise.toml", *names]:
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("[tools]\n")
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return launcher.ended(lambda: belt_link.main([]))

    return run


@pytest.mark.parametrize(
    ("names", "stray"),
    [
        ([".config/mise/config.toml"], ".config/mise/config.toml"),
        ([".config/mise/conf.d/x.toml"], ".config/mise/conf.d/x.toml"),
        (
            ["mise/config.toml", STATEMENT, ".config/mise/conf.d/x.toml"],
            ".config/mise/conf.d/x.toml",
        ),
        ([STATEMENT], STATEMENT),
    ],
    ids=["config", "conf-d", "canon-other", "not-canon-statement"],
)
def test_a_tracked_file_there_is_red_by_name(
    names: list[str], stray: str, lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Red by name; the statement is allowed only where mise/config.toml is."""
    status = lint(names)
    assert (status, capfd.readouterr()) == (1, ("", f"{CLAIM}  {stray}\n"))


def test_nothing_tracked_there_is_green(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The untracked links the hooks write are not the repository's."""
    track(tmp_path)
    conf = tmp_path / ".config" / "mise" / "conf.d"
    conf.mkdir(parents=True)
    (conf / "belt.toml").symlink_to(tmp_path / "belt.toml")
    (conf.parent / "mise.lock").symlink_to(tmp_path / "mise.lock")
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: belt_link.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        ("lint:belt-link: nothing tracked under .config/mise/\n", ""),
    )


def test_the_canon_tracking_its_statement_is_green(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """The tree tracking mise/config.toml may track belt-dir.toml (#2190)."""
    allowed = (
        "lint:belt-link: nothing tracked under .config/mise/"
        f" but the canon's statement, {STATEMENT}\n"
    )
    status = lint(["mise/config.toml", STATEMENT])
    assert (status, capfd.readouterr()) == (0, (allowed, ""))


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage, and the rule in one line."""
    with pytest.raises(SystemExit) as ended:
        belt_link.main(["--help"])
    assert ended.value.code == 0
    assert " ".join(capfd.readouterr().out.split()) == (
        "usage: belt belt-link [-h] lint:belt-link: nothing is tracked under"
        " .config/mise/ but the canon's statement."
        " options: -h, --help show this help message and exit"
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        belt_link.main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith("usage: belt belt-link")
