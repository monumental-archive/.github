"""Give a restored cargo `target`'s sources the times cargo must judge them by.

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

A fuzz build holds one source more, the toolchain's own: `--careful`
builds the standard library from it (#3530). A runner installs the
toolchain anew, so that source is newer than any restored build, and
everything that rests on the library would be built again. Its content
is fixed by the nightly's date, which the entry's key names. So
`--library` gives it the epoch, older than every build, and leaves the
repository's files alone. A job that restores a fuzz build runs both.

Usage:
  belt fresh-sources                  (in the repository, from its root)
  belt fresh-sources --library        (FUZZ_TOOLCHAIN declared, as audit:fuzz)

Exit 0 with one line. A git that cannot list the files ends it
(belt/tracked.py), and so does a nightly the search could not build with
(belt/fuzz_search_rust.py).
"""

import argparse
import os
from pathlib import Path

from belt import fuzz_search_rust, rustc, workflow_command
from belt.tracked import tracked


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    library: bool


def refresh() -> None:
    """Give every tracked file the present time."""
    present = [path for path in tracked() if Path(path).exists()]
    for path in present:
        os.utime(path)
    workflow_command.say(
        f"fresh-sources: {len(present)} tracked files given the present time"
    )


def age_library() -> None:
    """Give every file of the fuzz toolchain's library source the epoch."""
    nightly = fuzz_search_rust.nightly()
    toolchain = rustc.sysroot(os.environ | {"RUSTUP_TOOLCHAIN": nightly})
    source = toolchain / "lib" / "rustlib" / "src"
    files = [path for path in source.rglob("*") if path.is_file()]
    for path in files:
        os.utime(path, (0, 0))
    workflow_command.say(
        f"fresh-sources: {len(files)} files of {nightly}'s library given the epoch"
    )


def main(argv: list[str]) -> int:
    """Give the tracked files the present time, or the library the epoch.

    Returns:
        0.

    """
    parser = argparse.ArgumentParser(
        prog="belt fresh-sources", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--library",
        action="store_true",
        help="age the fuzz toolchain's library source, and no file of the repository",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.library:
        age_library()
    else:
        refresh()
    return 0
