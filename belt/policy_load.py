"""Load every committed policy document against the pinned stele (#617).

lint:policy-load's judgment; mise/config.toml's stanza says why the
guard is the engine. For each of the two policy documents git tracks,
`stele verify policy --assert-policy|--verify-policy PATH` runs the
loader every stele verb uses, its output passed through. Its two
exits are two instructions (stele#210): 1 is the document's verdict,
anything else this task's own input. Nothing here reads the epoch.
With neither document tracked the command skips (#2706). Each
document's finding is written as its load ends, under stele's own
words, which it points at.

Usage:
  belt policy-load

Exit 0 when every tracked document loads, or with the skip line; 1 on
a finding, or with the refusal when stele is missing from PATH. Stdlib
only, and stele on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess

from belt import findings, stele_findings, tracked
from belt.skipped import skipped

# Each committed policy document, with the flag stele loads it by.
DOCUMENTS = (
    ("slsa/assert-policy.json", "--assert-policy"),
    ("slsa/verify-policy.json", "--verify-policy"),
)
EXIT_RED = 1
# stele's verdict that the document does not load (stele#210).
EXIT_REFUSED = 1


def main(argv: list[str]) -> int:
    """Load each tracked policy document with the pinned stele.

    Returns:
        0 when every one loads, or none is tracked; 1 otherwise;
        argparse's 2 on a usage error.

    Raises:
        RefusedError: stele is missing from PATH.

    """
    argparse.ArgumentParser(
        prog="belt policy-load",
        description="Load every committed policy document against the pinned stele",
    ).parse_args(argv)
    pending = [(path, flag) for path, flag in DOCUMENTS if tracked.has(path)]
    if not pending:
        return skipped("no committed policy documents")
    if shutil.which("stele") is None:
        raise findings.RefusedError(stele_findings.NO_STELE)
    checked = 0
    for path, flag in pending:
        code = subprocess.run(["stele", "verify", "policy", flag, path]).returncode
        if code == 0:
            checked += 1
        elif code == EXIT_REFUSED:
            findings.finding(
                "",
                f"{path} does not load against the pinned stele.",
                [
                    "The refusal above is the engine's own. Bring the document to the",
                    "shape this pin implements; never restate its epoch here (#617).",
                ],
            )
        else:
            findings.finding(
                "",
                f"the load-check could not read {path} (exit {code}).",
                ["That is this task's own input, not the document's verdict."],
            )
    if checked < len(pending):
        return EXIT_RED
    print(
        f"lint:policy-load: {checked} policy document(s) load against the pinned stele"
    )
    return 0
