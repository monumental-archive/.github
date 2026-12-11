"""Table tests for belt/gitleaks.py, lint:gitleaks' command (#2706).

gitleaks reads the history through git, so a tree that is not a
repository is the task's skip. A row per branch, calling the command's
`main` in this process as the launcher ends it: no repository skips
with gitleaks never started; gitleaks is started once over the history
with the task's arguments, and its red is the command's own status (a
recorded start: a planted key in this file would be a key in the
canon's own history, which lint:gitleaks reads); the belt's real
gitleaks on a clean history is its 0.

The rows that run gitleaks use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import gitleaks, launcher, tool_run
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# gitleaks' status for a leak found.
EXIT_LEAK = 1


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task("lint:gitleaks")


pytestmark = pytest.mark.usefixtures("_task")


def committed(tree: Path, text: str, track: support.Track) -> None:
    """Commit one file holding the text, as the harness's identity."""
    (tree / "a.txt").write_text(text)
    track(tree)
    subprocess.run(
        ["git", "-C", str(tree), "commit", "-qm", "planted"],
        env=support.environment(),
        check=True,
    )


def test_no_repository_is_the_task_s_skip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No history to scan: the task's own line, 0, gitleaks unstarted."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.chdir(tmp_path)
    assert (launcher.ended(lambda: gitleaks.main([])), capfd.readouterr()) == (
        0,
        ("lint:gitleaks: not a git repository, skipped\n", ""),
    )


def test_gitleaks_red_is_the_command_s_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """Started once over the history, redacted; its red is the command's."""
    started: list[list[str]] = []

    def run(command: list[str]) -> int:
        started.append(command)
        return EXIT_LEAK

    monkeypatch.setattr(tool_run, "run", run)
    committed(tmp_path, "hello\n", track)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == EXIT_LEAK
    assert started == [["gitleaks", "git", "--redact", "--no-banner", "."]]


def test_a_clean_history_is_the_real_gitleaks_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """The belt's gitleaks over a history with no secret: 0."""
    support.tool("gitleaks")
    committed(tmp_path, "hello\n", track)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == 0


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        gitleaks.main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith("usage: belt gitleaks")


def test_no_gitleaks_is_one_line_and_127(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """A belt with no gitleaks: the task's one line, 127, no traceback."""
    committed(tmp_path, "hello\n", track)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.chdir(tmp_path)
    assert (launcher.ended(lambda: gitleaks.main([])), capfd.readouterr()) == (
        127,
        ("", "lint:gitleaks: gitleaks: No such file or directory\n"),
    )
