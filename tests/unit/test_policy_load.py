"""Table tests for lint:policy-load and belt/policy_load.py (#617, #2191).

Each row plants a git tree and a stub `stele` first on PATH that logs
its arguments, says a line on stderr and exits with the status the row
gives the document it is handed. The helper's rows call `main` in this
process and assert every line printed: both documents loading, one
refused, one unreadable, stele missing, an untracked document left
alone, and the skip with no document tracked. The row that runs the
task's file, a load end to end, is tests/repo/test_policy_load.py's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, policy_load
from tests.support import shared as support
from tests.support.policy_load import ASSERT, TASK, Planted

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

VERIFY = "slsa/verify-policy.json"
REFUSED = [
    f"{TASK}: {VERIFY} does not load against the pinned stele.",
    "  The refusal above is the engine's own. Bring the document to the",
    "  shape this pin implements; never restate its epoch here (#617).",
]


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


LOADS = f"{TASK}: 2 policy document(s) load against the pinned stele"
LOADS_ONE = f"{TASK}: 1 policy document(s) load against the pinned stele"


def test_every_tracked_document_loads(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both documents load: each is handed over by its own flag."""
    planted.plant(ASSERT)
    planted.plant(VERIFY)
    assert policy_load.main([]) == 0
    out, err = capfd.readouterr()
    assert out.splitlines() == [LOADS]
    assert err.splitlines() == [
        f"stub stele: loading {ASSERT}",
        f"stub stele: loading {VERIFY}",
    ]
    assert planted.logged() == [
        f"verify policy --assert-policy {ASSERT}",
        f"verify policy --verify-policy {VERIFY}",
    ]


def test_a_refused_document_is_its_verdict(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 is the document's: the other still loads, the task reds."""
    planted.plant(ASSERT)
    planted.plant(VERIFY)
    planted.answer("VERIFY_POLICY", 1)
    assert policy_load.main([]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines()[2:] == REFUSED


@pytest.mark.parametrize("status", [2, 70])
def test_an_unreadable_document_is_the_tasks_input(
    planted: Planted, capfd: pytest.CaptureFixture[str], status: int
) -> None:
    """Any other exit is this task's own input, named with its status."""
    planted.plant(ASSERT)
    planted.answer("ASSERT_POLICY", status)
    assert policy_load.main([]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines()[1:] == [
        f"{TASK}: the load-check could not read {ASSERT} (exit {status}).",
        "  That is this task's own input, not the document's verdict.",
    ]


def test_an_untracked_document_is_not_loaded(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A document on disk that git does not track reaches no verdict."""
    planted.plant(ASSERT, track=False)
    planted.plant(VERIFY)
    assert policy_load.main([]) == 0
    out, _ = capfd.readouterr()
    assert out.splitlines() == [LOADS_ONE]
    assert planted.logged() == [f"verify policy --verify-policy {VERIFY}"]


def test_stele_missing_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No stele on PATH reds by name, before anything is loaded."""
    planted.plant(VERIFY)
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    assert launcher.ended(lambda: policy_load.main([])) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines() == [f"{TASK}: stele missing from the belt"]


def test_stele_missing_raises_the_refusal(planted: Planted) -> None:
    """No stele on PATH: one `findings.RefusedError`, status 1, no subject."""
    planted.plant(ASSERT)
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    with pytest.raises(findings.RefusedError) as refused:
        policy_load.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "stele missing from the belt",
        "",
        1,
    )


def test_no_document_tracked_is_the_task_s_skip(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked policy document: the skip by name, stele never asked."""
    planted.plant(ASSERT, track=False)
    assert policy_load.main([]) == 0
    assert capfd.readouterr() == (
        f"{TASK}: no committed policy documents, skipped\n",
        "",
    )
    assert planted.logged() == []


def test_the_skip_comes_before_stele_is_sought(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked document and no stele on PATH: still the skip, not a refusal."""
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    assert policy_load.main([]) == 0
    assert capfd.readouterr() == (
        f"{TASK}: no committed policy documents, skipped\n",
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
        "Load every committed policy document against the pinned stele",
    ]
