"""lint:citation: CITATION.cff agrees with its sources (#316 finding 6).

The task's comment in mise/config.toml has the history; this is its
logic (#1911). In order:

  no CITATION.cff: red when a tracked workflow (`selections
  workflows`) requests `mint-doi: true` on a non-comment line, each
  such workflow named; else a named skip;
  CITATION.cff with no REUSE.toml, its source: red;
  the render belt/citation.py derives from the sources, in this
  process, compared to the committed file with `diff -u`: a difference
  is red, the diff on stdout. A refused render is red with the render's
  own message.

Usage:
  belt citation-check

Each workflow is read as UTF-8, strictly, when there is no
CITATION.cff to compare. Exit 0 with one line, 1 with the finding, 2
on a read error. Stdlib only, with git and diff on PATH.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import citation, decoded, findings, selections, tracked
from belt.skipped import skipped

EXIT_ERROR = 2
# grep's [[:space:]] within one line: lines split on "\n" alone, as grep's.
SPACE = r"[ \t\r\f\v]"
MINTING = re.compile(rf"^[^#]*mint-doi:{SPACE}*true")


def uncited(names: list[str]) -> int:
    """Judge a tree with no CITATION.cff.

    Returns:
        0, after the skip line, when nothing requests minting.

    Raises:
        findings.RefusedError: something requests minting; or, ending
            EXIT_ERROR, the first workflow that does not read.

    """
    found: list[str] = []
    for name in names:
        try:
            text = decoded.load_text(Path(name).read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        if any(MINTING.search(line) for line in text.split("\n")):
            found.append(name)
    if found:
        raise findings.RefusedError(
            "mint-doi: true with no CITATION.cff — a citable repo carries its"
            " citation (#316 finding 6):",
            [*found, "run fix:citation (REUSE.toml is the source), commit the render"],
        )
    return skipped("no CITATION.cff and no mint-doi request")


def compare() -> int:
    """Render the citation from its sources and compare it to the file.

    The diff goes to stdout. A refused render is the derivation's
    refusal, which the launcher writes.

    Returns:
        0 when they agree.

    Raises:
        findings.RefusedError: they differ.

    """
    render = citation.derive()
    handle, name = tempfile.mkstemp()
    with os.fdopen(handle, "w") as out:
        out.write(render.text)
    try:
        sys.stdout.flush()
        if subprocess.run(["diff", "-u", "CITATION.cff", name]).returncode:
            raise findings.RefusedError(
                "CITATION.cff drifted from its sources — edit REUSE.toml (or the"
                " human fields) and run fix:citation"
            )
    finally:
        Path(name).unlink()
    print("lint:citation: CITATION.cff agrees with REUSE.toml")
    return 0


def main(argv: list[str]) -> int:
    """Check the tree's citation against its sources.

    Returns:
        0 when it holds or does not apply.

    Raises:
        findings.RefusedError: a violation, a refused render or, ending
            EXIT_ERROR, a read error.

    """
    argparse.ArgumentParser(
        prog="belt citation-check",
        description="Check the tree's citation against its sources",
    ).parse_args(argv)
    # Asked of git, never the directory: an untracked file is not the
    # tree's (#2013).
    here = Path.cwd()
    if not tracked.has("CITATION.cff", root=here):
        return uncited(selections.selected("workflows", root=here))
    if not tracked.has("REUSE.toml", root=here):
        raise findings.RefusedError(
            "CITATION.cff exists but REUSE.toml (its source of truth) does not"
        )
    return compare()
