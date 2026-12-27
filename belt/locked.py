"""One lock between processes, on every platform (#3303).

    with locked.exclusive(path):
        ...

holds `path` for the block: a second taker, in another process or
another thread, waits until the first lets go. The lock is SQLite's, on
an empty database file: it locks a file on every platform, where the
standard library's own calls are one platform's each (`fcntl`, `msvcrt`).
Nothing is ever written to the file, and it stays when the lock goes. The
system frees the lock when its holder dies, so a killed holder leaves
none behind.

A waiter looks again at short intervals, up to WAIT, and is then refused
by the file's name. WAIT is past any wait a run can have.

Imported, never run; stdlib only.
"""

import sqlite3
from contextlib import closing, contextmanager
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

# The longest a taker waits, in seconds: six hours, at which GitHub ends
# any job.
WAIT = 6 * 60 * 60


@contextmanager
def refusing(path: Path) -> Generator[None]:
    """Turn SQLite's refusal of the lock into the belt's.

    Yields:
        Nothing.

    Raises:
        findings.RefusedError: SQLite's reason, naming the file.

    """
    try:
        yield
    except sqlite3.Error as err:
        raise findings.RefusedError(
            f"the lock could not be taken: {err}", subject=str(path)
        ) from err


@contextmanager
def exclusive(path: Path) -> Generator[None]:
    """Hold the lock on `path`, made where it is not there, for the block.

    Yields:
        Nothing.

    """
    with refusing(path):
        lock = sqlite3.connect(path, timeout=WAIT, isolation_level=None)
    with closing(lock):
        with refusing(path):
            lock.execute("BEGIN EXCLUSIVE")
        yield
