"""Run an action at most once per marker, the callers waiting (#2061).

`once(marker, action)` holds `<marker>.lock` (belt/locked.py), waiting
for it. With `<marker>` present it returns at once; otherwise it calls
the action and creates `<marker>`, a directory (the form
coverage_measure.py reads), once the action returns. An action that
raises (a refusal, #2675) leaves no marker and the error goes on to the
caller, so the next caller runs the action again. Every caller proceeds
only after the one that ran it has finished: the lock is held while the
action runs.

The system frees the lock when its holder dies, so a caller killed
mid-action leaves no marker and no held lock.

`measured` calls it for every Rust call, its marker in the run's
directory, so the workspace clean runs once per run and a second call
starting beside the first waits for it rather than building into a
directory the clean is emptying. The action runs in the caller's
process (#2191): the belt never starts itself again to run one.

Stdlib only.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from belt import locked

if TYPE_CHECKING:
    from collections.abc import Callable


def once(marker: Path, action: Callable[[], None]) -> None:
    """Call the action unless the marker exists, under the marker's lock.

    An action that raises leaves no marker; its error goes on.
    """
    with locked.exclusive(Path(f"{marker}.lock")):
        if marker.exists():
            return
        action()
        marker.mkdir()
