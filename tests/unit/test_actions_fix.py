"""Tests for belt/actions_fix.py, fix:actions' command (#2706, #3538).

arbitre runs for real, on a tree each row tracks, with nothing listening
where GitHub should be, so a row asks no network: a fix that needs none
is written, and what is left does not red the fixer (#2496); one that
needs GitHub does, but where the run is offline, which asks it nothing
(#3753). A stand-in holds the arguments and the files, and a status that
is no report's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import actions_fix, arbitre, launcher, tool_run

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from tests.support import shared as support

TASK = "fix:actions"
WORKFLOW = ".github/workflows/w.yml"
UNFIXED = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
IGNORED = "      - run: echo ok # arbitre ignore=template-injection\n"


@pytest.fixture
def workflow(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Track one workflow with an ignore over nothing, and stand in its tree.

    Returns:
        The workflow.

    """
    as_task(TASK)
    path = tmp_path / WORKFLOW
    path.parent.mkdir(parents=True)
    path.write_text(UNFIXED + IGNORED)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return path


def run() -> int:
    """Run the command, ended as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: actions_fix.main([]))


def test_a_fix_is_written_and_what_is_left_is_no_red(
    workflow: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The dead ignore goes; the floating label stays, reported, at 0."""
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GITHUB_TOKEN", "none")
    assert run() == 0
    assert "arbitre ignore" not in workflow.read_text()
    assert "runs-on: ubuntu-latest" in workflow.read_text()
    assert "[mutable-runner-label]" in capfd.readouterr().out


def test_a_lookup_nobody_answers_is_red(
    workflow: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tag that could not be looked up was not pinned, and it says so: 3."""
    workflow.write_text(f"{UNFIXED}      - uses: actions/checkout@v7\n")
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GITHUB_TOKEN", "none")
    monkeypatch.setenv("XDG_CACHE_HOME", str(workflow.parent / "cache"))
    assert run() == 3
    assert "actions/checkout@v7" in workflow.read_text()
    assert "lookups were skipped" in capfd.readouterr().err


def test_offline_the_same_tag_is_left_and_nothing_is_said_of_github(
    workflow: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No lookup is made, so none is skipped: the fix it has is written, at 0."""
    workflow.write_text(f"{UNFIXED}      - uses: actions/checkout@v7\n{IGNORED}")
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("XDG_CACHE_HOME", str(workflow.parent / "cache"))
    monkeypatch.setenv("MISE_OFFLINE", "1")
    assert run() == 0
    assert "actions/checkout@v7" in workflow.read_text()
    assert "arbitre ignore" not in workflow.read_text()
    assert "online" not in capfd.readouterr().err


@pytest.mark.parametrize(
    ("switch", "online"), [("1", "--no-online"), ("0", "--online=strict")]
)
def test_arbitre_is_online_unless_the_run_is_offline(
    switch: str, online: str, workflow: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The offline switch, set and not: the one flag that differs."""
    calls = []

    def over(command: list[str], files: list[str], _env: Mapping[str, str]) -> int:
        calls.append((command, files))
        return 0

    monkeypatch.setattr(tool_run, "over", over)
    monkeypatch.setenv("MISE_OFFLINE", switch)
    assert workflow.exists()
    assert run() == 0
    assert calls == [([*arbitre.COMMAND, online, "--fix"], [WORKFLOW])]


@pytest.mark.parametrize(("status", "ends"), [(0, 0), (1, 0), (2, 2), (3, 3)])
def test_arbitre_is_run_online_to_fix_and_only_its_failure_is_red(
    status: int, ends: int, workflow: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delivered config, the tracked files; 1 is a report, not a failure."""
    calls = []

    def over(command: list[str], files: list[str], env: Mapping[str, str]) -> int:
        calls.append((command, files, env))
        return status

    monkeypatch.setattr(tool_run, "over", over)
    assert workflow.exists()
    assert run() == ends
    command = [*arbitre.COMMAND, "--online=strict", "--fix"]
    assert calls == [(command, [WORKFLOW], arbitre.environment())]


def test_no_tracked_file_is_skipped_by_name(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to fix: the task's own skip line, and 0."""
    track(tmp_path)
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    assert (run(), capfd.readouterr()) == (
        0,
        ("fix:actions: no workflows, actions or templates, skipped\n", ""),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """It takes no file: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        actions_fix.main(["w.yml"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.splitlines()[-1] == (
        "belt actions-fix: error: unrecognized arguments: w.yml"
    )
