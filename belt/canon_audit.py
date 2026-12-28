"""Run one of the canon's stele audits by its name (#3559).

An audit is one belt command: its task file and the workflow that
schedules it both start `belt canon-audit <name>`, and what the audit is
stands here once, as the arguments belt/canon_assert.py is given: the
tracked inputs it reads, the advice its red adds, stele's target and
stele's own arguments. Why each audit is run is its task file's to say
(`mise/tasks/audit/<name>`).

Usage:
  belt canon-audit <name>

The status is canon-assert's; 2 on a name that is no audit here.
"""

import argparse

from belt import canon_assert
from belt.stele_findings import POLICY

VEX = "security/vex"
JUDGED_BY = ["--policy", POLICY]
AUDITS = {
    "attestations": [
        "--needs",
        POLICY,
        "evidence",
        "--",
        *JUDGED_BY,
        "--depth",
        "full",
    ],
    "blast-radius": [
        "--needs",
        POLICY,
        "--needs",
        VEX,
        "blast-radius",
        "--",
        *JUDGED_BY,
        "--vex",
        VEX,
    ],
    "caller-permissions": [
        "--needs",
        POLICY,
        "--advice",
        "a consumer's grant is below what canon",
        "--advice",
        "HEAD's callee asks for — its next pin bump dies as",
        "--advice",
        "startup_failure. Fix the stub before or with the bump (#358).",
        "permissions",
        "--",
        *JUDGED_BY,
        "--tree",
        ".",
    ],
    "release-tags": ["--needs", POLICY, "tags", "--", *JUDGED_BY],
    "source-vsa": ["--needs", POLICY, "chains", "--", *JUDGED_BY],
}


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    name: str


def main(argv: list[str]) -> int:
    """Run the audit a name says.

    Returns:
        canon-assert's status; argparse's 2 on a name that is no audit.

    """
    parser = argparse.ArgumentParser(
        prog="belt canon-audit",
        description="Run one of the canon's stele audits by its name",
    )
    parser.add_argument("name", choices=AUDITS, help="the audit, as its task names it")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    return canon_assert.main(AUDITS[args.name])
