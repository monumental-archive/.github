"""Table tests for belt/gitleaks.py, lint:gitleaks' command (#2706).

gitleaks reads the history through git and exits 0 when git fails, so
a history git cannot walk is the command's refusal. A row per branch,
calling the command's `main` in this process as the launcher ends it:
each history a real git cannot walk (no repository, a configuration it
refuses, a branch or a parent commit whose object is gone) is refused in
git's words with gitleaks never started; a branch with no commit is the
skip; gitleaks is started once over the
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


# What a git that cannot name HEAD's branch is refused with.
UNSAID = "lint:gitleaks: git could not say whether HEAD is on a branch (exit 128)"


@pytest.fixture
def refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> Callable[[], str]:
    """Run the command in the row's tree, where gitleaks must not be started.

    Returns:
        The runner: asserts the red, and returns what it wrote to stderr.

    """
    started: list[list[str]] = []

    def start(command: list[str]) -> int:
        started.append(command)
        return 0

    def run() -> str:
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
        monkeypatch.setattr(tool_run, "run", start)
        monkeypatch.chdir(tmp_path)
        status = launcher.ended(lambda: gitleaks.main([]))
        out, err = capfd.readouterr()
        assert (status, out, started) == (1, "", [])
        return err

    return run


def test_no_repository_is_refused(refused: Callable[[], str]) -> None:
    """No history to scan is not a clean one (#2803)."""
    assert refused() == (
        f"{UNSAID}: fatal: not a git repository (or any of the parent"
        " directories): .git\n"
    )


def test_a_repository_git_refuses_to_read_is_refused(
    tmp_path: Path, refused: Callable[[], str], track: support.Track
) -> None:
    """A broken configuration: git's words, never "not a repository" (#2803)."""
    committed(tmp_path, KEY, track)
    (tmp_path / ".git" / "config").write_text("[broken\n")
    assert refused() == f"{UNSAID}: fatal: bad config line 1 in file .git/config\n"


def test_a_branch_whose_commit_is_gone_is_refused(
    tmp_path: Path, refused: Callable[[], str], track: support.Track
) -> None:
    """HEAD's ref names no object: gitleaks scanned nothing, green (#2803)."""
    committed(tmp_path, KEY, track)
    git(tmp_path, "checkout", "-qb", "side")
    (tmp_path / ".git" / "refs" / "heads" / "side").write_text("1" * 40 + "\n")
    assert refused().startswith(
        "lint:gitleaks: git could not say whether refs/heads/side has a commit"
        " (exit 128): fatal: "
    )


def test_a_history_with_a_commit_gone_is_refused(
    tmp_path: Path, refused: Callable[[], str], track: support.Track
) -> None:
    """HEAD is there and its parent is not: nothing was scanned, green (#2803)."""
    committed(tmp_path, KEY, track)
    parent = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        env=support.environment(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    committed(tmp_path, "hello\n", track)
    (tmp_path / ".git" / "objects" / parent[:2] / parent[2:]).unlink()
    said = refused()
    assert said.startswith(
        "lint:gitleaks: git could not walk HEAD's history (exit 128): error:"
    )
    assert "fatal: Failed to traverse parents of commit " in said
    assert said.count("lint:gitleaks") == 1


def test_a_branch_with_no_commit_is_skipped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No history is not a fault: the skip by name, gitleaks unstarted (#2803)."""
    git(tmp_path, "init", "-q")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.chdir(tmp_path)
    assert (launcher.ended(lambda: gitleaks.main([])), capfd.readouterr()) == (
        0,
        ("lint:gitleaks: no commits, skipped\n", ""),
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


def test_help_names_the_command_and_what_it_does(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help`: the command, the first line of its docstring, exit 0."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        gitleaks.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gitleaks [-h]\n\n"
            "lint:gitleaks: a secret scan of the checked-out history, at commit"
            " depth.\n\n"
            "options:\n  -h, --help  show this help message and exit\n"
        ),
        "",
    )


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
