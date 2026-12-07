"""Table tests for once.py: an action at most once per marker (#2061).

Each row hands `once` an action that appends a word to the row's log,
or raises, and asserts what the log and the marker hold afterwards.
The race is two threads: the lock is `flock`, which each open of the
lock file holds apart, as two processes would.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from belt import findings, once
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class Once:
    """One branch per row: run, skip, fail and retry, race."""

    def __init__(self, tmp_path: Path) -> None:
        """Make the row's log and its marker's path."""
        self.marker = tmp_path / "rust"
        self.log: list[str] = []
        self.guard = threading.Lock()

    def action(self, word: str) -> Callable[[], None]:
        """Make an action that logs `word`.

        Returns:
            The action.

        """

        def act() -> None:
            with self.guard:
                self.log.append(word)

        return act


@fixture
def once_state(tmp_path: Path) -> Once:
    """Give each row its own Once.

    Returns:
        The row's Once.

    """
    return Once(tmp_path)


def test_the_first_call_runs_the_action_and_writes_the_marker(
    once_state: Once,
) -> None:
    """No marker: the action runs, then the marker is made."""
    once.once(once_state.marker, once_state.action("ran"))
    assert once_state.log == ["ran"]
    assert once_state.marker.is_dir()


def test_a_second_call_skips_the_action(once_state: Once) -> None:
    """The marker present: the action not run."""
    once.once(once_state.marker, once_state.action("ran"))
    once.once(once_state.marker, once_state.action("again"))
    assert once_state.log == ["ran"]


def test_a_refusal_goes_on_and_the_next_call_runs_again(
    once_state: Once,
) -> None:
    """The action refuses: the refusal reaches the caller, no marker (#2675)."""
    refusal = findings.RefusedError("refused")

    def failing() -> None:
        once_state.action("failed")()
        raise refusal

    with pytest.raises(findings.RefusedError) as refused:
        once.once(once_state.marker, failing)
    assert refused.value is refusal
    assert not once_state.marker.exists()
    once.once(once_state.marker, once_state.action("ran"))
    assert once_state.log == ["failed", "ran"]
    assert once_state.marker.is_dir()


def test_two_concurrent_callers_run_it_once(once_state: Once) -> None:
    """Side by side: one runs it, the other waits for it and skips."""

    def slow() -> None:
        once_state.action("start")()
        time.sleep(1)
        once_state.action("end")()

    with ThreadPoolExecutor(max_workers=2) as pool:
        running = [pool.submit(once.once, once_state.marker, slow) for _ in range(2)]
        for run in running:
            run.result()
    assert once_state.log == ["start", "end"]
