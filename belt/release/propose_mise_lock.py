"""Propose the lock the lock audit wrote as a reviewed PR (#2728).

Org canon, run by repo-dependencies.yml's `propose-lock` job, which
runs no repository code and is the only job of that workflow to mint a
token.

    belt propose-mise-lock staged    say whether there is a lock to propose
    belt propose-mise-lock check     refuse any entry that is no mise.lock
    belt propose-mise-lock propose   check, then commit and open the PR

`audit:lock-idempotent` (belt/lock_idempotent.py), run with
LOCK_CANDIDATES, writes each drifted lock's fresh text at its
repository path and the finding's words to a summary beside them, and
its job uploads both as one artifact, `mise-lock-candidates`. The
proposal is the very file the audit judged: one resolver run, so the
audit calls the merged lock clean by construction.

CANDIDATES is that artifact's candidates tree, and its summary is
`<CANDIDATES>.md`. The artifact was written by the job that ran
`mise lock` on the repository's config, so its paths are input, not
instructions. The whole artifact is refused, red and naming each path,
unless every entry is a regular file at

    mise.lock
    <dirs>/mise.lock

with every segment `[A-Za-z0-9._-]+` and none `.` or `..`, and the
summary is a regular file. A refused artifact commits nothing.

`staged` writes `staged=true` only when a lock was handed over AND the
caller passed the release App's key (KEY_PASSED). A lock with no key
ends the job green before the mint, saying the caller's stub passes no
`app-private-key`: a repository that has not added that line yet is not
red for it.

`propose` hands every lock to belt/release/proposal.py's one proposer:
ONE signed commit on the branch `mise-lock`, on its head when it exists,
else created from the default branch's head, then its pull request
opened or updated with the summary as its body. Nothing merges it.

This command exists because a hosted Renovate runs `mise lock` in safe
mode, which ignores the belt's `locked_verify_provenance`. If a mise or
Renovate release lets that run honour the setting, the job and this
command are deleted and Renovate's lock maintenance does this.

Inputs: CANDIDATES; for `staged` also GITHUB_OUTPUT and KEY_PASSED; for
`propose` also GH_TOKEN (the release App's token), APP_SLUG,
GITHUB_REPOSITORY and DEFAULT_BRANCH.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from belt import decoded, findings, lock_idempotent
from belt.release import proposal
from belt.release.release_pr import unset

BRANCH = "mise-lock"
TITLE = "build: regenerate mise.lock to what mise lock writes today"
LOCK = "mise.lock"
_OUTSIDE = "outside mise.lock and <dirs>/mise.lock"

CANDIDATES = (("CANDIDATES", "the downloaded mise-lock-candidates artifact"),)
STAGED_INPUTS = (
    *CANDIDATES,
    ("GITHUB_OUTPUT", ""),
    ("KEY_PASSED", "whether the caller passed app-private-key"),
)
PROPOSE_INPUTS = (
    ("GH_TOKEN", "the release App token"),
    ("GITHUB_REPOSITORY", ""),
    ("DEFAULT_BRANCH", ""),
    ("APP_SLUG", "the create-github-app-token app-slug output"),
)


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


def lock_path_refusal(path: str) -> str:
    """Say why a path is no lock's path.

    Returns:
        The reason, or the empty string for `mise.lock` or
        `<dirs>/mise.lock`.

    """
    why = proposal.segment_refusal(path)
    if why:
        return why
    if path.rsplit("/", 1)[-1] == LOCK:
        return ""
    return _OUTSIDE


def check(candidates: Path) -> list[str]:
    """Hold the artifact's locks to their shape and its summary to a file.

    Returns:
        The artifact's locks, as repository paths, in path order.

    Raises:
        findings.RefusedError: an entry is no lock at a lock's path, or
            the summary beside the candidates is no regular file.

    """
    files = proposal.check(candidates, lock_path_refusal)
    summary = lock_idempotent.summary(candidates)
    if summary.is_symlink() or not summary.is_file():
        msg = f"{summary} is not the lock audit's summary; nothing is committed"
        raise findings.RefusedError(msg)
    return files


def body(summary: Path) -> str:
    """Write the pull request's body: the audit's finding for each lock.

    Returns:
        The body.

    """
    said = decoded.load_text(summary.read_bytes()).rstrip("\n")
    return (
        "`audit:lock-idempotent` regenerated these locks under the belt's\n"
        "settings, and each is not what is committed (#2728):\n\n"
        f"```text\n{said}\n```\n\n"
        "This pull request's own gate installs every tool from the proposed\n"
        "lock under `locked_verify_provenance`, which is the proof that the\n"
        "newly resolved entries install and verify (#904). Nothing merges it\n"
        "automatically."
    )


def staged_mode() -> int:
    """Run `staged`: a lock to propose, and the key to propose it with.

    Returns:
        0: nothing staged, or no key passed, ends the job green.

    """
    anything = proposal.holds_a_file(Path(os.environ["CANDIDATES"]))
    keyed = os.environ["KEY_PASSED"] == "true"
    proposal.write_staged(staged=anything and keyed)
    if not anything:
        print("nothing staged: every lock is what `mise lock` writes today")
    elif not keyed:
        print(
            "a lock is staged, but the caller's stub passes no app-private-key,"
            " so nothing is proposed: its dependencies job passes"
            " secrets.TAG_MINT_APP_PRIVATE_KEY as app-private-key"
            " (workflow-templates/dependencies.yml)"
        )
    return 0


def check_mode() -> int:
    """Run `check`; a refused artifact ends the command at the launcher.

    Returns:
        0.

    """
    files = check(Path(os.environ["CANDIDATES"]))
    print(f"the artifact holds {len(files)} lock(s), every one at a lock's path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then commit and open the PR.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0.

    """
    candidates = Path(os.environ["CANDIDATES"])
    files = check(candidates)
    proposal.propose(
        BRANCH,
        TITLE,
        body(lock_idempotent.summary(candidates)),
        {path: (candidates / path).read_bytes() for path in files},
    )
    return 0


MODES = {
    "staged": (staged_mode, STAGED_INPUTS, "say whether there is a lock to propose"),
    "check": (check_mode, CANDIDATES, "refuse any entry that is no mise.lock"),
    "propose": (
        propose_mode,
        (*CANDIDATES, *PROPOSE_INPUTS),
        "check, then commit and open the PR",
    ),
}


def main(argv: list[str]) -> int:
    """Run one mode of the proposal.

    Returns:
        The step's exit status: 1 when an input is unset.

    """
    parser = argparse.ArgumentParser(
        prog="belt propose-mise-lock",
        description="Propose the lock the lock audit wrote as a PR",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, (_, _, words) in MODES.items():
        modes.add_parser(name, help=words)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    mode, inputs, _ = MODES[args.mode]
    if unset(inputs):
        return 1
    return mode()
