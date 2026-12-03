"""The VEX decisions vex-attest signs this run, as stele's arguments.

Moved out of `vex-attest.yml`'s plan step when routing its commands
through the canon's writer grew the block past its ceiling (#1660,
#1352), and out of shell by #2191. The `stele derive vex-subjects`
call stays in the step, where the population-read law reads it
(#1602).

A push is a RANGE: the merge changed one decision, read by
lint:vex-one-per-merge's own reader (#1615). A dispatch, or a
before-sha that names no commit here (empty, or a new branch's zeros),
is a STATE: every tracked decision, and stele asks the store which it
already holds (#596).

Usage:
  belt vex-decisions --before SHA --store OWNER/REPO OUT

Writes stele's arguments to OUT, NUL-terminated (the mode, then one
`--decision=` per file): a file and not stdout, which is the log.
Leaves OUT empty after a notice when there is nothing to sign, and
exits 0. Refuses a push that changed more than one decision, exit 1,
with the sentence the lint prints.
"""

import argparse
import os
import subprocess
from pathlib import Path

from belt import tracked, vex_one_per_merge, workflow_command
from belt.vex_one_per_merge import DECISIONS, GIT

NO_RANGE = "no changed statements"
NO_STATE = "security/vex/ holds no decisions"


def is_commit(revision: str) -> bool:
    """Say whether the revision names a commit in this repository.

    Returns:
        True for a commit git holds.

    """
    if not revision:
        return False
    return (
        subprocess.run(
            [GIT, "cat-file", "-e", f"{revision}^{{commit}}"],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    before: str
    store: str
    out: Path


def main(argv: list[str]) -> int:
    """Write this run's decisions, as stele's arguments, to OUT.

    Returns:
        0 written or nothing to sign; 1 a push of more than one.

    """
    parser = argparse.ArgumentParser(
        prog="belt vex-decisions", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--before", default="", help="the push's before-sha")
    parser.add_argument("--store", required=True, help="the attestation store")
    parser.add_argument("out", type=Path, help="the file stele's arguments go to")
    args = parser.parse_args(argv, namespace=Args())
    args.out.write_bytes(b"")
    if is_commit(args.before):
        mode: list[str] = []
        none = NO_RANGE
        files = vex_one_per_merge.changed(f"{args.before}..")
    else:
        mode = ["--unsigned-only", "--store", args.store]
        none = NO_STATE
        files = tracked.tracked(DECISIONS)
    # Nothing to sign ends here, with nothing printed: no output is `any`
    # unset, which every consumer reads as false.
    if not files:
        workflow_command.notice(none)
        return 0
    if not mode and len(files) != 1:
        workflow_command.error(vex_one_per_merge.SENTENCE)
        return 1
    words = [*mode, *(f"--decision={name}" for name in files)]
    args.out.write_bytes(b"".join(os.fsencode(word) + b"\0" for word in words))
    return 0
