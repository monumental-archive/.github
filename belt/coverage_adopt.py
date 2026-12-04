"""The two steps of coverage:adopt either side of the repository's `test` (#652).

    belt coverage-adopt start   before `test`
    belt coverage-adopt write   after `test`: measure the run, write the floor

Adoption is a MEASUREMENT, not a guess, and the measurement is the
repository's own `test` run through `measured`, which measures only a
tree whose `.coverage-floor` EXISTS (#1667). So `start` creates the
floor file empty where the tree has none, the task runs `test` by
reference, and `write` reads that run and writes the floor. Nobody
creates a file by hand. A run that dies between the two leaves an empty
floor, which coverage:check refuses by name and the next adopt
overwrites.

A run-list reference to a task that does not exist fails, and
`optional` is not honoured there (measured on mise 2026.11.7), so
`start` refuses a tree with no `test` task by name, before any floor is
created.

`write` is the measurement coverage:adopt always made: every leg the
tree measures, the pgrx majors, the rust-branches line where the
repository declares its nightly (#1359) and the go-branches line where
go.mod is (#1546), then coverage_floor's writer, in this process,
writes it. `belt coverage-measure` is called in this process; the Go
branch script runs as a child. Either's failure is the step's status.
"""

import argparse
import os
import shutil
import subprocess

from belt import coverage_floor, coverage_measure, gate_shard, rust_task, tracked
from belt import findings as writer

LABEL = "coverage:adopt"
NO_TEST = "no test task — adoption measures the repository's own test run;"
REMEDY = (
    'define one whose test command runs through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}"'
    ' -I "${ORG_CANON_DIR:?}/belt" measured'
)
NOTHING = (
    f"{LABEL}: no measurable language (go.mod, Cargo.toml, tracked *.py with a"
    " test task, package.json with vitest, or a floor recording its legs),"
    " nothing to measure"
)
NO_NIGHTLY = (
    f"{LABEL}: no FUZZ_TOOLCHAIN declared, so no rust-branches line"
    " (branch coverage needs the dated nightly)"
)


class Args(argparse.Namespace):
    """The parsed command line."""

    step: str


class ChildError(Exception):
    """A measuring script failed; its status is the step's."""

    def __init__(self, status: int) -> None:
        """Keep the child's status."""
        super().__init__(status)
        self.status = status


def start() -> int:
    """Refuse a tree with no `test` task, else leave a floor file to measure.

    Returns:
        A process exit status.

    """
    mise = shutil.which("mise")
    if mise is None or gate_shard.task_info(mise, "test") is None:
        writer.finding("", NO_TEST, [REMEDY])
        return 1
    floor = coverage_floor.DEFAULT_PATH
    if not floor.is_file():
        floor.write_text("", encoding="utf-8")
    return 0


def measured(script: str) -> str:
    """Run a measuring script of the belt's and read what it printed.

    Returns:
        Its stdout, trailing newlines dropped, as `$(…)` reads it.

    Raises:
        ChildError: the script failed.

    """
    done = subprocess.run(
        [str(rust_task.belt() / script), LABEL],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode:
        raise ChildError(done.returncode)
    return done.stdout.rstrip("\n")


def measuring(*args: str, discover: bool = False) -> str:
    """Call `belt coverage-measure` in this process and read what it printed.

    Discovery (ORG_COVERAGE_DISCOVER) is set for the call alone.

    Returns:
        Its stdout, trailing newlines dropped, as `$(…)` reads it.

    Raises:
        ChildError: the measurement failed, with its status.

    """
    found = {"ORG_COVERAGE_DISCOVER": "1"} if discover else {}
    with coverage_measure.overriding(found):
        status, out = rust_task.call(coverage_measure.main, [LABEL, *args])
    if status:
        raise ChildError(status)
    return out.rstrip("\n")


def legs() -> list[str] | None:
    """Measure every leg the tree owes a floor line.

    Returns:
        The `<leg> <percent>` blocks, in the order the floor takes them;
        None when the tree has no measurable language, after saying so.

    """
    if not measuring("probe", discover=True):
        print(NOTHING)
        return None
    out = [measuring(discover=True)]
    pgrx = measuring("pgrx")
    if pgrx:
        out.append(pgrx)
    if tracked.has("Cargo.toml"):
        if os.environ.get("FUZZ_TOOLCHAIN"):
            out.append(measuring("rust-branches"))
        else:
            print(NO_NIGHTLY)
    if tracked.has("go.mod"):
        out.append(measured("coverage-go-branches.sh"))
    return out


def write() -> int:
    """Measure the run `test` left and write the floor from it.

    Returns:
        A process exit status: a measuring script's own when it fails.

    """
    try:
        found = legs()
    except ChildError as failed:
        return failed.status
    except tracked.GitUnanswerableError as bad:
        writer.finding("", str(bad))
        return 1
    if found is None:
        return 0
    source = "\n".join(found) + "\n"
    return coverage_floor.derive(coverage_floor.DEFAULT_PATH, source, LABEL, adopt=True)


def main(argv: list[str]) -> int:
    """Run one step of coverage:adopt in the working tree.

    Returns:
        A process exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt coverage-adopt",
        description="coverage:adopt's steps either side of the repository's test",
    )
    parser.add_argument("step", choices=("start", "write"))
    args = parser.parse_args(argv, namespace=Args())
    # The task the steps report for, where mise named none (#1934); the
    # measuring scripts inherit it.
    os.environ.setdefault("MISE_TASK_NAME", LABEL)
    return start() if args.step == "start" else write()
