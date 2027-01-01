"""What a row needs of its machine, refused by name where it is lacking (#4022).

A row that needs something only some machines have reaches it through a piece
here, or through one of its subject's own module that raises the same
`LackingError`: a user the system refuses, a git with an option. So where the
machine lacks it the row is red in words that name it, never in those of
whatever broke first. No row skips for it (#3633), and none carries a mark:
the piece it calls is what says so.

    support.tool("bash")                      # a tool: tests/support/shared.py
    sessions.reachable()                      # systemd's user manager

A FILE OR A DIRECTORY NOBODY MAY READ OR WRITE. Root is refused nothing, so a
row that waits for a refusal cannot run as root:

    machine.seal(path)                        # no permission left on it
    with machine.sealed(folder, 0o500): ...   # no write, given back after
    machine.unprivileged()                    # what refuses is the row's own

pytest cannot empty a directory it may not open, so a sealed directory is given
its permissions back; a sealed file can be left as it is.
"""

import contextlib
import os
import re
import stat
import subprocess
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path

# The first git whose `worktree add` takes `--relative-paths`, and its opposite.
RELATIVE_PATHS = (2, 48)
type Link = Literal["--relative-paths", "--no-relative-paths"]


class LackingError(RuntimeError):
    """The machine lacks something a row needs."""


def is_root() -> bool:
    """Whether this process is root's.

    Returns:
        True where no permission of a file's holds it.

    """
    return os.geteuid() == 0


def unprivileged() -> None:
    """Refuse to go on where nothing would be refused.

    Raises:
        LackingError: the process is root's.

    """
    if is_root():
        raise LackingError("root reads every file, so this row cannot run as root")


def seal(path: Path, mode: int = 0) -> None:
    """Leave a path no permission but those of `mode`, for a row to be refused."""
    unprivileged()
    path.chmod(mode)


@contextlib.contextmanager
def sealed(path: Path, mode: int = 0) -> Generator[None]:
    """Seal a path for a block, and give it back what it had.

    Yields:
        Nothing: the block runs with the path sealed.

    """
    before = stat.S_IMODE(path.stat().st_mode)
    seal(path, mode)
    try:
        yield
    finally:
        path.chmod(before)


def linked_worktree(
    repository: Path,
    linked: Path,
    env: Mapping[str, str],
    paths: Link,
) -> None:
    """Add a worktree at `linked`, its link written whole or from where it stands.

    Raises:
        LackingError: the machine's git has no option for it.

    """
    said = subprocess.run(
        ["git", "version"], env=env, capture_output=True, text=True, check=True
    ).stdout.strip()
    found = re.match(r"git version (\d+)\.(\d+)", said)
    if found is None or (int(found[1]), int(found[2])) < RELATIVE_PATHS:
        need = ".".join(map(str, RELATIVE_PATHS))
        raise LackingError(
            f"git worktree add takes {paths} from git {need} on, and this row"
            f" needs it: this machine has {said}"
        )
    subprocess.run(
        ["git", "worktree", "add", "-q", paths, str(linked)],
        cwd=repository,
        env=env,
        check=True,
    )
