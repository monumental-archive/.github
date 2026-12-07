"""Hold the Rust branch-coverage floor on the Monday cron (#1359).

`audit:coverage-branches` holds the `rust-branches` line of
`.coverage-floor`, measured by `belt coverage-measure`'s `rust-branches`
leg on the repository's dated nightly; `coverage:adopt` writes that
line. Off the gate: branch instrumentation needs a nightly, and the gate
runs none.

The task file keeps its guard (a tracked Cargo.toml) and then starts
this. A floor with no `rust-branches` line skips clean; a measurement
that printed no figure, or a figure below the floor, is red by name; a
measurement that failed is its own status (#2444).
"""

from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation

from belt import coverage_floor, coverage_measure, findings

TASK = "audit:coverage-branches"
LEG = "rust-branches"


def figure(text: str) -> Decimal | None:
    """Read a percentage as a number.

    Returns:
        The number, or None when the text is not one.

    """
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def main(argv: list[str]) -> int:
    """Measure the rust-branches leg and hold it to its floor.

    Returns:
        0 when it holds or there is no line to hold, else 1.

    """
    argparse.ArgumentParser(
        prog="belt coverage-branches", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    try:
        floor = coverage_floor.floor_of(coverage_floor.DEFAULT_PATH, LEG)
    except coverage_floor.UnheldError:
        return 1
    if floor is None:
        print(f"{TASK}: no {LEG} line in .coverage-floor, skipped")
        return 0
    try:
        measured = coverage_measure.lines(TASK, LEG)
    except coverage_measure.RedError as failed:
        return failed.status
    words = [word for line in measured for word in line.split()]
    pct = figure(words[1]) if len(words) > 1 and words[0] == LEG else None
    if pct is None:
        findings.finding(
            "",
            f"the measurement printed no {LEG} figure — a check that reads"
            " nothing must not pass",
        )
        return 1
    if pct < floor:
        findings.finding(LEG, f"{words[1]}% is below its derived floor {floor}%")
        return 1
    print(f"{TASK}: {LEG} holds its floor {floor} ({words[1]}%)")
    return 0
