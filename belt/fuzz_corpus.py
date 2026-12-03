"""The committed corpus of one cargo-fuzz target, as the belt reads it (#1889).

`copy(target, dest)` copies every TRACKED file under
`fuzz/corpus/<target>/` into `dest`, keeping its path below the corpus
directory, links followed: a seed that is a link to a fixture is the
fixture's bytes, and neither cargo fuzz nor libFuzzer follows a link
(iiif-server's `master_open`, measured: "The corpus does not contain
program-input files"). The tree's corpus directory is never handed to a
tool, so an untracked local find is never read. Run from the repository
root.

The nightly search (belt/fuzz_search_rust.py) starts from this copy;
lint:fuzz-build's replay (mise/fuzz-corpus-lib.sh until its own box of
#2191) copies the same files the same way, so the corpus the gate
replays and the corpus the search starts from cannot differ.
"""

import shutil
import subprocess
from typing import TYPE_CHECKING

from belt import findings, tracked

if TYPE_CHECKING:
    from pathlib import Path


def copy(target: str, dest: Path) -> int | None:
    """Copy a target's tracked corpus into `dest`.

    Returns:
        The number of files copied; None, after a finding naming the
        step, when git cannot list the corpus or a file cannot be copied.

    """
    prefix = f"fuzz/corpus/{target}/"
    try:
        files = tracked.tracked(prefix)
    except OSError, subprocess.CalledProcessError:
        findings.finding("", f"git could not list the tracked {prefix}")
        return None
    for file in files:
        to = dest / file.removeprefix(prefix)
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, to)
        except OSError:
            findings.finding("", f"could not copy {file} out of the tree")
            return None
    return len(files)
