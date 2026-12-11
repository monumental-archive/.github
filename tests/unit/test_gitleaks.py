"""Table tests for belt/gitleaks.py, lint:gitleaks' command (#2706).

gitleaks reads the history through git, so a tree that is not a
repository is the task's skip. A row per branch, calling the command's
`main` in this process as the launcher ends it: no repository skips
with gitleaks never started; gitleaks is started once over the
checked-out history with the task's arguments, and its red is the
command's own status; the belt's real gitleaks finds a key committed
in HEAD's history, and not one committed only on another ref (another
branch's commit never reds this one's gate, #2706); a clean history is
its 0. The planted key is built from pieces as the row runs: a key
written whole in this file would be a key in the canon's own history.

The rows that run gitleaks use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import gitleaks, launcher, tool_run
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# gitleaks' status for a leak found.
EXIT_LEAK = 1
# An AWS access key id, the shape gitleaks' aws-access-token rule reads,
# joined at run time so no file holds it whole.
KEY = "aws_key = " + "AKIA" + "QYLPMN5HHHFPZAM2" + "\n"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task("lint:gitleaks")


pytestmark = pytest.mark.usefixtures("_task")


def git(tree: Path, *args: str) -> None:
    """Run git in the tree, as the harness's identity, checked."""
    subprocess.run(
        ["git", "-C", str(tree), *args], env=support.environment(), check=True
    )


def committed(tree: Path, text: str, track: support.Track) -> None:
    """Commit one file holding the text, as the harness's identity."""
    (tree / "a.txt").write_text(text)
    track(tree)
    git(tree, "commit", "-qm", "planted")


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
    started = []

    def run(command: list[str]) -> int:
        started.append(command)
        return EXIT_LEAK

    monkeypatch.setattr(tool_run, "run", run)
    committed(tmp_path, "hello\n", track)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == EXIT_LEAK
    assert started == [
        ["gitleaks", "git", "--redact", "--no-banner", "--log-opts=HEAD", "."]
    ]


def test_a_key_in_head_s_history_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """A key committed and then removed is still in history: gitleaks' 1."""
    support.tool("gitleaks")
    committed(tmp_path, KEY, track)
    committed(tmp_path, "hello\n", track)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == EXIT_LEAK


def test_a_key_only_on_another_ref_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """Another branch's commit is not this history: 0."""
    support.tool("gitleaks")
    committed(tmp_path, "hello\n", track)
    git(tmp_path, "checkout", "-qb", "side")
    committed(tmp_path, KEY, track)
    git(tmp_path, "checkout", "-q", "-")
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: gitleaks.main([])) == 0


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
