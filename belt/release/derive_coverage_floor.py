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
falls" rather than a release-time copy of it; this command calls its
writer in process. If a leg measures below its floor (the line the
gate already held, so a merged pull request cannot red this step,
#1786) the writer refuses by the leg's name and this step fails the
Release PR, loudly, before a version number is spent. A floor file in
the shape before #2143 is refused the same way, naming
`mise run coverage:adopt`: a release never migrates it.

The gate already measured this commit (#1622): the merge queue's run
judged the tree that lands, and kept the leg lines coverage:check held
to the floor as `coverage-figures-<sha>`. This reads that artifact
through `gh api` with GH_TOKEN when every fact about it is this
commit's (belt/release/coverage_figures.py decides each one) and names
the run it read; otherwise it says why, and measures the way the gate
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

from belt import coverage_floor, findings, rust_task, typed_std
from belt.release import coverage_figures as figures

LABEL = figures.LABEL
MEASURE = "coverage-measure.sh"
NO_FORGE = "no GH_TOKEN or GITHUB_REPOSITORY"
# coverage:check's own output is the log's, as `>&2` made it.
STDERR = 2


class ChildError(Exception):
    """A measuring child failed; its status is the step's."""

    def __init__(self, status: int) -> None:
        """Keep the child's status."""
        super().__init__(status)
        self.status = status


def forge(path: str) -> bytes:
    """Read one `gh api` answer, its standard error the step's.

    Returns:
        The body gh printed.

    Raises:
        RefusedError: gh failed, so the answer is not the forge's.

    """
    sys.stderr.flush()
    done = subprocess.run(
        [typed_std.on_path("gh"), "api", path],
        stdout=subprocess.PIPE,
        check=False,
    )
    if done.returncode:
        msg = f"gh api {path} exited {done.returncode}"
        raise figures.RefusedError(msg)
    return done.stdout


def read(sha: str, leg: str = "") -> str:
    """Read one artifact's figures: the gate job's, or one pgrx job's.

    Returns:
        Its leg lines; empty, after saying why, when anything about the
        artifact is refused, so the caller measures.

    """
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not os.environ.get("GH_TOKEN") or not repo:
        print(f"{LABEL}: not reading the gate's figures: {NO_FORGE}", file=sys.stderr)
        return ""
    name = figures.name(sha, leg)
    api = f"repos/{repo}/actions"
    try:
        listing = figures.parse(forge(f"{api}/artifacts?name={name}&per_page=100"))
        choice = figures.choose(listing, sha, leg)
        where = figures.judge(figures.parse(forge(f"{api}/runs/{choice.run}")), sha)
        zipped = forge(f"{api}/artifacts/{choice.artifact}/zip")
        legs = figures.figures(figures.unpack(zipped), leg)
    except figures.RefusedError as refused:
        print(f"{LABEL}: not reading the gate's figures: {refused}", file=sys.stderr)
        return ""
    print(f"{LABEL}: read {name} from {where}", file=sys.stderr)
    return legs


def child(*args: str) -> str:
    """Run the belt's coverage measurement and read what it printed.

    Returns:
        Its stdout, trailing newlines dropped, as `$(…)` reads it.

    Raises:
        ChildError: it failed.

    """
    sys.stderr.flush()
    done = subprocess.run(
        [str(rust_task.belt() / MEASURE), LABEL, *args],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode:
        raise ChildError(done.returncode)
    return done.stdout.rstrip("\n")


def measured(sha: str) -> str | None:
    """Measure the gate's legs the way the gate does (#1667).

    coverage:check depends on the repository's `test`, whose test
    command runs through `measured`, and keeps the leg lines it read in
    coverage-figures.txt (#1622), so the flags cannot drift from the
    gate's.

    Returns:
        The leg lines; None, after a finding, when coverage:check failed.

    """
    print(f"{LABEL}: measuring {sha}", file=sys.stderr)
    sys.stderr.flush()
    with tempfile.TemporaryDirectory() as reports:
        done = subprocess.run(
            [typed_std.on_path("mise"), "run", "coverage:check"],
            stdout=STDERR,
            env=os.environ | {"ORG_COVERAGE_REPORTS": reports},
            check=False,
        )
        if done.returncode:
            findings.finding("", f"coverage:check failed measuring {sha} (above)")
            return None
        return (Path(reports) / figures.FILE).read_text(encoding="utf-8")


def extension(sha: str) -> str:
    """Read, or else measure, every major the `pgrx` selector measures.

    Returns:
        The `pgrx-pgNN` leg lines; empty where there is no extension.

    """
    majors = child("pgrx-majors").split()
    if not majors:
        return ""
    read_legs = [read(sha, f"pgrx-pg{major}") for major in majors]
    unread = [
        f"pg{major}" for major, got in zip(majors, read_legs, strict=True) if not got
    ]
    if not unread:
        return "".join(read_legs)
    print(
        f"{LABEL}: no figure read for the extension at {' '.join(unread)};"
        " measuring every major",
        file=sys.stderr,
    )
    return child("pgrx")


def emit(files: str) -> None:
    """State the files the release commit carries, where a step reads it."""
    outputs = os.environ.get("GITHUB_OUTPUT")
    if outputs:
        with Path(outputs).open("a", encoding="utf-8") as out:
            out.write(f"files={files}\n")


def derive(version: str) -> int:
    """Read or measure every leg, then re-derive the floor from them.

    Returns:
        The step's exit status.

    """
    # Opt-in, unchanged and explicit (#652): a repository with no floor
    # has adopted no coverage ratchet and owes nothing.
    if not coverage_floor.DEFAULT_PATH.is_file():
        print(f"no {coverage_floor.DEFAULT_PATH}, skipped")
        emit("")
        return 0
    sha = subprocess.run(
        [typed_std.on_path("git"), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    ).stdout.strip()
    legs = read(sha) or measured(sha)
    if legs is None:
        return 1
    try:
        pgrx = extension(sha)
    except ChildError as failed:
        return failed.status
    source = f"{legs}\n{pgrx}\n"
    status = coverage_floor.derive(
        coverage_floor.DEFAULT_PATH, source, f"v{version}", adopt=False
    )
    if status == 0:
        emit(str(coverage_floor.DEFAULT_PATH))
    return status


def main(argv: list[str]) -> int:
    """Re-derive the coverage floor for the release VERSION names.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt derive-coverage-floor",
        description="Re-derive the coverage floor from the tree being released",
    ).parse_args(argv)
    # The task the step reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", LABEL)
    version = os.environ.get("VERSION")
    if not version:
        findings.finding("", "VERSION must be set (the version being released)")
        return 1
    return derive(version)
