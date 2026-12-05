"""lint:citation: CITATION.cff agrees with its sources (#316 finding 6).

The task's comment in mise/config.toml has the history; this is its
logic (#1911). In order:

  no CITATION.cff: red when a workflow requests `mint-doi: true` on a
  non-comment line, each such workflow named; else a named skip;
  CITATION.cff with no REUSE.toml, its source: red;
  the render belt/citation.py derives from the sources, in this
  process, compared to the committed file with `diff -u`: a difference
  is red, the diff on stdout. A refused render is red with the render's
  own message.

Usage:
  belt citation-check [WORKFLOW...]

The workflows are the tracked ones the task lists, possibly none. Each
is read as UTF-8, strictly, when there is no CITATION.cff to compare.
Exit 0 with one line, 1 with the finding, 2 on a read error. Stdlib
only, with git and diff on PATH.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import citation, findings, tracked

EXIT_RED = 1
EXIT_ERROR = 2
DIFF = shutil.which("diff") or "diff"
# grep's [[:space:]] within one line: lines split on "\n" alone, as grep's.
SPACE = r"[ \t\r\f\v]"
MINTING = re.compile(rf"^[^#]*mint-doi:{SPACE}*true")


def read(path: Path) -> str:
    """Read a workflow as UTF-8, strictly.

    Returns:
        Its text.

    Raises:
        ValueError: the file cannot be read or is not UTF-8.

    """
    try:
        return path.read_bytes().decode()
    except (OSError, UnicodeDecodeError) as err:
        msg = f"{path}: cannot be read as UTF-8: {err}"
        raise ValueError(msg) from err


def minting(names: list[str]) -> list[str]:
    """Name the workflows that request DOI minting.

    Returns:
        The names, in the order given; a workflow that cannot be read
        raises read's ValueError.

    """
    return [
        name
        for name in names
        if any(MINTING.search(line) for line in read(Path(name)).split("\n"))
    ]


def uncited(names: list[str]) -> int:
    """Judge a tree with no CITATION.cff.

    Returns:
        0 when nothing requests minting, EXIT_RED when something does,
        EXIT_ERROR on a read error.

    """
    try:
        found = minting(names)
    except ValueError as err:
        findings.finding("", str(err))
        return EXIT_ERROR
    if found:
        findings.finding(
            "",
            "mint-doi: true with no CITATION.cff — a citable repo carries its"
            " citation (#316 finding 6):",
            [*found, "run fix:citation (REUSE.toml is the source), commit the render"],
        )
        return EXIT_RED
    print("lint:citation: no CITATION.cff and no mint-doi request, skipped")
    return 0


def compare() -> int:
    """Render the citation from its sources and compare it to the file.

    The diff goes to stdout.

    Returns:
        0 when they agree, EXIT_RED when they differ or the render is
        refused.

    """
    render = citation.derive()
    if render is None:
        return EXIT_RED
    handle, name = tempfile.mkstemp()
    with (
        os.fdopen(
            handle,
            "w",
            encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default and codec names are case-blind
        ) as out
    ):
        out.write(render.text)
    try:
        sys.stdout.flush()
        if subprocess.run(
            [DIFF, "-u", "CITATION.cff", name],
            check=False,  # pragma: no mutate -- a None or absent check is False too
        ).returncode:
            findings.finding(
                "",
                "CITATION.cff drifted from its sources — edit REUSE.toml (or the"
                " human fields) and run fix:citation",
            )
            return EXIT_RED
    finally:
        Path(name).unlink()
    print("lint:citation: CITATION.cff agrees with REUSE.toml")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    files: list[str]


def main(argv: list[str]) -> int:
    """Check the tree's citation against its sources.

    Returns:
        0 when it holds or does not apply, EXIT_RED on a violation or a
        refused render, EXIT_ERROR on a read error.

    """
    # Asked of git, never the directory: an untracked file is not the
    # tree's (#2013).
    parser = argparse.ArgumentParser(
        prog="belt citation-check",
        description="Check the tree's citation against its sources",
    )
    parser.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help="the tracked files, to find what requests minting",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    here = Path.cwd()
    if not tracked.has("CITATION.cff", root=here):
        return uncited(args.files)
    if not tracked.has("REUSE.toml", root=here):
        findings.finding(
            "", "CITATION.cff exists but REUSE.toml (its source of truth) does not"
        )
        return EXIT_RED
    return compare()
