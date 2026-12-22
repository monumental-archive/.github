"""Hold the Rust branch-coverage floor on the Monday cron (#1359).

`audit:coverage-branches` holds the `rust-branches` line of
`.coverage-floor`, measured by `belt coverage-measure`'s `rust-branches`
leg on the repository's dated nightly; `coverage:adopt` writes that
line. Off the gate: branch instrumentation needs a nightly, and the gate
runs none.

The task's file is this command (#2706): a tree that tracks no
Cargo.toml, or whose floor has no `rust-branches` line, skips clean
(`floor`), and coverage_floor.py's `audited` holds the rest: a
measurement that printed no figure, or a figure below the floor, is red
by name; a measurement that failed is its own status (#2444).
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from belt import coverage_floor, coverage_measure, tracked
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from decimal import Decimal

TASK = "audit:coverage-branches"
LEG = "rust-branches"


def floor() -> Decimal | Skip:
    """Take the floor the audit holds: the command's first step.

    Returns:
        The leg's floor, or the skip where no Cargo.toml is tracked or the
        floor has no line for the leg.

    """
    if not tracked.has("Cargo.toml"):
        return Skip("no Cargo.toml")
    return coverage_floor.enforced(LEG)


def main(argv: list[str]) -> int:
    """Measure the rust-branches leg and hold it to its floor.

    Returns:
        0 when it holds or the audit does not apply; a refusal ends the
        command at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt coverage-branches", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    held = floor()
    if isinstance(held, Skip):
        return skipped(held.why)
    return coverage_floor.audited(LEG, held, lambda: coverage_measure.lines(TASK, LEG))
