"""lint:caller-permissions: every caller grants what its callee asks for.

Seam 2 of #358: a caller of a `workflow_call` workflow must grant the
union of the callee's job-level permissions, or the run dies as
startup_failure with no jobs and no log. stele computes that join
(`stele assert permissions`) from the canon tree the package sits in
(belt/tree.py's ROOT), against the callers this checkout declares. The
task's comment in mise/config.toml has the history; this is its logic
(#1911).

  no tracked workflow: skipped, by name, before anything runs;
  no stele on PATH: red, by name, before anything runs;
  stele's assertion passes: its report, and exit 0;
  otherwise red: stele's findings (belt/stele_findings.py), then one
  more naming the fix.

The workflows (belt/selections.py's `workflows`) are the command's
guard: the selection that says this tree runs workflows at all. A
workflow-free tree seals CANNOT_JUDGE rather than passing vacuously,
so the command skips before calling stele.

Usage:
  belt caller-permissions

Exit 0 when the grants hold or there is no workflow, 1 on a finding, 2
on a usage error. Stdlib only, and stele on PATH.
"""

from __future__ import annotations

import argparse
import shutil

from belt import findings, selections, stele_findings
from belt.skipped import skipped
from belt.tree import ROOT


def assertion() -> list[str]:
    """Build the stele-findings call judging this checkout's callers.

    Returns:
        Its arguments.

    """
    return [
        "assert",
        "permissions",
        "--",
        "--policy",
        str(ROOT / "slsa" / "assert-policy.json"),
        "--tree",
        str(ROOT),
        "--callers",
        ".",
    ]


def main(argv: list[str]) -> int:
    """Judge every caller's grant against its callee's requirement.

    Returns:
        0 when every grant suffices, or there is no workflow; argparse's
        2 on a usage error.

    Raises:
        findings.RefusedError: stele is missing, or a grant falls short
            (after stele's findings).

    """
    parser = argparse.ArgumentParser(
        prog="belt caller-permissions",
        description="Judge every caller's grant against its callee's requirement",
    )
    parser.parse_args(argv)
    if not selections.selected("workflows"):
        return skipped("no workflows")
    if shutil.which("stele") is None:
        raise findings.RefusedError("stele missing from the belt")
    if stele_findings.main(assertion()):
        raise findings.RefusedError(
            "see above — grant what the pinned canon's",
            ["callee jobs ask for, at the caller's uses: job (#358 seam 2)."],
        )
    return 0
