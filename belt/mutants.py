"""The body of `audit:mutants` (#1336, property 1; #2191).

One leg per language, named in LEGS with how it runs: the belt's own
module's `main`, called in process, or a delivered shell file,
`mise/mutants-<language>.sh`, run by bash as a child until its own box
moves it into the package (#2191), when its entry becomes its `main`.
A language is one added entry; tests/test_task_contract.py holds LEGS
to the legs the belt delivers.

EVERY LEG RUNS, THEN THE RED ONES ARE NAMED: one language's survivors
must not hide another's. Unset, MUTANTS_LEG runs every leg; set, it
selects one (repo-mutants.yml's per-language jobs). A MUTANTS_LEG
naming no leg is red, never a run of nothing.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    belt_scripts,
    findings,
    mutants_go,
    mutants_python,
    mutants_typescript,
)

if TYPE_CHECKING:
    from collections.abc import Callable

SELECT = "MUTANTS_LEG"

BASH = shutil.which("bash") or "bash"


def unset(name: str) -> int:
    """Say an environment variable the task needs is unset.

    Returns:
        1.

    """
    findings.finding("", f"{name}: unset — no belt")
    return 1


def shell(script: Path) -> int:
    """Run a delivered shell leg as a child.

    Returns:
        The leg's status.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run([BASH, str(script)], check=False).returncode


def go(_belt: Path) -> int:
    """Run the Go leg, `belt mutants-go`, in process.

    Returns:
        The leg's status.

    """
    return mutants_go.main([])


def python(_belt: Path) -> int:
    """Run the Python leg, `belt mutants-python`, in process.

    Returns:
        The leg's status.

    """
    return mutants_python.main([])


def rust(belt: Path) -> int:
    """Run the Rust leg, mise/mutants-rust.sh.

    Returns:
        The leg's status.

    """
    return shell(belt_scripts.script(belt, "mutants-rust.sh"))


def typescript(_belt: Path) -> int:
    """Run the TypeScript leg, `belt mutants-typescript`, in process.

    Returns:
        The leg's status.

    """
    return mutants_typescript.main([])


# The languages, in the order a local run runs them, and how each runs.
LEGS: dict[str, Callable[[Path], int]] = {
    "go": go,
    "python": python,
    "rust": rust,
    "typescript": typescript,
}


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
    selected = os.environ.get(SELECT, "")
    run = [lang for lang in LEGS if selected in {"", lang}]
    if not run:
        findings.finding(
            "",
            f"{SELECT}='{selected}' names no leg"
            " (mise/mutants-<language>.sh or belt mutants-<language>)",
        )
        return 1
    red = [lang for lang in run if LEGS[lang](Path(belt)) != 0]
    if red:
        findings.finding("", f"red leg(s): {' '.join(red)}")
        return 1
    return 0
