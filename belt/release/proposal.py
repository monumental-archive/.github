"""Turn an artifact a scheduled job handed over into a reviewed PR.

The one proposer (#2728), called by belt/release/propose_fuzz_corpus.py
(#1897) and belt/release/propose_mise_lock.py (#3461 too). Each runs in a job that
runs no repository code and is the only job of its workflow to mint a
token; the artifact was written by a job that ran the repository's
code, so its paths are input, not instructions.

`check` holds every entry of the artifact to a path rule the caller
gives: the whole artifact is refused, red and naming each path, unless
every entry is a regular file at a path the rule accepts.
`segment_refusal` is the part of every such rule the callers share:
every segment `[A-Za-z0-9._-]+`, none `.` or `..`.

A PROPOSAL IS THE DEFAULT BRANCH'S HEAD PLUS ONE COMMIT, made again on
every run (#3257). It has no history of its own: what it holds is a
function of the default branch as it is today and of what is worth
adding to it today, and a branch that accumulated could hold neither.
So `propose` leaves out every file the default branch already holds
byte for byte, and with files left:

- places `<branch>-next` at the default branch's head, moving by force
  one that a run that died left (belt/release/forge.py's
  `place_branch`), and writes the one signed commit there (its
  `signed_commit`);
- places the proposal's branch at that commit, and deletes
  `<branch>-next`. The branch is never set to the default branch's head
  on the way: GitHub closes a pull request whose branch holds nothing
  its base does not;
- opens the branch's pull request, or updates the open one, with the
  caller's title and body.

With no file left and the branch there, the proposal ends: the pull
request open from it, if any, is closed with one comment naming the run,
and the branch is deleted, so a branch never outlasts its proposal. With
no branch, nothing is written. Nothing merges a proposal.

`add` is the other proposal (#3461): a commit on the branch of a pull
request someone else opened, which this never moves, resets or deletes.
The commit is made only on the head the caller's files were written
for. GitHub holds that itself, in the call that writes the commit, so
no push can land in between: where the branch is at any other commit,
nothing is written, and that is said. The run of the newer head writes
its own.

`writes` answers beforehand, with a token that only reads, whether
`propose` would write anything, so a job mints the propose App's token
only then.

Each caller reads its step's inputs and hands the values in; every
forge call also needs GH_TOKEN, which `gh` reads.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote

from belt import decoded, findings, inputs
from belt.release import forge
from belt.release.release_pr import run

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

SEGMENT = re.compile(r"[A-Za-z0-9._-]+")

# A git tree's modes for a regular file, executable or not: every other
# entry is a directory, a link or a submodule.
REGULAR = ("100644", "100755")

# GitHub's answer to a commit whose branch is not at its expectedHeadOid.
STALE = r'"type": ?"STALE_DATA"'


def _raised(error: OSError) -> None:
    """End a walk at the first directory it cannot read, raising its error."""
    raise error


def entries(root: Path) -> list[Path]:
    """List everything under a directory, links never followed.

    A directory that cannot be read is the walk's OSError.

    Returns:
        Every entry below `root`, in byte order of its path, so a
        proposal's commit lists its files the same way every time.

    """
    found = [
        top / name
        for top, dirs, files in root.walk(on_error=_raised)
        for name in (*dirs, *files)
    ]
    return sorted(found, key=os.fsencode)


def segment_refusal(path: str) -> str:
    """Say why a path has a segment no proposal may write.

    Returns:
        The reason, or the empty string when every segment is in
        SEGMENT and none is `.` or `..`.

    """
    for part in path.split("/"):
        if part in {".", ".."}:
            return f"a '{part}' segment"
        if not SEGMENT.fullmatch(part):
            return "a segment outside [A-Za-z0-9._-]"
    return ""


def entry_refusal(entry: Path, path: str, refusal: Callable[[str], str]) -> str:
    """Say why an entry of the artifact, at `path`, is no file to propose.

    Returns:
        The reason, or the empty string for a regular file at a path
        `refusal` accepts.

    """
    if entry.is_symlink():
        return "a symbolic link"
    if not entry.is_file():
        return "not a regular file"
    return refusal(path)


def make_absent(candidates: Path) -> None:
    """Make the artifact's directory where the download made none.

    A download whose pattern matched nothing makes no directory. Whatever
    else is at the path, a file or a link, is `check`'s to refuse.
    """
    if not os.path.lexists(candidates):
        candidates.mkdir(parents=True)


def check(candidates: Path, refusal: Callable[[str], str]) -> dict[str, bytes]:
    """Hold every entry of the artifact to the caller's path rule.

    Returns:
        The artifact's files, their bytes by repository path, in path
        order; none when it holds no file.

    Raises:
        findings.RefusedError: the directory is not one, does not list,
            or holds an entry that is not a regular file at a path
            `refusal` accepts, or that cannot be read, every such entry
            named.

    """
    if not candidates.is_dir() or candidates.is_symlink():
        msg = f"{candidates} is not the downloaded artifact directory"
        raise findings.RefusedError(msg)
    try:
        listed = entries(candidates)
    except OSError:
        msg = f"could not list {candidates}"
        raise findings.RefusedError(msg) from None
    files: dict[str, bytes] = {}
    refusals: list[str] = []
    for entry in listed:
        if entry.is_dir() and not entry.is_symlink():
            continue
        path = entry.relative_to(candidates).as_posix()
        why = entry_refusal(entry, path, refusal)
        if why:
            refusals.append(f"refused {path}: {why}")
            continue
        try:
            files[path] = entry.read_bytes()
        except OSError:
            refusals.append(f"refused {path}: a file that cannot be read")
    if refusals:
        msg = "the artifact is refused whole; nothing is committed"
        raise findings.RefusedError(msg, refusals)
    return files


def handed_text(file: Path, what: str) -> str:
    """Read a text file handed over with an artifact, never through a link.

    `what` is what the file is, as a refusal names it.

    Returns:
        Its text.

    Raises:
        findings.RefusedError: it is no regular file, or cannot be read.

    """
    if file.is_symlink() or not file.is_file():
        msg = f"{file} is not {what}; nothing is committed"
        raise findings.RefusedError(msg)
    try:
        return decoded.text_file(file)
    except decoded.UnreadableError:
        msg = f"{file} cannot be read; nothing is committed"
        raise findings.RefusedError(msg) from None


def write_outputs(outputs: Path, **said: bool) -> None:
    """Append step outputs, each `<name>=true|false`.

    Step outputs, never job ones: a matrix job's are last-writer-wins.
    """
    with outputs.open("a") as output:
        output.writelines(f"{name}={str(yes).lower()}\n" for name, yes in said.items())


def blobs(repo: str, commit: str) -> dict[str, str]:
    """List the regular files a commit's tree holds, read from the forge.

    Returns:
        Each file's git blob id by its path.

    Raises:
        findings.RefusedError: the forge returned the tree truncated, so
            a file it holds could read as absent.

    """
    where = f"the tree of {commit}"
    said = forge.api(f"read {where}", f"repos/{repo}/git/trees/{commit}?recursive=1")
    tree = decoded.as_object(decoded.load_json(said.encode()), where)
    if decoded.as_bool(tree.get("truncated"), f"{where}'s truncated"):
        msg = f"the forge returned {where} truncated; nothing is written"
        raise findings.RefusedError(msg)
    held: dict[str, str] = {}
    for listed in decoded.as_array(tree.get("tree"), where):
        entry = decoded.as_object(listed, f"an entry of {where}")
        path = decoded.as_str(entry.get("path"), f"a path of {where}")
        if entry.get("mode") in REGULAR:
            held[path] = decoded.as_str(entry.get("sha"), f"the blob id of {path}")
    return held


def blob(repo: str, path: str, oid: str) -> bytes:
    """Read one file's bytes from the forge.

    Returns:
        The blob `oid`, which `path` names in what a refusal says.

    Raises:
        findings.RefusedError: the forge's answer is not base64.

    """
    said = forge.api(
        f"read {path}, blob {oid}", f"repos/{repo}/git/blobs/{oid}", "--jq", ".content"
    )
    try:
        return base64.b64decode("".join(said.split()), validate=True)
    except ValueError:
        msg = f"the forge's answer for {path}, blob {oid}, is not base64"
        raise findings.RefusedError(msg) from None


def blob_id(text: bytes) -> str:
    """Compute the id git gives a file's bytes.

    Returns:
        The blob id, as a tree the forge lists names it.

    """
    return hashlib.sha1(
        b"blob %d\0" % len(text) + text,
        usedforsecurity=False,  # pragma: no mutate -- the flag only lets a build that restricts SHA-1 run it: the digest is the same
    ).hexdigest()


def unheld(files: Mapping[str, bytes], held: Mapping[str, str]) -> dict[str, bytes]:
    """Leave out every file a tree already holds at its path, byte for byte.

    Returns:
        The files left, in the order given.

    """
    return {
        path: text for path, text in files.items() if held.get(path) != blob_id(text)
    }


@dataclass(frozen=True)
class Proposal:
    """One pull request to propose: its branch, its words, its files."""

    branch: str
    title: str
    body: str
    files: Mapping[str, bytes]


@dataclass(frozen=True)
class Job:
    """The job that proposes: its repository, the App it writes as, its run."""

    repo: str
    default: str
    slug: str
    run_url: str


def job() -> Job:
    """Read the inputs every caller's `propose` step states.

    Returns:
        The job.

    """
    inputs.required("GH_TOKEN", "the propose App token")
    repo = inputs.required("GITHUB_REPOSITORY")
    default = inputs.required("DEFAULT_BRANCH")
    slug = inputs.required("APP_SLUG", "the create-github-app-token app-slug output")
    server = inputs.required("GITHUB_SERVER_URL")
    run_id = inputs.required("GITHUB_RUN_ID")
    return Job(repo, default, slug, f"{server}/{repo}/actions/runs/{run_id}")


def writes(repo: str, branch: str, files: Mapping[str, bytes]) -> bool:
    """Say whether `propose` has anything to write, reading only the branch.

    `files` is what the default branch does not hold. With none, a branch
    still there is a proposal to end. Whether its pull request is open is
    left to `propose`: reading that takes a grant every caller of the
    workflow would have to make (docs/release.md).

    Returns:
        Whether there is a file left, or the proposal's branch stands.

    """
    return bool(files) or bool(forge.head(repo, branch))


def open_pull(repo: str, default: str, branch: str) -> str:
    """Find the pull request open from the repository's own branch to `default`.

    Asked by `<owner>:<branch>`: a fork's branch of the same name is
    another's pull request, never this proposal's.

    Returns:
        Its number, or the empty string when none is open.

    """
    owner, _, _ = repo.partition("/")
    return forge.api(
        f"list the pull requests open from {branch}",
        f"repos/{repo}/pulls?state=open&base={quote(default)}"
        f"&head={owner}:{quote(branch)}",
        "--jq",
        ".[].number",
    )


def changes(files: Mapping[str, bytes], gone: Iterable[str] = ()) -> dict[str, object]:
    """Word a commit's files as createCommitOnBranch's `fileChanges`.

    Returns:
        The files as additions, `gone` as deletions, in the order given.

    """
    return {
        "additions": [
            {"path": path, "contents": base64.b64encode(text).decode()}
            for path, text in files.items()
        ],
        "deletions": [{"path": path} for path in gone],
    }


@dataclass(frozen=True)
class Addition:
    """One commit to add to a branch another opened: where, on what, what."""

    branch: str
    head: str
    title: str
    files: Mapping[str, bytes]
    gone: Sequence[str]


def add(repo: str, slug: str, addition: Addition) -> None:
    """Add one signed, signed-off commit to a branch still at its head.

    Raises:
        forge.RefusedError: the forge refused a call for any other
            reason, carrying its words.

    """
    try:
        oid = forge.signed_commit(
            repo,
            forge.Commit(
                noun=f"{addition.branch} commit",
                branch=addition.branch,
                head=addition.head,
                headline=addition.title,
                body=forge.sign_off(slug),
                changes=changes(addition.files, addition.gone),
            ),
        )
    except forge.RefusedError as refused:
        if not refused.says(STALE):
            raise
        print(
            f"{addition.branch} has moved from {addition.head}: nothing is"
            " written; the run of its new head writes what that needs"
        )
        return
    print(f"{addition.branch} is {addition.head} plus {oid}, signature verified")


def rebuild(at: Job, base: str, proposal: Proposal, files: Mapping[str, bytes]) -> None:
    """Make the proposal's branch `base` plus one signed commit of `files`.

    The commit's headline is the pull request's title, and it is signed
    off as the App's bot user.
    """
    branch = proposal.branch
    following = f"{branch}-next"
    forge.place_branch(at.repo, following, base)
    oid = forge.signed_commit(
        at.repo,
        forge.Commit(
            noun=f"{branch.replace('-', ' ')} commit",
            branch=following,
            head=base,
            headline=proposal.title,
            body=forge.sign_off(at.slug),
            changes=changes(files),
        ),
    )
    forge.place_branch(at.repo, branch, oid)
    forge.delete_branch(at.repo, following)
    print(f"{branch} is {base} plus {oid}, signature verified")


def withdraw(at: Job, branch: str) -> None:
    """End a proposal with nothing left to add: close its PR, delete its branch."""
    if not forge.head(at.repo, branch):
        print(f"nothing to propose, and there is no branch {branch}")
        return
    existing = open_pull(at.repo, at.default, branch)
    if existing:
        why = f"{at.default} needs nothing this proposed any more"
        words = ("--comment", f"{why}; closed by {at.run_url}")
        run("pr", "close", existing, "--repo", at.repo, *words)
        print(f"closed PR #{existing}")
    forge.delete_branch(at.repo, branch)
    print(f"deleted {branch}: nothing is left to propose")


def propose(at: Job, proposal: Proposal) -> None:
    """Rebuild the proposal on the default branch as it is now, or end it.

    A refused forge call is forge.RefusedError, carrying its words; a
    failed pull-request call is findings.RefusedError, gh having said
    why.
    """
    base = forge.head(at.repo, at.default)
    files = unheld(proposal.files, blobs(at.repo, base))
    if not files:
        withdraw(at, proposal.branch)
        return
    rebuild(at, base, proposal, files)
    words = ("--title", decoded.markdown_text(proposal.title), "--body-file", "-")
    body = decoded.markdown_text(proposal.body).encode()
    existing = open_pull(at.repo, at.default, proposal.branch)
    # No checkout here, so no git remote for gh to read the repository
    # from: every pull-request call names it.
    if existing:
        run("pr", "edit", existing, "--repo", at.repo, *words, stdin=body)
        print(f"updated PR #{existing}")
    else:
        where = ("--head", proposal.branch, "--base", at.default)
        opened = run("pr", "create", "--repo", at.repo, *where, *words, stdin=body)
        print(f"opened {opened}")
