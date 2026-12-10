"""Turn an artifact a scheduled job handed over into a reviewed PR.

The one proposer (#2728), called by belt/release/propose_fuzz_corpus.py
(#1897) and belt/release/propose_mise_lock.py. Each runs in a job that
runs no repository code and is the only job of its workflow to mint a
token; the artifact was written by a job that ran the repository's
code, so its paths are input, not instructions.

`holds_a_file` says whether the artifact holds a file, and
`write_staged` hands the answer to the steps it gates. `check` holds every
entry of the artifact to a path rule the caller gives: the whole
artifact is refused, red and naming each path, unless every entry is a
regular file at a path the rule accepts. `segment_refusal` is the part
of every such rule the callers share: every segment
`[A-Za-z0-9._-]+`, none `.` or `..`.

`propose` adds every file in ONE signed commit (belt/release/forge.py's
`signed_commit`) on the caller's branch: on its head when it exists, so
an unmerged proposal is built on, never reset, else created from the
default branch's head. Then it opens the branch's pull request, or
updates the open one, with the caller's title and body. Nothing merges
it.

Inputs, checked by each caller: GITHUB_OUTPUT for `write_staged`;
GH_TOKEN (the release App's token), APP_SLUG,
GITHUB_REPOSITORY and DEFAULT_BRANCH for `propose`.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings
from belt.release import forge
from belt.release.release_pr import run

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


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


def check(candidates: Path, refusal: Callable[[str], str]) -> list[str]:
    """Hold every entry of the artifact to the caller's path rule.

    Returns:
        The artifact's files, as repository paths, in path order.

    Raises:
        findings.RefusedError: the directory is not one, does not list,
            holds no file, or holds an entry that is not a regular file
            at a path `refusal` accepts, every such entry named.

    """
    if not candidates.is_dir() or candidates.is_symlink():
        msg = f"{candidates} is not the downloaded artifact directory"
        raise findings.RefusedError(msg)
    try:
        listed = entries(candidates)
    except OSError:
        msg = f"could not list {candidates}"
        raise findings.RefusedError(msg) from None
    files: list[str] = []
    refusals: list[str] = []
    for entry in listed:
        if entry.is_dir() and not entry.is_symlink():
            continue
        path = entry.relative_to(candidates).as_posix()
        why = entry_refusal(entry, path, refusal)
        if why:
            refusals.append(f"refused {path}: {why}")
        else:
            files.append(path)
    if refusals:
        msg = "the artifact is refused whole; nothing is committed"
        raise findings.RefusedError(msg, refusals)
    if not files:
        msg = "the artifact holds no file; nothing to propose"
        raise findings.RefusedError(msg)
    return files


def holds_a_file(candidates: Path) -> bool:
    """Say whether the downloaded artifact holds a file.

    False also when `candidates` is absent: a download whose pattern
    matched nothing makes no directory.

    Returns:
        Whether `candidates` holds a regular file, links never counted.

    """
    return candidates.is_dir() and any(
        not p.is_symlink() and p.is_file() for p in entries(candidates)
    )


def write_staged(*, staged: bool) -> None:
    """Write the step output `staged`, which gates the check, mint and PR.

    A step output, never a job one.
    """
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"staged={str(staged).lower()}\n")


def branch_head(repo: str, branch: str) -> str:
    """Find the head to commit on, creating the branch where it is absent.

    On the branch's head when it exists: an unmerged proposal is built
    on, never reset (#1897).

    Returns:
        The head the commit must land on.

    """
    if forge.quietly(f"repos/{repo}/git/ref/heads/{branch}"):
        head = forge.api(
            f"read the head of {branch}",
            f"repos/{repo}/git/ref/heads/{branch}",
            "--jq",
            ".object.sha",
        )
        print(f"{branch} exists at {head}; adding to it")
        return head
    default = os.environ["DEFAULT_BRANCH"]
    base = forge.api(
        f"read the head of {default}",
        f"repos/{repo}/git/ref/heads/{default}",
        "--jq",
        ".object.sha",
    )
    forge.api(
        f"create {branch} at {base}",
        f"repos/{repo}/git/refs",
        "--method",
        "POST",
        "-f",
        f"ref=refs/heads/{branch}",
        "-f",
        f"sha={base}",
    )
    print(f"created {branch} at {base}")
    return base


def propose(branch: str, title: str, body: str, files: Mapping[str, bytes]) -> None:
    """Commit every file to `branch`, then open or update its PR.

    The commit's headline is the PR's title; both are named in what the
    run says by the branch's words (`fuzz-corpus`: the fuzz corpus
    commit, the fuzz corpus PR). A refused forge call is
    forge.RefusedError, carrying its words.

    Raises:
        findings.RefusedError: a pull-request call failed; gh said why.

    """
    named = branch.replace("-", " ")
    repo = forge.repository()
    head = branch_head(repo, branch)
    # Signed off as the App's bot user, as the release commit is
    # (belt/release/release_pr.py says why the users endpoint, not `user`).
    slug = os.environ["APP_SLUG"]
    login = f"{slug}[bot]"
    bot_id = forge.api(
        f"read the bot user of {slug}", f"users/{slug}%5Bbot%5D", "--jq", ".id"
    )
    additions: list[object] = [
        {"path": path, "contents": base64.b64encode(text).decode()}
        for path, text in files.items()
    ]
    oid = forge.signed_commit(
        forge.Commit(
            noun=f"{named} commit",
            branch=branch,
            head=head,
            headline=title,
            body=f"Signed-off-by: {login} <{bot_id}+{login}@users.noreply.github.com>",
            changes={"additions": additions, "deletions": []},
        )
    )
    print(f"committed {oid} to {branch}, signature verified")
    # No checkout here, so no git remote for gh to read the repository
    # from: every pull-request call names it.
    existing = run(
        "pr",
        "list",
        "--repo",
        repo,
        "--head",
        branch,
        "--state",
        "open",
        "--json",
        "number",
        "--jq",
        ".[0].number // empty",
    )
    if existing:
        call: tuple[str, ...] = ("edit", existing, "--repo", repo)
        done = f"updated PR #{existing}"
    else:
        default = os.environ["DEFAULT_BRANCH"]
        call = ("create", "--repo", repo, "--head", branch, "--base", default)
        done = f"opened the {named} PR"
    status = forge.gh(
        "pr",
        *call,
        "--title",
        title,
        "--body",
        body,
        capture=False,  # pragma: no mutate -- None leaves gh's output uncaptured as False does
    ).returncode
    if status:
        msg = f"gh pr {call[0]} exited {status}"
        raise findings.RefusedError(msg)
    print(done)
