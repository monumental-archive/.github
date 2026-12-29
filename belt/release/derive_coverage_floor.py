"""Release phase 1, step 1c: re-derive the coverage floor (#652).

    VERSION=<version> belt derive-coverage-floor

The floor is DERIVED STATE, like the version, the changelog and the
pgrx upgrade scripts beside it: the machinery measures, writes each
leg's own `floor = min(90, measured - band)` (#2143), and the file
rides the release commit (the cap, #1786). It was a hand-typed number
until the org measured what that costs: stele's ceiling fell 6.5
points in two days with nothing red and nothing noticed, because the
floor sat far enough below the ceiling that the headroom became a
landing zone.

The ratchet law lives in belt/coverage_floor.py, with the drift check
`coverage:check` runs, so there is one definition of "the floor never
falls" rather than a release-time copy of it. This command reads the
floor, through `coverage_floor.load`, before it asks the forge or
measures anything (#2893): no file is its skip, and a file that does not
hold to its law ends the step in `load`'s refusal, each problem naming
its own remedy. It hands the lawful record to `coverage_floor.derive`,
which only ratchets. If a leg measures below its floor (the line the
gate already held, so a merged pull request cannot red this step,
#1786) it refuses by the leg's name and this step fails the Release PR,
loudly, before a version number is spent. A floor file in the shape
before #2143 is one `load` refuses, naming `mise run coverage:adopt`: a
release never migrates it.

The gate already measured this commit (#1622): the merge queue's run
judged the tree that lands, and kept the leg lines coverage:check held
to the floor as `coverage-figures-<sha>`. This reads that artifact
through `gh api` with GH_TOKEN when every fact about it is this
commit's (belt/release/coverage_figures.py decides each one) and names
the run it read. The push run of the merged commit keeps one of the same
name, and may still be going, so each is tried until one is read (#3640).
Where none is, it says why for each, and measures the way the gate
does, through `mise run coverage:check`. A pgrx extension's
`pgrx-pgNN` legs (#1656) are kept by the gate's pgrx jobs, one artifact
per major (#1692): every major the `pgrx` selector measures is read,
and any one missing or refused measures the extension at every major,
never a floor from some majors read and others measured.

Writes the GITHUB_OUTPUT key `files`: `.coverage-floor` when there is a
floor to carry, else empty. Leaves the working tree modified; `belt
release-pr open` commits it through the API, as EXTRA_FILES.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import (
    coverage_floor,
    coverage_measure,
    decoded,
    findings,
    inputs,
    pinned,
    tracked,
    workflow_command,
)
from belt.release import coverage_figures as figures
from belt.skipped import skipped

LABEL = figures.LABEL
NO_FORGE = "no GH_TOKEN or GITHUB_REPOSITORY"
# coverage:check's own output is the log's, as `>&2` made it.
STDERR = 2


def forge(path: str) -> bytes:
    """Read one `gh api` answer, its standard error the step's.

    Returns:
        The body gh printed.

    Raises:
        findings.RefusedError: gh failed, so the answer is not the forge's.

    """
    sys.stderr.flush()
    done = subprocess.run(
        [pinned.tool("gh"), "api", path],
        stdout=subprocess.PIPE,
    )
    if done.returncode:
        raise findings.RefusedError(f"gh api {path} exited {done.returncode}")
    return done.stdout


def say_unread(why: object) -> None:
    """Say in the step's log why figures the gate may have kept were not read."""
    workflow_command.say(
        f"{LABEL}: not reading the gate's figures: {why}", stream=sys.stderr
    )


