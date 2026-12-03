"""Run a command as this process's own: its status and its signals (#2191).

`measured` and `go-test-exec` were shell that ended in `exec`, so the
command's exit status and the signals it died by were the caller's. The
belt starts a process as a child (ruff's S606 refuses `os.exec*`, and
the canon carries no suppression), so the child is made to stand in for
this process both ways:

- in: SIGTERM, SIGINT, SIGHUP and SIGQUIT sent to this process's pid are
  forwarded to the child, so a signal aimed at the caller reaches the
  command, as it would have reached it after `exec`. The handlers are
  set before the child starts and put back after it ends; a handler is
  not inherited across the child's exec.
- out: the child's exit status is returned; a child killed by a signal
  has this process killed by the same one, its handler reset to the
  default, so the caller's parent reads the same death.
"""

from __future__ import annotations

import os
import signal
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import FrameType

FORWARDED = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)


def run(argv: list[str], env: Mapping[str, str] | None = None) -> int:
    """Run `argv` as this process's own.

    Returns:
        The child's exit status; a child killed by a signal kills this
        process with it, so nothing returns. A command that cannot be
        started raises Popen's OSError, the handlers put back.

    """
    children: list[subprocess.Popen[bytes]] = []

    def forward(number: int, _frame: FrameType | None) -> None:
        for child in children:
            child.send_signal(number)

    previous = {number: signal.signal(number, forward) for number in FORWARDED}
    try:
        children.append(subprocess.Popen(argv, env=env))
        status = children[0].wait()
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    if status < 0:
        signal.signal(-status, signal.SIG_DFL)
        os.kill(os.getpid(), -status)
    return status
