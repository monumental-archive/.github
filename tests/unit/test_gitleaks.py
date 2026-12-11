"""Table tests for belt/gitleaks.py, lint:gitleaks' command (#2706).

gitleaks reads the history through git, so a tree that is not a
repository is the task's skip. A row per branch, calling the command's
`main` in this process as the launcher ends it: no repository skips
with gitleaks never started; a history with a planted key is the belt's
real gitleaks' red, its own status; a clean history is its 0.

The rows that run gitleaks use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import gitleaks, launcher
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# An AWS access key id, the shape gitleaks' aws-access-token rule reads.
KEY = "aws_key = AKIAQYLPMN5HHHFPZAM2\n"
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


@pytest.mark.parametrize(
    ("text", "status"), [(KEY, EXIT_LEAK), ("hello\n", 0)], ids=["leak", "clean"]
)
def test_gitleaks_status_is_the_command_s(
    text: str,
    status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> None:
    """A committed key is gitleaks' red; a clean history its 0."""
    support.tool("gitleaks")
    committed(tmp_path, text, track)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == status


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
