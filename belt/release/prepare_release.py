"""Derive the release plan and write the tree it describes (release phase 1).

`belt prepare-release` is release phase 1, step 1. Org canon;
docs/release.md says where it sits.

THE PLAN'S. Every decision belongs to the engine (stele#155): the
version, the notes, the commit subject, the files the commit carries,
the branch it lands on and the staging ref it is built through are one
typed document, `stele derive release-plan`. This command asks for that
document, applies the parts of it that touch the working tree, and
states the plan's own answers as step outputs. It decides nothing, and
a refusal is the plan's to make: stele exits non-zero on one, naming
each cause, and that status is this step's.

THE NOTES CONVENTION is the org's, stated once in
belt/release/notes.py.

ONE CALL, `--prepare`: the plan is derived and the tree it describes is
written by the same process — the version mirrors (workspace or single
crate, internal path-dependency constraints, CITATION.cff version and
date-released) and the changelog section spliced above the newest one.
Mirrors are parsed for location, byte-spliced and re-read through the
same reader before disk, never pattern-matched, and a drifted mirror
refuses by name rather than being repaired (stele#102, #514). The plan's
own file list is applied rather than a second reading of the tree, so
the document and the tree cannot describe different releases.

THE LOCKFILES an ecosystem's own derivation refreshes are declared to
the plan (`--also`) rather than appended after it, so the commit's
contents are one list with one author, the plan's. Cargo refreshes
them: the lockfile's copy of the member versions, offline first. fuzz/
is its own cargo workspace by cargo-fuzz convention, with a lockfile
that path-depends on the crate being released; left alone it names the
superseded version after every release, and lint:fuzz-build refuses a
stale one (#374), so refreshing it here keeps the Release PR green.

THE RELEASE BRANCH is the caller's fact, not the plan's: the engine is
told it and echoes it back only when there is something to release (a
nothing plan is `{"schema":9,"release":false}`, measured on stele
v0.28.1). The step that closes a Release PR left with nothing to
release needs it on exactly that path (#1260), so it is spelled here,
once, and emitted on both paths. One branch, never one per version:
see belt/release/release_pr.py.

PGRX UPGRADE SCRIPTS are derived, never authored: the release workflow
runs `belt generate-pgrx-upgrade` after this step. The old hand-authored
<ext>--<from>--next.sql stub was derived state written by humans, and
forgetting it burned immutable version numbers (#132), so a tracked
leftover stub is a refusal, not a rename.

INPUTS, from the runner: `GITHUB_REPOSITORY` (the notes' URLs),
`RUNNER_TEMP` (where the plan is written) and `GITHUB_OUTPUT`. OUTPUTS:
`branch` on both paths; `release` (true or false); and on a release
`version`, `current` (the version released FROM, which `belt
generate-pgrx-upgrade` cross-checks against the upgrade graph) and
`plan` (the document `belt release-pr open` executes). The working tree
is left modified; `belt release-pr open` commits it through the API.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from belt import decoded, findings, tracked, typed_std
from belt.release.notes import GROUPS, ORDER

RELEASE_BRANCH = "release/next"
# Each cargo lockfile the release refreshes, and where cargo finds its
# workspace.
LOCKFILES = {
    "Cargo.lock": (),
    "fuzz/Cargo.lock": ("--manifest-path", "fuzz/Cargo.toml"),
}
INPUTS = ("GITHUB_REPOSITORY", "RUNNER_TEMP", "GITHUB_OUTPUT")


def run(*argv: str, quiet: bool = False) -> int:
    """Run one command in the tree, its output the step's.

    Returns:
        Its exit status.

    """
    sys.stdout.flush()
    return subprocess.run(
        [typed_std.on_path(argv[0]), *argv[1:]],
        stderr=subprocess.DEVNULL if quiet else None,
        check=False,
    ).returncode


def derive(repo: str, plan: Path) -> int:
    """Derive the plan and write the tree it describes.

    Returns:
        stele's exit status.

    """
    url = f"https://github.com/{repo}"
    also = ",".join(lock for lock in LOCKFILES if tracked.has(lock))
    return run(
        "stele",
        "derive",
        "release-plan",
        "--git-dir",
        ".",
        "--changelog",
        "CHANGELOG.md",
        *(("--also", also) if also else ()),
        "--groups",
        GROUPS,
        "--group-order",
        ORDER,
        "--breaking-group",
        "Breaking",
        "--compare-url",
        f"{url}/compare/",
        "--release-url",
        f"{url}/releases/tag/",
        "--pull-url",
        f"{url}/pull/",
        "--branch",
        RELEASE_BRANCH,
        "--prepare",
        "--out",
        str(plan),
    )


def refresh_lockfiles() -> int:
    """Refresh each cargo workspace's lockfile, offline first, by cargo.

    Returns:
        0, or the status of the cargo update that failed online.

    """
    for lock, where in LOCKFILES.items():
        if not tracked.has(lock):
            continue
        update = ("cargo", "update", "--workspace", *where)
        if run(*update, "--offline", quiet=True) == 0:
            continue
        status = run(*update)
        if status != 0:
            return status
    return 0


def emit(outputs: Path, *lines: str) -> None:
    """Append step outputs."""
    with outputs.open("a", encoding="utf-8") as out:
        out.writelines(f"{line}\n" for line in lines)


def prepare(repo: str, plan_path: Path, outputs: Path) -> int:
    """Derive the plan, write its tree, refresh the lockfiles, state it.

    Returns:
        The step's exit status.

    """
    status = derive(repo, plan_path)
    if status != 0:
        return status
    plan = decoded.as_object(
        decoded.load_json(plan_path.read_text(encoding="utf-8")), "the release plan"
    )
    emit(outputs, f"branch={RELEASE_BRANCH}")
    if plan.get("release") is not True:
        print("nothing to release", flush=True)
        emit(outputs, "release=false")
        return 0
    version = decoded.as_str(plan.get("version"), "the plan's version")
    base = plan.get("base")
    current = decoded.as_str(base, "the plan's base") if base is not None else ""
    print(f"current: {current or '<no tag yet>'}", flush=True)
    print(f"next:    {version}", flush=True)
    status = refresh_lockfiles()
    if status != 0:
        return status
    stubs = tracked.tracked("*--next.sql")
    if stubs:
        findings.finding(
            "",
            "--next.sql stubs are retired; upgrade scripts are derived by",
            [
                f"belt generate-pgrx-upgrade. Delete: {' '.join(stubs)}",
                "(A data migration for this cycle belongs in sql/next-data.sql.)",
            ],
        )
        return 1
    emit(
        outputs,
        "release=true",
        f"version={version}",
        f"current={current}",
        f"plan={plan_path}",
    )
    commit = decoded.as_object(plan.get("commit") or {}, "the plan's commit")
    additions = decoded.as_array(commit.get("additions") or [], "commit.additions")
    carries = " ".join(decoded.as_str(a, "an addition") for a in additions)
    print(f"prepared {version} ({carries})", flush=True)
    return 0


def main(argv: list[str]) -> int:
    """Derive the release plan and write the tree it describes.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt prepare-release",
        description="Derive the release plan and write the tree it describes",
    ).parse_args(argv)
    for name in INPUTS:
        if not os.environ.get(name):
            findings.finding("", f"{name} must be set")
            return 1
    return prepare(
        os.environ["GITHUB_REPOSITORY"],
        Path(os.environ["RUNNER_TEMP"]) / "release-plan.json",
        Path(os.environ["GITHUB_OUTPUT"]),
    )
