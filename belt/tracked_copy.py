"""A scratch copy of the tracked files, for a tool that walks a directory.

trivy and reuse take a directory and walk it, untracked files and all:
in CI the shared workflows check the canon out INTO the workspace, so a
walk of the workspace reads the belt's own files as the repository's
(#86). A belt linter lints tracked files only (#1986), so lint:trivy
and lint:reuse hand their tool a scratch tree holding exactly the
tracked files, copied here.

Each is copied as it stands on disk, an unstaged edit included, with its
mode. A tracked link (the canon's self-* workflow links) is copied as a
link, so one that names nothing is copied too. The list is git's
(belt/tracked.py), and the copy is the standard library's: a clone needs
mise and git, and no copying program of the machine's (#4007).
"""

import shutil
from typing import TYPE_CHECKING

from belt import findings
from belt.tracked import tracked

if TYPE_CHECKING:
    from pathlib import Path


def copied(scratch: Path) -> None:
    """Copy every tracked file into `scratch`, a link as a link.

    Raises:
        findings.RefusedError: one cannot be copied, as where it is gone
            from the working tree, naming it.

    """
    for path in tracked():
        target = scratch / path
        try:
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
