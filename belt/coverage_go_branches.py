"""Measure Go condition coverage with gobco: the `go-branches` leg (#1546).

Go's own `go test -cover` counts statements, and an `if` with no `else`
has no block for the path not taken, so the statement figure
`belt coverage-measure`'s `go` leg prints cannot see it. gobco counts each
condition, every operand of `&&` and `||` included, taken both ways.

`measure` takes the `go-branches <percent>` line; every tool's own
output goes to stderr. The figure is held as a floor of its own, the
`go-branches` line of .coverage-floor, under the same law as `rust-branches`:
audit:coverage-go-branches, which is this command (#2706), holds it in
the deep tests through coverage_floor.py's `audited`, and
coverage:adopt derives it (belt/coverage_adopt.py calls `measure` in
process). Never the gate: it re-runs the suite instrumented, one package
at a time, at 6.15 times `go test` (measured on stele).

A command of its own, not a selector of `belt coverage-measure`, which
the gate runs: gobco is the audit's and the adoption's alone (#1546's
ruling).

Both callers measure only where go.mod is tracked, and skip before it;
the audit skips too where the floor has no go-branches line.

Usage:
  belt coverage-go-branches           (in the repository, from its root)

Exit 0 when the figure holds its floor or the audit does not apply; a
refusal is the launcher's to write.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    coverage_floor,
    decoded,
    findings,
    go_toolchain,
    tracked,
    workflow_command,
)
from belt.go_toolchain import run_tool
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from decimal import Decimal

# The third word of gobco's `Condition coverage:` line, each count at most
# what a 64-bit counter prints.
COUNT = re.compile(r"([0-9]{1,20})/([0-9]{1,20})")
LEG = "go-branches"
NOTHING_READ = "measurement that reads nothing must not become a floor"


def toolchain() -> go_toolchain.Toolchain:
    """Find gobco and the real go, and refuse a gobco go cannot feed.

    The real Go directory goes first on PATH. gobco copies the module,
    and its mise.toml with it, to a temporary directory and runs `go
    test` there; through the `go` shim that copy's config is untrusted
    and every run dies "go test .: exit status 1" (measured on stele,
    #1546). gobco runs as its binary, never mise's shim: a shim runs it
    under mise's own environment, which puts the `go` shim back ahead of
    that toolchain (gomu's trap, #1356).

    gobco parses the source with the go/parser it was built with, so one
    built with an older Go than the toolchain it runs under may not read
    this toolchain's syntax. The belt builds it with the repository's
    own go; a stale one, from a cache restored across a Go bump say, is
    built again (#3611) and refused by name where that does not mend it,
    as gomu's is (#1356), and so is a gobco carrying no readable build
    information: belt/go_toolchain.py is the one reader
    of both (#2332).

    Returns:
        The real go, the gobco binary, and the environment every child
        is given.

    """
    return go_toolchain.toolchain("gobco")


def count(where: str, report: str) -> tuple[int, int]:
    """Read the one condition count of a package's gobco report.

    Returns:
        The conditions taken both ways, and all of them.

    Raises:
        findings.RefusedError: the report holds no count, or more than one.

    """
    read = [
        words[2:]
        for words in map(str.split, decoded.lines(report))
        if words[:2] == ["Condition", "coverage:"]
    ]
    found = COUNT.fullmatch(read[0][0]) if len(read) == 1 and read[0] else None
    if found is None:
        raise findings.RefusedError(
            f"gobco printed no condition count in {where} — a", [NOTHING_READ]
        )
    return int(found[1]), int(found[2])


def measure() -> str:
    """Measure every package's condition coverage, one gobco call each.

    One package per call: gobco v1.3.4 panics on more than one
    ("checking multiple packages doesn't work yet"). Default mode, never
    `-branch`: condition coverage counts each operand of `&&` and `||`
    both ways, and `-branch` missed a planted half-taken `a && b`
    (#1546). Only a package's own tests count (there is no -coverpkg),
    and `select` is not covered (gobco's README). gobco works on a copy:
    the tree is never touched.

    Returns:
        The `go-branches <percent>` line.

    Raises:
        findings.RefusedError: `go list` failed, a package's suite fails
            under gobco, or nothing was counted.

    A refused toolchain raises go_toolchain.py's GoRefusedError, a kind
    of it.

    """
    tools = toolchain()
    go, gobco, env = tools.go, tools.binary, tools.env
    listed = run_tool([go, "list", "-f", "{{.Dir}}", "./..."], env)
    if listed.returncode:
        raise findings.RefusedError(f"go list exited {listed.returncode}")
    here = f"{Path.cwd()}/"
    covered = total = 0
    for directory in decoded.lines(listed.stdout):
        where = directory.removeprefix(here)
        done = run_tool([gobco], env | NO_REPOSITORY, Path(directory))
        workflow_command.say_lines(done.stdout, stream=sys.stderr)
        if done.returncode:
            raise findings.RefusedError(
                f"gobco failed in {where} — a suite that does not pass",
                ["under measurement cannot measure a floor"],
            )
        taken, conditions = count(where, done.stdout)
        covered += taken
        total += conditions
    # 0 of 0 is the shape of a run that measured no conditions, never 0%.
    if not total:
        raise findings.RefusedError(
            "gobco counted no conditions in any package — a", [NOTHING_READ]
        )
    return f"{LEG} {covered * 100 / total:.16g}"


def figure() -> list[str]:
    """Measure, as coverage_floor.audited reads a figure.

    A refused measurement ends the command at the launcher.

    Returns:
        The `go-branches <percent>` line.

    """
    return [measure()]


def floor() -> Decimal | Skip:
    """Take the floor the audit holds: the command's first step.

    Returns:
        The leg's floor, or the skip where no go.mod is tracked or the
        floor has no line for the leg.

    """
    if not tracked.has("go.mod"):
        return Skip("no go.mod")
    return coverage_floor.enforced(LEG)


def main(argv: list[str]) -> int:
    """Hold the tree's `go-branches` figure to its floor.

    Returns:
        0 when it holds or the audit does not apply; a refusal ends the
        command at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt coverage-go-branches", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    held = floor()
    if isinstance(held, Skip):
        return skipped(held.why)
    return coverage_floor.audited(LEG, held, figure)
