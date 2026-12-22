"""Load the committed policy document against the pinned stele (#617).

lint:policy-load's judgment; mise/config.toml's stanza says why the
guard is the engine. `stele verify policy --policy PATH` runs the
loader every stele verb uses on the policy git tracks, its output
passed through. Its two exits are two instructions (stele#210): 1 is
the document's verdict, anything else this task's own input. Nothing
here reads the epoch. With no policy tracked the command skips
(#2706). The finding is written as the load ends, under stele's own
words, which it points at.

Usage:
  belt policy-load

Exit 0 when the policy loads, or with the skip line; 1 on a finding,
or with the refusal when stele is missing from PATH. Stdlib only, and
stele on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess

from belt import findings, stele_findings, tracked
from belt.skipped import skipped

EXIT_RED = 1
# stele's verdict that the document does not load (stele#210).
EXIT_REFUSED = 1


def main(argv: list[str]) -> int:
    """Load the tracked policy with the pinned stele.

    Returns:
        0 when it loads, or none is tracked; 1 otherwise; argparse's 2
        on a usage error.

    Raises:
        RefusedError: stele is missing from PATH.

    """
    argparse.ArgumentParser(
        prog="belt policy-load",
        description="Load the committed policy document against the pinned stele",
    ).parse_args(argv)
    policy = stele_findings.POLICY
    if not tracked.has(policy):
        return skipped("no committed policy")
    if shutil.which("stele") is None:
        raise findings.RefusedError(stele_findings.NO_STELE)
    code = subprocess.run(["stele", "verify", "policy", "--policy", policy]).returncode
    if code == 0:
        print(f"lint:policy-load: {policy} loads against the pinned stele")
        return 0
    if code == EXIT_REFUSED:
        findings.finding(
            "",
            f"{policy} does not load against the pinned stele.",
            [
                "The refusal above is the engine's own. Bring the document to the",
                "shape this pin implements; never restate its epoch here (#617).",
            ],
        )
    else:
        findings.finding(
            "",
            f"the load-check could not read {policy} (exit {code}).",
            ["That is this task's own input, not the document's verdict."],
        )
    return EXIT_RED
