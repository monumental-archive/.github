"""lint:release-stub: a versioned repo carries its release stubs and changelog.

The task's file has the reasons; this is its
logic (#2191). A tree that does not track .github/workflows/release.yml
is no versioned repository, a skip, said so (#2706). After it,
each of the archetype's two stubs is judged:

  not tracked: `(missing)`;
  declaring `workflow_call` (belt/release_phases.py's reading): in the
  canon these two files ARE the reusable implementations, not caller
  stubs, and the canon's wiring is self-release.yml's local `uses:`,
  exercised on every push to main; not judged;
  otherwise some job must call the canon's workflow of the stub's own
  name, pinned to a full commit SHA
  (`uses: <canon>/.github/workflows/<stub>.yml@<40 hex>`), or it is
  `(no pinned org uses)`.

Each stub is read through belt/workflow_yaml.py, yq: a job's `uses`
as the document holds it, so a commented-out line is no call. The
canon's coordinates are `identity.repository()` (#579), whose refusal
is the launcher's finding.

A root CHANGELOG.md must be tracked, not merely present: the release
runs from a checkout of the ref, so an untracked file on somebody's
disk is not the file the deriver will read.

Usage:
  belt release-stub          (in the repository, from its root)

Exit 0 with one line; 1 with a finding for broken stubs and one for a
missing changelog, when the identity cannot be read, or when git
cannot answer (belt/launcher.py's finding); 2 when a stub cannot be
read. Stdlib plus yq.
"""

from __future__ import annotations

import argparse
import re
from pathlib import PurePath

from belt import decoded, findings, identity, tracked, workflow_command, workflow_yaml
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
RELEASE = ".github/workflows/release.yml"
STUBS = (RELEASE, ".github/workflows/publish.yml")
CHANGELOG = "CHANGELOG.md"


def called(document: dict[str, object], canon: str, stub: str) -> bool:
    """Say whether some job calls the canon's workflow of the stub's name.

    Returns:
        True when a job's `uses` is that workflow at a full commit SHA.

    """
    name = PurePath(stub).name
    pinned = re.compile(
        rf"{re.escape(canon)}/\.github/workflows/{re.escape(name)}@[0-9a-f]{{40}}"
    )
    return any(
        isinstance(uses := job.get("uses"), str) and pinned.fullmatch(uses)
        for job in workflow_yaml.jobs(document).values()
    )


def broken(canon: str) -> tuple[list[str], list[decoded.UndecodableError]]:
    """Judge the archetype's two stubs, each whatever the other's state.

    A git that cannot say whether a stub is tracked is the error
    `tracked.has` raises. A tracked stub yq cannot read, or not of a
    workflow's shape, is refused by name and judged no further; the
    other stub is still judged (#2500).

    Returns:
        One `<stub>(<fault>)` per broken stub, in STUBS's order; then
        the refusal of each stub that cannot be read as a workflow.

    """
    bad: list[str] = []
    refused: list[decoded.UndecodableError] = []
    for stub in STUBS:
        if not tracked.has(stub):
            bad.append(f"{stub}(missing)")
            continue
        try:
            document = workflow_yaml.document(stub)
            reusable = "workflow_call" in workflow_yaml.events(document)
            if not reusable and not called(document, canon, stub):
                bad.append(f"{stub}(no pinned org uses)")
        except decoded.UndecodableError as err:
            refused.append(decoded.UndecodableError(str(err), subject=stub))
    return bad, refused


def main(argv: list[str]) -> int:
    """Hold a versioned repo to its release stubs and changelog.

    Every stub and the changelog are judged before the one return: a
    stub that cannot be read hides neither the other nor the changelog
    (#2500).

    Returns:
        0 when both are in place, or no release.yml is tracked; EXIT_RED
        with a finding for each fault, or when the identity cannot be read;
        EXIT_ERROR when a stub cannot be read, after every other finding
        is said.

    """
    argparse.ArgumentParser(
        prog="belt release-stub", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(RELEASE):
        return skipped("no release.yml, not a versioned repo")
    canon = identity.repository()
    bad, refused = broken(canon)
    changelog = tracked.has(CHANGELOG)
    for refusal in refused:
        refusal.write()
    if bad:
        remedy = (
            "give each a table in .github/canon.toml and run mise run"
            " fix:canon-files; the publish.yml filename is load-bearing"
        )
        findings.finding(
            "", f"versioned repo with broken release stubs: {' '.join(bad)}", [remedy]
        )
    if not changelog:
        remedy = (
            f"copy scaffold/{CHANGELOG} from {canon};"
            " the release path derives its notes into it"
        )
        findings.finding(
            "", f"versioned repo with no tracked root {CHANGELOG}", [remedy]
        )
    if refused:
        return EXIT_ERROR
    if bad or not changelog:
        return EXIT_RED
    workflow_command.say("lint:release-stub: ok")
    return 0
