"""Table tests for lint:policy-load and belt/policy_load.py (#617, #2191).

Each row plants a git tree and a stub `stele` first on PATH that logs
its arguments, says a line on stderr and exits with the status the row
gives. The helper's rows call `main` in this process and assert every
line printed: the policy loading, refused and unreadable, stele
missing, and the skip where git tracks no policy, one lying in the
tree included. The row that runs the
task's file, a load end to end, is tests/repo/test_policy_load.py's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, policy_load
from tests.support import shared as support
from tests.support.policy_load import TASK, Planted

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Planted:
    """Give each row its own tree, standing in it as the task.

    Returns:
        The planted tree.

    """
    out = Planted(tmp_path, monkeypatch)
    as_task(TASK)
    return out


def test_the_tracked_policy_loads(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The policy is handed to stele's loader, and its pass is said."""
    planted.plant()
    assert policy_load.main([]) == 0
    assert capfd.readouterr() == (
        f"{TASK}: slsa/policy.json loads against the pinned stele\n",
        "stub stele: loading slsa/policy.json\n",
    )
    assert planted.logged() == ["verify policy --policy slsa/policy.json"]


def test_a_refused_policy_is_its_verdict(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 is the document's: the finding, under stele's own words."""
    planted.plant()
    planted.answer(1)
    assert policy_load.main([]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines() == [
        "stub stele: loading slsa/policy.json",
        f"{TASK}: slsa/policy.json does not load against the pinned stele.",
        "  The refusal above is the engine's own. Bring the document to the",
        "  shape this pin implements; never restate its epoch here (#617).",
    ]


@pytest.mark.parametrize("status", [2, 70])
def test_an_unreadable_policy_is_the_tasks_input(
    planted: Planted, capfd: pytest.CaptureFixture[str], status: int
) -> None:
    """Any other exit is this task's own input, named with its status."""
    planted.plant()
    planted.answer(status)
    assert policy_load.main([]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines()[1:] == [
        f"{TASK}: the load-check could not read slsa/policy.json (exit {status}).",
        "  That is this task's own input, not the document's verdict.",
    ]


def test_stele_missing_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No stele on PATH reds by name, before anything is loaded."""
    planted.plant()
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    assert launcher.ended(lambda: policy_load.main([])) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines() == [f"{TASK}: stele missing from the belt"]


def test_stele_missing_raises_the_refusal(planted: Planted) -> None:
    """No stele on PATH: one `findings.RefusedError`, status 1, no subject."""
    planted.plant()
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    with pytest.raises(findings.RefusedError) as refused:
        policy_load.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "stele missing from the belt",
        "",
        1,
    )


def test_an_untracked_policy_is_the_task_s_skip(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A policy git does not track: the skip by name, stele never asked."""
    planted.plant(track=False)
    assert policy_load.main([]) == 0
    assert capfd.readouterr() == (
        f"{TASK}: no committed policy, skipped\n",
        "",
    )
    assert planted.logged() == []


def test_the_skip_comes_before_stele_is_sought(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked policy and no stele on PATH: still the skip, not a refusal."""
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    assert policy_load.main([]) == 0
    assert capfd.readouterr() == (
        f"{TASK}: no committed policy, skipped\n",
        "",
    )


def test_an_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command takes no argument: argparse refuses one with 2."""
    with pytest.raises(SystemExit) as stopped:
        policy_load.main(["slsa"])
    assert stopped.value.code == support.USAGE
    assert planted.logged() == []
    _, err = capfd.readouterr()
    assert "unrecognized arguments: slsa" in err


def test_the_help_says_what_the_command_loads(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--help: the usage, then what the command loads, and no load."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as stopped:
        policy_load.main(["--help"])
    assert stopped.value.code == 0
    assert planted.logged() == []
    out, err = capfd.readouterr()
    assert err == ""
    assert out.splitlines()[:3] == [
        "usage: belt policy-load [-h]",
        "",
        "Load the committed policy document against the pinned stele",
    ]
