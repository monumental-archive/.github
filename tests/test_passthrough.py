"""Rows for passthrough.py: a child run as this process's own (#2191).

Each row calls `run` in this process. A child's signal would kill the
suite when re-raised, so the rows that reach it record `os.kill`
instead, and put back the handler the re-raise reset. A signal sent to
this process is a process's matter: tests/test_measured.py sends each
forwarded one to the launcher's pid.
"""

from __future__ import annotations

import os
import signal
from typing import TYPE_CHECKING

import pytest

from belt import passthrough
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

SH = support.tool("sh")
STATUS = 7


@fixture
def kills(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[int, int]]]:
    """Record `os.kill`, and keep the forwarded signals' handlers as they were.

    Yields:
        The (pid, signal) of each kill.

    """
    seen: list[tuple[int, int]] = []

    def record(pid: int, number: int) -> None:
        seen.append((pid, number))

    before = {n: signal.getsignal(n) for n in passthrough.FORWARDED}
    monkeypatch.setattr(os, "kill", record)
    yield seen
    for number, handler in before.items():
        signal.signal(number, handler)


def test_the_child_status_comes_back() -> None:
    """A child's exit status comes back as it is."""
    assert passthrough.run([SH, "-c", f"exit {STATUS}"]) == STATUS


def test_the_child_runs_in_the_environment_given(tmp_path: Path) -> None:
    """`env` is the child's whole environment."""
    out = tmp_path / "out"
    env = support.environment(WHO="given")
    assert passthrough.run([SH, "-c", f'printf %s "$WHO" > "{out}"'], env) == 0
    assert out.read_text() == "given"


def test_the_handlers_are_put_back() -> None:
    """After the child, every forwarded signal has its handler back."""
    before = {n: signal.getsignal(n) for n in passthrough.FORWARDED}
    passthrough.run([SH, "-c", "true"])
    assert {n: signal.getsignal(n) for n in passthrough.FORWARDED} == before


def test_a_command_that_cannot_start_raises(tmp_path: Path) -> None:
    """No such command: OSError, the handlers back."""
    before = {n: signal.getsignal(n) for n in passthrough.FORWARDED}
    with pytest.raises(FileNotFoundError):
        passthrough.run([str(tmp_path / "none")])
    assert {n: signal.getsignal(n) for n in passthrough.FORWARDED} == before


def test_the_child_signal_is_raised_on_this_process(
    kills: list[tuple[int, int]],
) -> None:
    """Killed by SIGTERM: this process is killed by it, its default restored."""
    status = passthrough.run([SH, "-c", "kill -TERM $$"])
    assert status == -signal.SIGTERM
    assert kills == [(os.getpid(), signal.SIGTERM)]
    assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
