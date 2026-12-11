"""Table tests for belt/version_mirrors.py and belt/release_preview.py (#2706).

lint:version-mirrors (`stele derive bump --check`) and release:preview
(`stele derive version`) apply where a repository is versioned: it
tracks `.github/workflows/release.yml`. A row per branch, each in a
tree it makes, calling the command's `main` in this process as the
launcher ends it: no release.yml tracked, or one only on disk, is each
task's own skip; a belt with no stele is lint:version-mirrors' refusal
by name; and stele's own status is the command's, here the belt's real
stele refusing a repository with no commit, in its own words.

The rows that run stele use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING, Protocol

import pytest

from belt import launcher, release_preview, version_mirrors
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

RELEASE = ".github/workflows/release.yml"
COMMANDS = {
    "lint:version-mirrors": version_mirrors.main,
    "release:preview": release_preview.main,
}
SKIPS = {
    "lint:version-mirrors": "no release.yml, not a versioned repo",
    "release:preview": "no release.yml",
}


class Ran(Protocol):
    """A task's command, run in a repository with no commit."""

    def __call__(
        self, task: str, tracked: list[str], untracked: list[str] | None = None
    ) -> int:
        """Run the command; its status."""
        ...


@pytest.fixture
def ran(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Ran:
    """Give a row its task's command, run in a repository with no commit.

    Returns:
        The runner: the task, the files to track beside README.md and the
        files to leave untracked, in; the status as the launcher ends it,
        out.

    """

    def run(task: str, tracked: list[str], untracked: list[str] | None = None) -> int:
        as_task(task)
        for rel in ["README.md", *tracked]:
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("x: 1\n")
        track(tmp_path)
        for rel in untracked or []:
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("x: 1\n")
        monkeypatch.chdir(tmp_path)
        return launcher.ended(lambda: COMMANDS[task]([]))

    return run


@pytest.fixture
def no_stele(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave git alone on PATH: a row that starts stele ends in its absence."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))


@pytest.mark.usefixtures("no_stele")
@pytest.mark.parametrize("task", COMMANDS)
@pytest.mark.parametrize("untracked", [[], [RELEASE]], ids=["absent", "untracked"])
def test_no_release_yml_tracked_is_the_task_s_skip(
    task: str, untracked: list[str], ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not a versioned repository: the task's own line, 0, stele unstarted."""
    assert (ran(task, [], untracked), capfd.readouterr()) == (
        0,
        (f"{task}: {SKIPS[task]}, skipped\n", ""),
    )


@pytest.mark.usefixtures("no_stele")
def test_no_stele_is_refused_by_name(
    ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """A belt with no stele: lint:version-mirrors says so, 1."""
    assert (ran("lint:version-mirrors", [RELEASE]), capfd.readouterr()) == (
        1,
        ("", "lint:version-mirrors: stele missing from the belt\n"),
    )


@pytest.mark.usefixtures("no_stele")
def test_no_stele_is_release_preview_s_one_line_and_127(
    ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """release:preview names no refusal of its own: the start's one line."""
    assert (ran("release:preview", [RELEASE]), capfd.readouterr()) == (
        127,
        ("", "release:preview: stele: No such file or directory\n"),
    )


@pytest.mark.parametrize("task", COMMANDS)
def test_stele_s_status_is_the_command_s(
    task: str, ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """A repository with no commit: stele's own refusal and its 1."""
    support.tool("stele")
    status = ran(task, [RELEASE])
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert "malformed object name HEAD" in err


@pytest.mark.parametrize(
    ("main", "prog"),
    [
        (version_mirrors.main, "version-mirrors"),
        (release_preview.main, "release-preview"),
    ],
)
def test_an_argument_is_a_usage_error(
    main: Callable[[list[str]], int], prog: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The commands take none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith(f"usage: belt {prog}")