def read(sha: str, leg: str = "") -> str:
    """Read one job's figures: the gate job's, or one pgrx job's.

    Returns:
        The leg lines of the first artifact nothing about which is
        refused; empty where there is none, so the caller measures. Each
        refusal is said.

    """
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not os.environ.get("GH_TOKEN") or not repo:
        say_unread(NO_FORGE)
        return ""
    # Out of the `try`: no `gh` of the belt's is red, never a reason to measure.
    pinned.tool("gh")
    name = figures.name(sha, leg)
    api = f"repos/{repo}/actions"
    try:
        listing = figures.parse(forge(f"{api}/artifacts?name={name}&per_page=100"))
        candidates = figures.choose(listing, sha, leg)
    except findings.RefusedError as refused:
        say_unread(refused)
        return ""
    for candidate in candidates:
        try:
            run = figures.parse(forge(f"{api}/runs/{candidate.run}"))
            where = figures.judge(run, sha)
            zipped = forge(f"{api}/artifacts/{candidate.artifact}/zip")
            legs = figures.figures(figures.unpack(zipped), leg)
        except findings.RefusedError as refused:
            say_unread(refused)
            continue
        workflow_command.say(f"{LABEL}: read {name} from {where}", stream=sys.stderr)
        return legs
    return ""


def measured(sha: str) -> str:
    """Measure the gate's legs the way the gate does (#1667).

    coverage:check depends on the repository's `test`, whose test
    command runs through `measured`, and keeps the leg lines it read in
    coverage-figures.txt (#1622), so the flags cannot drift from the
    gate's.

    Returns:
        The leg lines.

    Raises:
        findings.RefusedError: coverage:check failed.

    """
    workflow_command.say(f"{LABEL}: measuring {sha}", stream=sys.stderr)
    sys.stderr.flush()
    with tempfile.TemporaryDirectory() as reports:
        done = subprocess.run(
            ["mise", "run", "coverage:check"],
            stdout=STDERR,
            env=os.environ | {"ORG_COVERAGE_REPORTS": reports},
        )
        if done.returncode:
            raise findings.RefusedError(
                f"coverage:check failed measuring {sha} (above)"
            )
        return decoded.text_file(Path(reports) / figures.FILE)


def extension(sha: str) -> str:
    """Read, or else measure, every major the `pgrx` selector measures.

    Returns:
        The `pgrx-pgNN` leg lines; empty where there is no extension.

    """
    majors = coverage_measure.lines(LABEL, "pgrx-majors")
    if not majors:
        return ""
    read_legs = [(major, read(sha, f"pgrx-pg{major}")) for major in majors]
    unread = [f"pg{major}" for major, got in read_legs if not got]
    if not unread:
        return "".join(got for _, got in read_legs)
    workflow_command.say(
        f"{LABEL}: no figure read for the extension at {' '.join(unread)};"
        " measuring every major",
        stream=sys.stderr,
    )
    return "\n".join(coverage_measure.lines(LABEL, "pgrx"))


def emit(files: str) -> None:
    """State the files the release commit carries, where a step reads it."""
    outputs = os.environ.get("GITHUB_OUTPUT")
    if outputs:
        with Path(outputs).open("a") as out:
            out.write(f"files={files}\n")


def derive(version: str) -> int:
    """Read or measure every leg, then re-derive the floor from them.

    Returns:
        0: the floor is written, or there is none to re-derive. A floor
        the law refuses, a failed measurement and a leg that would fall
        each end the step at the launcher.

    """
    # Opt-in, unchanged and explicit (#652): a repository with no floor
    # has adopted no coverage ratchet and owes nothing.
    record = coverage_floor.load(coverage_floor.DEFAULT_PATH)
    if record is None:
        emit("")
        return skipped(f"no {coverage_floor.DEFAULT_PATH}")
    command = ["rev-parse", "HEAD"]
    sha = tracked.answer("name the commit to measure", command).decode().strip()
    legs = read(sha) or measured(sha)
    source = f"{legs}\n{extension(sha)}\n"
    coverage_floor.derive(coverage_floor.DEFAULT_PATH, record, source, f"v{version}")
    emit(str(coverage_floor.DEFAULT_PATH))
    return 0


def main(argv: list[str]) -> int:
    """Re-derive the coverage floor for the release VERSION names.

    No VERSION is the input reader's refusal.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt derive-coverage-floor",
        description="Re-derive the coverage floor from the tree being released",
    ).parse_args(argv)
    # The task the step reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", LABEL)
    return derive(inputs.required("VERSION", "the version being released"))
