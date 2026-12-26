"""Propose the lock the lock audit wrote as a reviewed PR (#2728).

Org canon, run by repo-dependencies.yml's `propose-lock` job, which
runs no repository code and is the only job of that workflow to mint a
token.

    belt propose-mise-lock plan      say whether there is anything to write
    belt propose-mise-lock propose   rebuild the PR, or close it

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

`plan` holds the artifact to that shape, and says as the step output
`writes` whether `propose` has a commit to make or a proposal to end. It
only reads, with the job's own token. A run's artifact is the whole
proposal (#3257), so with no lock handed over an old proposal is out of
date, but only where the audit passed (AUDIT, its job's result): one
that could not judge a lock hands nothing over and is no word on drift,
so the proposal is left as it is. `writes` is false too where the caller
did not pass the release App's key (KEY_PASSED). That ends the job green
before the mint, saying the caller's stub passes no `app-private-key`: a
repository that has not added that line yet is not red for it.

`propose` hands every lock to belt/release/proposal.py's one proposer:
the branch `mise-lock` is rebuilt as the default branch's head plus ONE
signed commit, then its pull request opened or updated with the summary
as its body; or, with no lock left to propose, closed. Nothing merges
it.

This command exists because a hosted Renovate runs `mise lock` in safe
mode, which ignores the belt's `locked_verify_provenance`. If a mise or
Renovate release lets that run honour the setting, the job and this
command are deleted and Renovate's lock maintenance does this.

Inputs: CANDIDATES; for `plan` also GITHUB_OUTPUT, KEY_PASSED, AUDIT,
GH_TOKEN (the job's own), GITHUB_REPOSITORY and DEFAULT_BRANCH; for
`propose` also what belt/release/proposal.py's `job` reads.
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
    if Path(path).name == LOCK:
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


def check(candidates: Path) -> dict[str, bytes]:
    """Hold the artifact's locks to their shape and its summary to a file.

    Returns:
        The artifact's locks, their bytes by repository path, in path
        order; none when none was handed over.

    Raises:
        findings.RefusedError: an entry is no lock at a lock's path, or
            locks were handed over and the summary beside them is no
            regular file.

    """
    files = proposal.check(candidates, lock_path_refusal)
    summary = lock_idempotent.summary(candidates)
    if files and (summary.is_symlink() or not summary.is_file()):
        raise findings.RefusedError(
            f"{summary} is not the lock audit's summary; nothing is committed"
        )
    return files


def body(summary: Path) -> str:
    """Write the pull request's body: the audit's finding for each lock.

    Returns:
        The body.

    """
    said = decoded.text_file(summary).rstrip("\n")
    return (
        "`audit:lock-idempotent` regenerated these locks under the belt's\n"
        "settings, and each is not what is committed (#2728):\n\n"
        f"```text\n{said}\n```\n\n"
        "This pull request's own gate installs every tool from the proposed\n"
        "lock under `locked_verify_provenance`, which is the proof that the\n"
        "newly resolved entries install and verify (#904). Nothing merges it\n"
        "automatically."
    )


def plan_mode() -> int:
    """Run `plan`: hold the artifact to its shape, and say what is to write.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0: nothing to write, or no key passed, ends the job green.

    """
    candidates = artifact()
    outputs = Path(inputs.required("GITHUB_OUTPUT"))
    keyed = inputs.required("KEY_PASSED", "whether the caller passed app-private-key")
    audit = inputs.required("AUDIT", "the lock-idempotent job's result")
    inputs.required("GH_TOKEN", "the job's own token")
    repo = inputs.required("GITHUB_REPOSITORY")
    default = inputs.required("DEFAULT_BRANCH")
    # A download whose pattern matched nothing makes no directory.
    candidates.mkdir(parents=True, exist_ok=True)
    locks = check(candidates)
    if not locks and audit != "success":
        print("the audit handed over no lock and did not pass: no proposal is touched")
        proposal.write_outputs(outputs, writes=False)
        return 0
    head = proposal.default_head(repo, default)
    files = proposal.unheld(locks, proposal.blobs(repo, head))
    writes = proposal.writes(repo, BRANCH, files)
    proposal.write_outputs(outputs, writes=writes and keyed == "true")
    if not writes:
        print("nothing to propose: every lock is what `mise lock` writes today")
    elif keyed != "true":
        print(
            "there is a proposal to write, but the caller's stub passes no"
            " app-private-key, so nothing is written: its dependencies job"
            " passes secrets.TAG_MINT_APP_PRIVATE_KEY as app-private-key"
            " (workflow-templates/dependencies.yml)"
        )
    else:
        print(f"{len(files)} lock(s) to propose, every one at a lock's path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then rebuild the PR or close it.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0.

    """
    candidates = artifact()
    at = proposal.job()
    files = check(candidates)
    if files:
        words = body(lock_idempotent.summary(candidates))
        proposal.propose(at, proposal.Proposal(BRANCH, TITLE, words, files))
    else:
        proposal.withdraw(at, BRANCH)
    return 0


MODES = {
    "plan": (plan_mode, "say whether there is anything to write"),
    "propose": (propose_mode, "rebuild the PR, or close it"),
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
