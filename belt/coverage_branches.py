"""Hold the Rust branch-coverage floor on the Monday cron (#1359).

`audit:coverage-branches` holds the `rust-branches` line of
`.coverage-floor`, measured by `belt coverage-measure`'s `rust-branches`
leg on the repository's dated nightly; `coverage:adopt` writes that
line. Off the gate: branch instrumentation needs a nightly, and the gate
runs none.

The task's file is this command (#2706): a tree that tracks no
Cargo.toml skips clean, and coverage_floor.py's `audited` holds the
rest: a floor with no `rust-branches` line skips clean; a measurement that printed no
figure, or a figure below the floor, is red by name; a measurement that
failed is its own status (#2444).
"""

from __future__ import annotations

import argparse

from belt import coverage_floor, coverage_measure, tracked
from belt.skipped import skipped

TASK = "audit:coverage-branches"
LEG = "rust-branches"


def main(argv: list[str]) -> int:
    """Measure the rust-branches leg and hold it to its floor.

    Returns:
        0 when it holds or the audit does not apply; a refusal ends the
        command at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt coverage-branches", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has("Cargo.toml"):
        return skipped("no Cargo.toml")
    return coverage_floor.audited(LEG, lambda: coverage_measure.lines(TASK, LEG))
