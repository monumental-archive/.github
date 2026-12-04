"""Measure Go condition coverage with gobco: the `go-branches` leg (#1546).

Go's own `go test -cover` counts statements, and an `if` with no `else`
has no block for the path not taken, so the statement figure
`belt coverage-measure`'s `go` leg prints cannot see it. gobco counts each
condition, every operand of `&&` and `||` included, taken both ways.

Prints `go-branches <percent>` on stdout and nothing else; every tool's
own output goes to stderr, so a caller may read stdout as data. The
figure is held as a floor of its own, the `go-branches` line of
.coverage-floor, under the same law as `rust-branches`:
audit:coverage-go-branches holds it on the Monday cron and
coverage:adopt derives it (belt/coverage_adopt.py calls `measured` in
process). Never the gate: it re-runs the suite instrumented, one package
at a time, at 6.15 times `go test` (measured on stele).

A command of its own, not a selector of `belt coverage-measure`, so
that the gate's tool derivation (#1410), which reads every call in the
scripts a gate task runs, sees gobco called by the audit task alone (#1546's
ruling).

Both callers measure only where go.mod is tracked, and skip before it.

Usage:
  belt coverage-go-branches           (in the repository, from its root)

Exit 0 with the figure on stdout, 1 with a finding.
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from belt import findings, mutants_go
from belt.mutants_go import RefusedError, run_tool

GOBCO = "go:github.com/rillig/gobco"
# The third word of gobco's `Condition coverage:` line.
COUNT = re.compile(r"([0-9]+)/([0-9]+)")
NOTHING_READ = "measurement that reads nothing must not become a floor"


def toolchain() -> tuple[str, str, dict[str, str]]:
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
    own go; a stale local binary or a cache restored across a Go bump is
    refused by name, as gomu's is (#1356). An unreadable version is
    older.

    Returns:
        The real go, the gobco binary, and the environment every child
        is given.

    Raises:
        RefusedError: go or gobco is missing, go resolves to anything
            but the toolchain's own, or gobco was built with an older Go.

    """
    first = shutil.which("go")
    if first is None:
        msg = "go.mod present but go missing — pin go in mise.toml"
        raise RefusedError(msg)
    found = shutil.which("gobco")
    if found is None:
        msg = "gobco missing — the belt pins it lazy; install it by name:"
        raise RefusedError(msg, [f"  mise install {GOBCO}"])
    gobco = mutants_go.binary(found, "gobco")
    goroot = run_tool([first, "env", "GOROOT"]).stdout.strip()
    go = f"{goroot}/bin/go"
    path = f"{goroot}/bin{os.pathsep}{os.environ.get('PATH', '')}"
    env = os.environ | {"PATH": path}
    resolved = shutil.which("go", path=path)
    if resolved != go:
        msg = f"go resolves to {resolved}, not {go}"
        raise RefusedError(msg)
    report = run_tool([go, "version", "-m", gobco], env).stdout.splitlines()
    words = report[0].split() if report else []
    built = words[1] if len(words) > 1 else ""
    running = run_tool([go, "env", "GOVERSION"], env).stdout.strip()
    if mutants_go.older(built, running):
        spelled = built if mutants_go.release(built) else "an unreadable Go"
        msg = (
            f"{gobco} was built with {spelled}, older than"
            f" the {running} it runs under —"
        )
        raise RefusedError(
            msg, ["rebuild it with the repository's go:", f"  mise install {GOBCO}"]
        )
    return go, gobco, env


def count(where: str, report: str) -> tuple[int, int]:
    """Read the one condition count of a package's gobco report.

    Returns:
        The conditions taken both ways, and all of them.

    Raises:
        RefusedError: the report holds no count, or more than one.

    """
    lines = [[*line.split(), ""] for line in report.splitlines()]
    read = [words[2] for words in lines if words[:2] == ["Condition", "coverage:"]]
    found = COUNT.fullmatch(read[0]) if len(read) == 1 else None
    if found is None:
        msg = f"gobco printed no condition count in {where} — a"
        raise RefusedError(msg, [NOTHING_READ])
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
        RefusedError: the toolchain is refused, `go list` failed, a
            package's suite fails under gobco, or nothing was counted.

    """
    go, gobco, env = toolchain()
    listed = run_tool([go, "list", "-f", "{{.Dir}}", "./..."], env)
    if listed.returncode:
        msg = f"go list exited {listed.returncode}"
        raise RefusedError(msg)
    here = f"{Path.cwd()}/"
    covered = total = 0
    for directory in listed.stdout.splitlines():
        where = directory.removeprefix(here)
        done = run_tool([gobco], env, Path(directory))
        sys.stderr.write(done.stdout)
        if done.returncode:
            msg = f"gobco failed in {where} — a suite that does not pass"
            raise RefusedError(msg, ["under measurement cannot measure a floor"])
        taken, conditions = count(where, done.stdout)
        covered += taken
        total += conditions
    # 0 of 0 is the shape of a run that measured no conditions, never 0%.
    if not total:
        msg = "gobco counted no conditions in any package — a"
        raise RefusedError(msg, [NOTHING_READ])
    return f"go-branches {covered * 100 / total:.16g}"


def measured() -> str | None:
    """Measure, or say why not as the task's finding.

    Returns:
        The `go-branches <percent>` line; None after a finding.

    """
    try:
        return measure()
    except RefusedError as refused:
        findings.finding("", refused.message, refused.detail)
        return None


def main(argv: list[str]) -> int:
    """Print the tree's `go-branches` figure.

    Returns:
        The command's status.

    """
    argparse.ArgumentParser(
        prog="belt coverage-go-branches", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    line = measured()
    if line is None:
        return 1
    print(line)
    return 0
