"""The body of `audit:mutants` (#1336, property 1; #2191).

One leg per language, named in LEGS by its command module,
`belt mutants-<language>`, whose `main` is called in process. A
language is one added entry; tests/repo/test_task_contract.py holds LEGS to
the legs the belt delivers.

EVERY LEG RUNS, THEN THE RED ONES ARE NAMED: one language's survivors
must not hide another's. A leg that refuses (a `findings.RefusedError`,
or several as one group) has each refusal written where it stands and
counts red, and the next leg runs (#2706). Unset, MUTANTS_LEG runs every leg; set, it
selects one (repo-mutants.yml's per-language jobs). A MUTANTS_LEG
naming no leg is red, never a run of nothing.
"""

from __future__ import annotations

import argparse
import os
from typing import TYPE_CHECKING

from belt import (
    findings,
    launcher,
    mutants_go,
    mutants_python,
    mutants_rust,
    mutants_typescript,
)

if TYPE_CHECKING:
    from belt.launcher import Command

SELECT = "MUTANTS_LEG"

# The languages, in the order a local run runs them, and each one's
# command.
LEGS: dict[str, Command] = {
    "go": mutants_go,
    "python": mutants_python,
    "rust": mutants_rust,
    "typescript": mutants_typescript,
}


def passed(command: Command) -> bool:
    """Run one leg, writing each refusal it raises.

    A git that cannot answer is not a refusal and ends the walk
    (#2013).

    Returns:
        Whether the leg ended 0; False when it refused, its refusals
        written.

    """
    try:
        return command.main([]) == 0
    except* findings.RefusedError as group:
        for refusal in launcher.leaves(group):
            refusal.write()
    return False


def main(argv: list[str]) -> int:
    """Run the selected legs, then name the red ones.

    Returns:
        0 when every leg run is green; 1 when one is red.

    Raises:
        findings.RefusedError: MUTANTS_LEG names no leg.

    """
    argparse.ArgumentParser(
        prog="belt mutants",
        description="Run audit:mutants' legs; MUTANTS_LEG selects one",
    ).parse_args(argv)
    selected = os.environ.get(SELECT, "")
    run = [lang for lang in LEGS if selected in {"", lang}]
    if not run:
        raise findings.RefusedError(
            f"{SELECT}='{selected}' names no leg (belt mutants-<language>)"
        )
    red = [lang for lang in run if not passed(LEGS[lang])]
    if red:
        findings.finding("", f"red leg(s): {' '.join(red)}")
        return 1
    return 0
