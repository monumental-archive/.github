"""Run one of the canon's stele audits over the org (#2191).

The canon's network audits that ask stele to judge the org's evidence
(`audit:attestations` and its siblings) share one shape, and this is
it. Each task's file names its target, the tracked inputs it reads and
stele's own arguments; this decides the rest:

  no tracked security/identity.toml: not the canon, a skip, exit 0;
  an input it reads is not tracked: red, never a skip (#738). A file
  is an input when git tracks it, a directory when git tracks a file
  under it;
  GITHUB_REPOSITORY_OWNER unset or empty: red, the org being the
  environment's to name (#579); when both hold, both are said and
  stele, which needs them, does not run;
  otherwise `belt stele-findings assert TARGET -- --org OWNER
  ARGUMENT...` (belt/stele_findings.py), whose status is this one's,
  stele missing from PATH included; on a red, the task's `--advice`
  lines, if it gives any, are one more finding: the first its
  message, the rest its detail.

Usage:
  belt canon-assert [--needs PATH]... [--advice LINE]... TARGET --
    [ARGUMENT...]

Exit 0 on a skip or stele's pass, 1 on a finding, 2 on a usage error.
Stdlib only, and stele on PATH.
"""

from __future__ import annotations

import argparse
import os

from belt import findings, stele_findings, tracked

EXIT_RED = 1
# The canon's identity: the tree that tracks it is the canon (#738).
IDENTITY = "security/identity.toml"
OWNER = "GITHUB_REPOSITORY_OWNER"
NONE: list[str] = []


def missing_message(needs: list[str], missing: list[str]) -> str:
    """Say which of the inputs the task reads are missing.

    Returns:
        The message, in the singular when the task reads one input.

    """
    if len(needs) == 1:
        return f"on the canon, and the input this leg reads is missing: {missing[0]}"
    listed = "".join(f" {each}" for each in missing)
    return f"on the canon, and input(s) this leg reads are missing:{listed}"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    needs: list[str]
    advice: list[str]
    target: str
    rest: list[str]


def main(argv: list[str]) -> int:
    """Judge the org with one stele assertion, on the canon only.

    Returns:
        0 on a skip, stele's status once it runs, EXIT_RED on a missing
        input or owner; argparse's 2 on a usage error.

    """
    task = findings.task_name()
    parser = argparse.ArgumentParser(
        prog="belt canon-assert",
        description="Run one of the canon's stele audits over the org",
    )
    parser.add_argument(
        "--needs",
        action="append",
        default=NONE,
        metavar="PATH",
        help="a tracked input the assertion reads; repeat for each",
    )
    parser.add_argument(
        "--advice",
        action="append",
        default=NONE,  # pragma: no mutate -- advice is read only when not empty; None is as empty
        metavar="LINE",
        help="a line of the finding a red adds, naming the fix; repeat for each",
    )
    parser.add_argument("target", metavar="TARGET")
    parser.add_argument(
        "rest", nargs="*", metavar="ARGUMENT", help="after --: stele's own arguments"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if not tracked.has(IDENTITY):
        print(f"{task}: no tracked {IDENTITY}, not the canon, skipped", flush=True)
        return 0
    missing = [each for each in args.needs if not tracked.tracked(each)]
    if missing:
        findings.finding(
            "",
            missing_message(args.needs, missing),
            ["a canon-only audit reds on a missing input, never skips (#738)."],
        )
    owner = os.environ.get(OWNER)
    if not owner:
        findings.finding(
            OWNER,
            "this audit walks an org the environment names (#579) —"
            " Actions sets it; a local run exports it",
        )
    if missing or not owner:
        return EXIT_RED
    status = stele_findings.main([
        "assert",
        args.target,
        "--",
        "--org",
        owner,
        *args.rest,
    ])
    if status and args.advice:
        findings.finding("", args.advice[0], args.advice[1:])
    return status
