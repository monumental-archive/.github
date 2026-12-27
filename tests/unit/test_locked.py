"""Rows for belt/locked.py, one lock on every platform (#3303).

Two takers are two threads: each call opens the file for itself, as two
processes would. That a killed holder leaves the lock free is read from a
real process, in tests/repo/test_locked.py.
"""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from belt import findings, locked

if TYPE_CHECKING:
    from pathlib import Path


def test_a_second_taker_waits_until_the_first_lets_go(tmp_path: Path) -> None:
    """The second has asked while the first holds, and enters after it."""
    lock = tmp_path / "lock"
    order: list[str] = []
    asking = threading.Event()

    def second() -> None:
        asking.set()
        with locked.exclusive(lock):
            order.append("second")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with locked.exclusive(lock):
            waiting = pool.submit(second)
            assert asking.wait(timeout=30)
            with pytest.raises(TimeoutError):
                waiting.result(timeout=0.3)
            order.append("first")
        waiting.result(timeout=30)
    assert order == ["first", "second"]


def test_a_taker_that_outwaits_its_limit_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the file's name, in SQLite's words, and never let in."""
    lock = tmp_path / "lock"
    with locked.exclusive(lock):
        monkeypatch.setattr(locked, "WAIT", 0)
        with (
            pytest.raises(
                findings.RefusedError,
                match=r"^the lock could not be taken: database is locked$",
            ) as refused,
            locked.exclusive(lock),
        ):
            pytest.fail("two hold one lock")
    assert refused.value.subject == str(lock)


def test_a_lock_that_cannot_be_opened_is_refused(tmp_path: Path) -> None:
    """Its directory is not there."""
    lock = tmp_path / "absent" / "lock"
    with (
        pytest.raises(
            findings.RefusedError,
            match=r"^the lock could not be taken: unable to open database file$",
        ) as refused,
        locked.exclusive(lock),
    ):
        pytest.fail("nothing holds it")
    assert refused.value.subject == str(lock)


def test_a_body_that_raises_lets_go_and_its_error_goes_on(tmp_path: Path) -> None:
    """The error is the body's own, and the next taker enters at once."""
    lock = tmp_path / "lock"
    raised = OSError("the body's")
    with (
        pytest.raises(OSError, match=r"^the body's$") as caught,
        locked.exclusive(lock),
    ):
        raise raised
    assert caught.value is raised
    with locked.exclusive(lock):
        assert lock.read_bytes() == b""


def test_a_waiter_waits_as_long_as_a_job_may_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Six hours, and no transaction but the one that is the lock."""
    asked: list[dict[str, object]] = []
    connect = sqlite3.connect

    def recorded(path: Path, **given: object) -> sqlite3.Connection:
        asked.append(given)
        return connect(path)

    monkeypatch.setattr(sqlite3, "connect", recorded)
    with locked.exclusive(tmp_path / "lock"):
        assert asked == [{"timeout": 21600, "isolation_level": None}]
