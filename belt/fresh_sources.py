"""Give every tracked file the present time, after a cargo `target` is restored.

cargo takes a crate of the workspace for built when none of its source
files is newer than the last build: it compares times, and content only
under a flag stable cargo refuses. A checkout gives every file the time
of the checkout, and a cache can hold a build another commit's run made
after it, which cargo then takes for this commit's (#3389). So each job
that restores a `target` runs this next, and nothing it restored is
newer than what it checked out. The dependencies stay built: their
sources are no file of the repository's.

A tracked link gives its time to the file it names, whose time cargo
reads. A link to nothing, and a file deleted from the working tree, have
no time to give.

Usage:
  belt fresh-sources                  (in the repository, from its root)

Exit 0 with one line. A git that cannot list the files ends it
(belt/tracked.py).
"""

import argparse
import os
from pathlib import Path

from belt.tracked import tracked


def main(argv: list[str]) -> int:
    """Give every tracked file the present time.

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt fresh-sources", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    present = [path for path in tracked() if Path(path).exists()]
    for path in present:
        os.utime(path)
    print(f"fresh-sources: {len(present)} tracked files given the present time")
    return 0
