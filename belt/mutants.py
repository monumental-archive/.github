"""The body of `audit:mutants` (#1336, property 1; #2191).

One leg per language, each its own: a delivered shell file,
`mise/mutants-<language>.sh`, or the belt's `mutants-<language>`
command where the leg is Python's own (#2177). A language is one added
name in LEGS; tests/test_task_contract.py holds LEGS to the legs the
belt delivers.

EVERY LEG RUNS, THEN THE RED ONES ARE NAMED: one language's survivors
must not hide another's. Each leg is a child process, so one leg's
crash is that leg's red and the next still runs. Unset, MUTANTS_LEG
runs every leg; set, it selects one (repo-mutants.yml's per-language
jobs). A MUTANTS_LEG naming no leg is red, never a run of nothing.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from belt import findings

# The languages, in the order a local run runs them.
LEGS = ("go", "python", "rust", "typescript")

SELECT = "MUTANTS_LEG"

BASH = shutil.which("bash") or "bash"


def unset(name: str) -> int:
    """Say an environment variable the task needs is unset.

    Returns:
        1.

    """
    findings.finding("", f"{name}: unset — no belt")
    return 1


def leg(language: str, belt: Path, canon: Path) -> int:
    """Run one leg as a child: its shell file, else its belt command.

    Returns:
        The leg's status.

    """
    shell = belt / f"mutants-{language}.sh"
    if shell.is_file():
        argv = [BASH, str(shell)]
    else:
        argv = [sys.executable, "-I", str(canon / "belt"), f"mutants-{language}"]
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(argv, check=False).returncode


def main(argv: list[str]) -> int:
    """Run the selected legs, then name the red ones.

    Returns:
        0 when every leg run is green; 1 when one is red, when
        MUTANTS_LEG names no leg, or when the belt is not stated.

    """
    argparse.ArgumentParser(
        prog="belt mutants",
        description="Run audit:mutants' legs; MUTANTS_LEG selects one",
    ).parse_args(argv)
    belt = os.environ.get("ORG_BELT_DIR")
    if not belt:
        return unset("ORG_BELT_DIR")
    canon = os.environ.get("ORG_CANON_DIR")
    if not canon:
        return unset("ORG_CANON_DIR")
    selected = os.environ.get(SELECT, "")
    run = [lang for lang in LEGS if selected in {"", lang}]
    if not run:
        findings.finding(
            "",
            f"{SELECT}='{selected}' names no leg"
            " (mise/mutants-<language>.sh or belt mutants-<language>)",
        )
        return 1
    red = [lang for lang in run if leg(lang, Path(belt), Path(canon)) != 0]
    if red:
        findings.finding("", f"red leg(s): {' '.join(red)}")
        return 1
    return 0
