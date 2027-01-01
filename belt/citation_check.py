"""lint:citation: CITATION.cff agrees with its sources (#316 finding 6).

The task's file has the history; this is its
logic (#1911). In order:

  whether a citation belongs here is `citation.minting`'s answer, the
  one fix:citation asks (#3886);
  nothing mints: a tracked CITATION.cff is red, and with none the check
  is a named skip;
  something mints and no CITATION.cff: red, each such workflow named;
  CITATION.cff with no REUSE.toml, its source: red;
  the render belt/citation.py derives from the sources, in this
  process, compared to the committed file with `diff -u`: a difference
  is red, the diff on stdout. A refused render is red with the render's
  own message.

Usage:
  belt citation-check

Exit 0 with one line, 1 with the finding, 2 on a workflow that cannot be
read or parsed. Stdlib only, with git, diff and yq on PATH.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from belt import citation, findings, tracked, workflow_command
from belt.skipped import skipped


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
        if subprocess.run(["diff", "-u", "CITATION.cff", name]).returncode:
            raise findings.RefusedError(
                "CITATION.cff drifted from its sources — edit REUSE.toml (or the"
                " human fields) and run fix:citation"
            )
    finally:
        Path(name).unlink()
    workflow_command.say("lint:citation: CITATION.cff agrees with REUSE.toml")
    return 0


def main(argv: list[str]) -> int:
    """Check the tree's citation against its sources.

    Returns:
        0 when it holds or does not apply.

    Raises:
        findings.RefusedError: a violation, a refused render or a
            workflow that does not read.

    """
    argparse.ArgumentParser(
        prog="belt citation-check",
        description="Check the tree's citation against its sources",
    ).parse_args(argv)
    minting = citation.minting()
    # Asked of git, never the directory: an untracked file is not the
    # tree's (#2013).
    here = Path.cwd()
    cited = tracked.has(citation.OUT, root=here)
    if not minting:
        if cited:
            raise findings.RefusedError(
                "no workflow of this tree mints a DOI (`mint-doi: true` to"
                " publish.yml), and a citation belongs only where one does:"
                " delete the file",
                subject=citation.OUT,
            )
        return skipped("no CITATION.cff and no mint-doi request")
    if not cited:
        raise findings.RefusedError(
            "mint-doi: true with no CITATION.cff — a citable repo carries its"
            " citation (#316 finding 6):",
            [
                *minting,
                "run fix:citation (REUSE.toml is the source), commit the render",
            ],
        )
    if not tracked.has("REUSE.toml", root=here):
        raise findings.RefusedError(
            "CITATION.cff exists but REUSE.toml (its source of truth) does not"
        )
    return compare()
