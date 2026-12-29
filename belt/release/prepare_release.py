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

THE LOCKFILE an ecosystem's own derivation refreshes is declared to the
plan (`--also`) rather than appended after it, so the commit's contents
are one list with one author, the plan's. Cargo refreshes it: the
lockfile's copy of the member versions, offline first. A repository has
one Cargo.lock, its fuzz harness in it (#2930).

THE BURNED TAGS are declared the same way (#1948). `BURNED_TAGS` is what
`belt burn-records tags` read from the forge, and the gate and the tag
job derive this version again with no forge to ask, so before the plan is
derived they are added to the tree's own record, `.burned-tags`
(belt/stele_derive.py), which the release commit then carries. Whether
the plan's base is one of them, and what follows, is the engine's.

THE RELEASE BRANCH is the caller's fact, not the plan's: the engine is
told it and echoes it back only when there is something to release (a
nothing plan is `{"release":false,"records":[]}`, measured on stele
v0.31.0 in a tree with no compatibility record). The step that closes a
Release PR left with nothing to release needs it on exactly that path
(#1260), so it is spelled here, once, and emitted on both paths. One
branch, never one per version: see belt/release/release_pr.py.

PGRX UPGRADE SCRIPTS are derived, never authored: the release workflow
runs `belt generate-pgrx-upgrade` after this step. The old hand-authored
<ext>--<from>--next.sql stub was derived state written by humans, and
forgetting it burned immutable version numbers (#132), so a tracked
leftover stub is a refusal, not a rename.

INPUTS, from the runner: `GITHUB_REPOSITORY` (the notes' URLs),
`RUNNER_TEMP` (where the plan is written) and `GITHUB_OUTPUT`; and from
the step before, `BURNED_TAGS`, comma-separated, which may be unset or
empty. OUTPUTS:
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
from pathlib import Path

from belt import (
    decoded,
    findings,
    inputs,
    pinned,
    stele_derive,
    tracked,
    version_order,
    workflow_command,
)

RELEASE_BRANCH = "release/next"
LOCKFILE = "Cargo.lock"


def run(*argv: str, quiet: bool = False) -> int:
    """Run one command in the tree, its output the step's.

    Returns:
        Its exit status.

    """
    return subprocess.run(argv, stderr=subprocess.DEVNULL if quiet else None).returncode


def record_burns(burned: str) -> None:
    """Add the tags the forge says burned to the tree's record of them.

    Each tag once, in `sort -V` order.
    """
    tags = {*stele_derive.burned_tags(), *burned.split(",")}
    lines = [f"{tag}\n" for tag in sorted(tags, key=version_order.key)]
    stele_derive.BURNED.write_text("".join(lines))


def derive(repo: str, plan: Path, also: str) -> int:
    """Derive the plan and write its tree.

    `also` is the further files the plan carries, comma-separated, or "".

    Returns:
        stele's exit status.

    """
    return run(
        pinned.tool("stele"),
        "derive",
        "release-plan",
        "--git-dir",
        ".",
        "--changelog",
        "CHANGELOG.md",
        "--also",
        also,
        *stele_derive.version_args(),
        *stele_derive.notes_args(repo),
        "--branch",
        RELEASE_BRANCH,
        "--prepare",
        "--out",
        str(plan),
    )


def refresh_lockfile() -> int:
    """Refresh the lockfile's member versions by cargo, offline first.

    Returns:
        0, or the status of the cargo update that failed online.

    """
    update = (pinned.toolchain("cargo"), "update", "--workspace")
    if run(*update, "--offline", quiet=True) == 0:
        return 0
    return run(*update)


def emit(outputs: Path, *lines: str) -> None:
    """Append step outputs."""
    with outputs.open("a") as out:
        out.writelines(f"{line}\n" for line in lines)


def prepare(repo: str, plan_path: Path, outputs: Path, burned: str | None) -> int:
    """Record the burns, derive the plan and its tree, refresh the lockfile, state it.

    Returns:
        The step's exit status.

    Raises:
        findings.RefusedError: the tree tracks a retired --next.sql stub.

    """
    if burned:
        record_burns(burned)
    locked = tracked.has(LOCKFILE)
    also = [LOCKFILE] if locked else []
    if stele_derive.BURNED.is_file():
        also.append(str(stele_derive.BURNED))
    status = derive(repo, plan_path, ",".join(also))
    if status != 0:
        return status
    plan = decoded.as_object(decoded.json_file(plan_path), "the release plan")
    emit(outputs, f"branch={RELEASE_BRANCH}")
    if plan.get("release") is not True:
        print("nothing to release")
        emit(outputs, "release=false")
        return 0
    version = decoded.as_str(plan.get("version"), "the plan's version")
    current = decoded.as_str(plan.get("base", ""), "the plan's base")
    workflow_command.say(f"current: {current or '<no tag yet>'}")
    # Flushed: cargo's own output, or a refusal on stderr, comes next.
    workflow_command.say(f"next:    {version}")
    status = refresh_lockfile() if locked else 0
    if status != 0:
        return status
    stubs = tracked.tracked("*--next.sql")
    if stubs:
        raise findings.RefusedError(
            "--next.sql stubs are retired; upgrade scripts are derived by",
            [
                f"belt generate-pgrx-upgrade. Delete: {' '.join(stubs)}",
                "(A data migration for this cycle belongs in sql/next-data.sql.)",
            ],
        )
    emit(
        outputs,
        "release=true",
        f"version={version}",
        f"current={current}",
        f"plan={plan_path}",
    )
    commit = decoded.as_object(plan.get("commit", {}), "the plan's commit")
    additions = decoded.as_array(commit.get("additions", []), "commit.additions")
    carries = " ".join(decoded.as_str(a, "an addition") for a in additions)
    workflow_command.say(f"prepared {version} ({carries})")
    return 0


def main(argv: list[str]) -> int:
    """Derive the release plan and write the tree it describes.

    An input not set is the reader's refusal, before any other act.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt prepare-release",
        description="Derive the release plan and write the tree it describes",
    ).parse_args(argv)
    return prepare(
        inputs.required("GITHUB_REPOSITORY"),
        Path(inputs.required("RUNNER_TEMP")) / "release-plan.json",
        Path(inputs.required("GITHUB_OUTPUT")),
        os.environ.get("BURNED_TAGS"),
    )
