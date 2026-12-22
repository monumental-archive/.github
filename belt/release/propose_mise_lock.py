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
from pathlib import Path

from belt import decoded, findings, inputs, lock_idempotent
from belt.release import proposal

BRANCH = "mise-lock"
TITLE = "build: regenerate mise.lock to what mise lock writes today"
LOCK = "mise.lock"
_OUTSIDE = "outside mise.lock and <dirs>/mise.lock"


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


def artifact() -> Path:
    """Read CANDIDATES, the input every mode takes.

    Returns:
        The artifact's candidates tree.

    """
    return Path(
        inputs.required("CANDIDATES", "the downloaded mise-lock-candidates artifact")
    )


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
        raise findings.RefusedError(
            f"{summary} is not the lock audit's summary; nothing is committed"
        )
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
    candidates = artifact()
    outputs = Path(inputs.required("GITHUB_OUTPUT"))
    passed = inputs.required("KEY_PASSED", "whether the caller passed app-private-key")
    anything = proposal.holds_a_file(candidates)
    keyed = passed == "true"
    proposal.write_staged(outputs, staged=anything and keyed)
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
    files = check(artifact())
    print(f"the artifact holds {len(files)} lock(s), every one at a lock's path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then commit and open the PR.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0.

    """
    candidates = artifact()
    inputs.required("GH_TOKEN", "the release App token")
    repo = inputs.required("GITHUB_REPOSITORY")
    default = inputs.required("DEFAULT_BRANCH")
    slug = inputs.required("APP_SLUG", "the create-github-app-token app-slug output")
    files = check(candidates)
    proposal.propose(
        repo,
        default,
        slug,
        proposal.Proposal(
            BRANCH,
            TITLE,
            body(lock_idempotent.summary(candidates)),
            {path: (candidates / path).read_bytes() for path in files},
        ),
    )
    return 0


MODES = {
    "staged": (staged_mode, "say whether there is a lock to propose"),
    "check": (check_mode, "refuse any entry that is no mise.lock"),
    "propose": (propose_mode, "check, then commit and open the PR"),
}


def main(argv: list[str]) -> int:
    """Run one mode of the proposal.

    An input the mode takes and the step did not set is the reader's
    refusal, before any other act of the mode.

    Returns:
        The mode's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt propose-mise-lock",
        description="Propose the lock the lock audit wrote as a PR",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, (_, words) in MODES.items():
        modes.add_parser(name, help=words)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    mode, _ = MODES[args.mode]
    return mode()
