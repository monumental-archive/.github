"""A scratch copy of the tracked files, for a tool that walks a directory.

trivy and reuse take a directory and walk it, untracked files and all:
in CI the shared workflows check the canon out INTO the workspace, so a
walk of the workspace reads the belt's own files as the repository's
(#86). A belt linter lints tracked files only (#1986), so lint:trivy
and lint:reuse hand their tool a scratch tree holding exactly the
tracked files, copied here.

rsync, not cpio: BSD cpio refuses to extract through tracked symlinks
(the canon's self-* workflow links), GNU cpio does not; `rsync -l`
recreates them identically on both. The list is git's, NUL-separated
(belt/tracked.py), so no name is read twice.
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from belt import tool_run
from belt.tracked import tracked

if TYPE_CHECKING:
    from pathlib import Path


def copied(scratch: Path) -> int:
    """Copy every tracked file into `scratch`, a link as a link.

    Returns:
        rsync's status, read as the shell reads it.

    """
    listing = b"".join(os.fsencode(path) + b"\0" for path in tracked())
    sys.stdout.flush()
    done = subprocess.run(
        ["rsync", "-a0", "--files-from=-", ".", str(scratch)], input=listing
    )
    return tool_run.status(done.returncode)
