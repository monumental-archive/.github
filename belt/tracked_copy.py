"""A scratch copy of the tracked files, for a tool that walks a directory.

trivy and reuse take a directory and walk it, untracked files and all:
in CI the shared workflows check the canon out INTO the workspace, so a
walk of the workspace reads the belt's own files as the repository's
(#86). A belt linter lints tracked files only (#1986), so lint:trivy
and lint:reuse hand their tool a scratch tree holding exactly the
tracked files, copied here. So do the scaffold assembly, which commits
the copy as the canon a repository fetches, and audit:go-fuzz, which
searches each target in one of its own (#3085).

Each is copied as it stands on disk, an unstaged edit included, with its
mode. One gone from the disk is left out: a deletion not yet committed is
an edit like any other (#4011). A tracked link is copied as a link, so one
that names nothing is copied too. The list is git's
(belt/tracked.py), and the copy is the standard library's: a clone needs
mise and git, and no copying program of the machine's (#4007).
"""

import os
import shutil
from typing import TYPE_CHECKING

from belt import findings
from belt.tracked import tracked

if TYPE_CHECKING:
    from pathlib import Path


def gone(path: str) -> bool:
    """Say whether a path names nothing on disk, not even a link.

    One the system will not say of, as below a directory it may not
    search, is not gone: its `OSError` is the caller's.

    Returns:
        True where the path, or a directory on the way to it, is not there.

    """
    try:
        os.lstat(path)
    except FileNotFoundError, NotADirectoryError:
        return True
    return False


def copied(scratch: Path) -> None:
    """Copy every tracked file on disk into `scratch`, a link as a link.

    Raises:
        findings.RefusedError: one that is there cannot be copied, naming
            it and the system's reason.

    """
    for path in tracked():
        target = scratch / path
        try:
            if gone(path):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(
                path,
                target,
                follow_symlinks=False,  # pragma: no mutate -- shutil reads it only for its truth, and None is false
            )
        except OSError as err:
            raise findings.RefusedError(
                f"could not be copied: {err.strerror}", subject=path
            ) from err
