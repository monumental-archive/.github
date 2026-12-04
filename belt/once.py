"""Run an action at most once per marker, the callers waiting (#2061).

`once(marker, action)` takes an exclusive `fcntl.flock` on
`<marker>.lock`, blocking. With `<marker>` present it returns 0 at
once; otherwise it calls the action and creates `<marker>`, a directory
(the form coverage_measure.py reads), only when the action returns 0.
A non-zero result is what `once` returns and writes no marker, so the
next caller runs the action again. Every caller proceeds only after the
one that ran it has finished: the lock is held while the action runs.

The kernel releases the lock when its holder dies, so a caller killed
mid-action leaves no marker and no held lock: no polling, no timeout.

`measured` calls it for every Rust call, its marker in the run's
directory, so the workspace clean runs once per run and a second call
starting beside the first waits for it rather than building into a
directory the clean is emptying. The action runs in the caller's
process (#2191): the belt never starts itself again to run one.

Stdlib only.
"""

from __future__ import annotations

import fcntl
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def once(marker: Path, action: Callable[[], int]) -> int:
    """Call the action unless the marker exists, under the marker's lock.

    Returns:
        0 when the marker exists or the action returned 0, else the
        action's result.

    """
    with Path(f"{marker}.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.exists():
            return 0
        status = action()
        if status == 0:
            marker.mkdir()
        return status
