"""Hold the gate's coverage measurement to the committed floor (#652, #2706).

`coverage:check`'s task file is this one command. A tree with no
`.coverage-floor` has adopted no ratchet and skips clean; a floor that
does not hold to its derived-state law is refused before anything is
measured (belt/coverage_floor.py). Otherwise every leg the tree
measures is read from the run its `test` task left (`belt
coverage-measure`'s `reports` selector, in this process), each leg is
held to its own floor by coverage_floor.py's `hold`, and the line
naming the reports the badge uploads is printed last. The leg lines are
the floor's to judge and are not printed.

    belt coverage-check
"""

import argparse
from pathlib import Path

from belt import coverage_floor, coverage_measure, workflow_command
from belt.skipped import skipped

TASK = "coverage:check"


def main(argv: list[str]) -> int:
    """Measure every leg and hold each to its floor.

    Returns:
        0 when every leg holds, or the tree has adopted no floor. A
        floor off its record, a refused measurement or a leg below its
        floor ends the command at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt coverage-check", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not Path(".coverage-floor").is_file():
        return skipped("no .coverage-floor")
    with coverage_measure.task_named(TASK):
        # The floor's law is held before anything is measured.
        coverage_floor.load(coverage_floor.DEFAULT_PATH)
        *measured, sent = coverage_measure.selected(TASK, "reports")
        coverage_floor.hold(
            coverage_floor.DEFAULT_PATH,
            TASK,
            "\n".join(measured),
            frozenset({coverage_floor.GATE_JOB}),
        )
    workflow_command.say(sent)
    return 0
