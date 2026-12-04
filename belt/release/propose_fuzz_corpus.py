"""Propose what the scheduled fuzz search kept as a reviewed PR (#1897).

Org canon, run by repo-deep-tests.yml: `handover` by each fuzz runner,
the rest by the `propose` job, which runs no repository code and is the
only job of that workflow to mint a token.

    belt propose-fuzz-corpus handover  (a fuzz runner) say whether it staged
    belt propose-fuzz-corpus staged    (propose) say whether any runner did
    belt propose-fuzz-corpus check     refuse any entry outside the shapes
    belt propose-fuzz-corpus propose   check, then commit and open the PR

The fuzz job is one runner per target (#1899), and a matrix job's
outputs are last-writer-wins, so nothing reaches `propose` through
them. Each runner that staged something uploads two artifacts of its
own, `fuzz-corpus-candidates-<leg>` and `fuzz-corpus-summary-<leg>`
(the target's floor leg, unique per target), and `propose` downloads
every one of each into two trees. CANDIDATES is the merged candidates
tree: each file at its repository path. That artifact was written by
the job that ran the repository's code, so its paths are input, not
instructions. The whole artifact is refused, red and naming each path,
unless every entry is a regular file at

    fuzz/corpus/<target>/<file>
    <dirs>/testdata/fuzz/Fuzz<Name>/<file>

with every segment `[A-Za-z0-9._-]+` and none `.` or `..`. A refused
artifact commits nothing.

`propose` adds every file in ONE signed commit (belt/release/forge.py's
`signed_commit`) on the branch `fuzz-corpus`: on its head when it
exists, so a night's finds accumulate until reviewed, else created from
the default branch's head. Then it opens the branch's pull request, or
updates the open one, with every file of SUMMARIES, the merged
summaries tree, in name order as its body.

Inputs: CANDIDATES; for `staged` also GITHUB_OUTPUT; for `handover`
also SUMMARY and GITHUB_STEP_SUMMARY; for `propose` also GH_TOKEN (the
release App's token), APP_SLUG, GITHUB_REPOSITORY, DEFAULT_BRANCH and
SUMMARIES.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
from pathlib import Path

from belt import findings, fuzz_search
from belt.release import forge
from belt.release.release_pr import FailedError, run, unset

BRANCH = "fuzz-corpus"
TITLE = "test(fuzz): add inputs that reach new code"
# The search's own grammar for a staged name (belt/fuzz_search.py).
_SEGMENT = fuzz_search.SEGMENT.pattern
_SHAPES = (
    re.compile(f"fuzz/corpus/{_SEGMENT}/{_SEGMENT}"),
    re.compile(f"(?:{_SEGMENT}/)*testdata/fuzz/Fuzz[A-Za-z0-9_]*/{_SEGMENT}"),
)
_OUTSIDE = (
    "outside fuzz/corpus/<target>/<file> and <dirs>/testdata/fuzz/Fuzz<Name>/<file>"
)

CANDIDATES = (("CANDIDATES", "the downloaded fuzz-corpus-candidates artifact"),)
STAGED_INPUTS = (*CANDIDATES, ("GITHUB_OUTPUT", ""))
HANDOVER_INPUTS = (("SUMMARY", ""), ("GITHUB_STEP_SUMMARY", ""), *STAGED_INPUTS)
PROPOSE_INPUTS = (
    ("GH_TOKEN", "the release App token"),
    ("GITHUB_REPOSITORY", ""),
    ("DEFAULT_BRANCH", ""),
    ("APP_SLUG", "the create-github-app-token app-slug output"),
    ("SUMMARIES", "the downloaded fuzz-corpus-summary-* tree"),
)


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


class RefusedError(RuntimeError):
    """The artifact is refused; every reason has been said."""


def corpus_path_refusal(path: str) -> str:
    """Say why a path is no corpus path.

    Returns:
        The reason, or the empty string for a corpus path.

    """
    for part in path.split("/"):
        if part in {".", ".."}:
            return f"a '{part}' segment"
        if not fuzz_search.SEGMENT.fullmatch(part):
            return "a segment outside [A-Za-z0-9._-]"
    if any(shape.fullmatch(path) for shape in _SHAPES):
        return ""
    return _OUTSIDE


def entries(root: Path) -> list[Path]:
    """List everything under a directory, links never followed.

    A directory that cannot be read is os.scandir's OSError.

    Returns:
        Every entry below `root`, in byte order of its path, so a
        proposal's commit lists its files the same way every time.

    """
    found: list[Path] = []
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as listing:
            for entry in listing:
                found.append(Path(entry.path))
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
    return sorted(found, key=os.fsencode)


def check(candidates: Path) -> list[str]:
    """Hold every entry of the artifact to the corpus shapes.

    Returns:
        The artifact's files, as repository paths, in path order.

    Raises:
        RefusedError: an entry is not a regular file at a corpus path,
            or there is no file; each reason has been said.

    """
    if not candidates.is_dir() or candidates.is_symlink():
        findings.finding("", f"{candidates} is not the downloaded artifact directory")
        raise RefusedError
    try:
        listed = entries(candidates)
    except OSError:
        findings.finding("", f"could not list {candidates}")
        raise RefusedError from None
    files: list[str] = []
    refused = False
    for entry in listed:
        path = entry.relative_to(candidates).as_posix()
        if entry.is_symlink():
            why = "a symbolic link"
        elif entry.is_dir():
            continue
        elif not entry.is_file():
            why = "not a regular file"
        else:
            why = corpus_path_refusal(path)
        if why:
            findings.finding("", f"refused {path}: {why}")
            refused = True
            continue
        files.append(path)
    if refused:
        findings.finding("", "the artifact is refused whole; nothing is committed")
        raise RefusedError
    if not files:
        findings.finding("", "the artifact holds no file; nothing to propose")
        raise RefusedError
    return files


def staged() -> bool:
    """Write the step output `staged=true` when CANDIDATES holds a file.

    Else `staged=false`, also when CANDIDATES is absent: a download
    whose pattern matched nothing makes no directory. A step output,
    never a job one.

    Returns:
        Whether CANDIDATES holds a file.

    """
    candidates = Path(os.environ["CANDIDATES"])
    anything = candidates.is_dir() and any(
        not p.is_symlink() and p.is_file() for p in entries(candidates)
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"staged={str(anything).lower()}\n")
    return anything


def handover() -> None:
    """Say a fuzz runner's last word, whether the search passed or failed.

    SUMMARY (this runner's file) goes to the job's own page, and
    `staged` tells the two upload steps whether there is anything to
    hand the propose job.
    """
    summary = Path(os.environ["SUMMARY"])
    if summary.is_file():
        page = Path(os.environ["GITHUB_STEP_SUMMARY"])
        with page.open("a", encoding="utf-8") as out:
            out.write(summary.read_text(encoding="utf-8"))
    if staged():
        print("the search staged inputs; the propose job opens them as a pull request")
    else:
        print("the search staged nothing; nothing to propose")


def branch_head(repo: str) -> str:
    """Find the head to commit on, creating the branch where it is absent.

    On the branch's head when it exists: an unmerged proposal is built
    on, never reset (#1897).

    Returns:
        The head the commit must land on.

    """
    if forge.quietly(f"repos/{repo}/git/ref/heads/{BRANCH}"):
        head = forge.api(
            f"read the head of {BRANCH}",
            f"repos/{repo}/git/ref/heads/{BRANCH}",
            "--jq",
            ".object.sha",
        )
        print(f"{BRANCH} exists at {head}; adding to it", flush=True)
        return head
    default = os.environ["DEFAULT_BRANCH"]
    base = forge.api(
        f"read the head of {default}",
        f"repos/{repo}/git/ref/heads/{default}",
        "--jq",
        ".object.sha",
    )
    forge.api(
        f"create {BRANCH} at {base}",
        f"repos/{repo}/git/refs",
        "--method",
        "POST",
        "-f",
        f"ref=refs/heads/{BRANCH}",
        "-f",
        f"sha={base}",
    )
    print(f"created {BRANCH} at {base}", flush=True)
    return base


def body(summaries: Path) -> str:
    """Write the pull request's body: every runner's summary, in name order.

    One file per target that staged something.

    Returns:
        The body.

    """
    said = ""
    if summaries.is_dir():
        files = [p for p in entries(summaries) if not p.is_symlink() and p.is_file()]
        said = "".join(p.read_text(encoding="utf-8") for p in files).rstrip("\n")
    return (
        "The scheduled fuzz search kept these inputs (#1897):\n\n"
        "each raised its target's corpus coverage, or crashed it.\n\n"
        f"{said}\n\n"
        "A crash- file keeps the gate red until its fix is pushed here."
    )


def propose(candidates: Path, files: list[str]) -> None:
    """Commit every file to fuzz-corpus, then open or update its PR.

    A refused forge call is forge.RefusedError, said where it was
    refused.

    Raises:
        FailedError: a pull-request call failed; gh said why.

    """
    repo = forge.repository()
    head = branch_head(repo)
    # Signed off as the App's bot user, as the release commit is
    # (belt/release/release_pr.py says why the users endpoint, not `user`).
    slug = os.environ["APP_SLUG"]
    login = f"{slug}[bot]"
    bot_id = forge.api(
        f"read the bot user of {slug}", f"users/{slug}%5Bbot%5D", "--jq", ".id"
    )
    additions: list[object] = [
        {
            "path": path,
            "contents": base64.b64encode((candidates / path).read_bytes()).decode(),
        }
        for path in files
    ]
    oid = forge.signed_commit(
        forge.Commit(
            noun="fuzz corpus commit",
            branch=BRANCH,
            head=head,
            headline=TITLE,
            body=f"Signed-off-by: {login} <{bot_id}+{login}@users.noreply.github.com>",
            changes={"additions": additions, "deletions": []},
        )
    )
    print(f"committed {oid} to {BRANCH}, signature verified", flush=True)
    words = body(Path(os.environ["SUMMARIES"]))
    # No checkout here, so no git remote for gh to read the repository
    # from: every pull-request call names it.
    existing = run(
        "pr",
        "list",
        "--repo",
        repo,
        "--head",
        BRANCH,
        "--state",
        "open",
        "--json",
        "number",
        "--jq",
        ".[0].number // empty",
    )
    if existing:
        edit = ("pr", "edit", existing, "--repo", repo)
        if forge.gh(*edit, "--title", TITLE, "--body", words, capture=False).returncode:
            raise FailedError
        print(f"updated PR #{existing}", flush=True)
        return
    default = os.environ["DEFAULT_BRANCH"]
    create = ("pr", "create", "--repo", repo, "--head", BRANCH, "--base", default)
    if forge.gh(*create, "--title", TITLE, "--body", words, capture=False).returncode:
        raise FailedError
    print("opened the fuzz corpus PR", flush=True)


def handover_mode() -> int:
    """Run `handover`.

    Returns:
        0: the runner's last word is said whatever it staged.

    """
    handover()
    return 0


def staged_mode() -> int:
    """Run `staged`.

    Returns:
        0: nothing staged ends the job green.

    """
    if not staged():
        print(
            "nothing staged: no runner kept an input or a crash, so nothing is proposed"
        )
    return 0


def check_mode() -> int:
    """Run `check`.

    Returns:
        1 when the artifact is refused, else 0.

    """
    try:
        files = check(Path(os.environ["CANDIDATES"]))
    except RefusedError:
        return 1
    print(f"the artifact holds {len(files)} corpus file(s), every one at a corpus path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then commit and open the PR.

    Returns:
        1 when the artifact is refused or a forge call fails, else 0.

    """
    candidates = Path(os.environ["CANDIDATES"])
    try:
        propose(candidates, check(candidates))
    except RefusedError, forge.RefusedError, FailedError:
        return 1
    return 0


MODES = {
    "handover": (
        handover_mode,
        HANDOVER_INPUTS,
        "(a fuzz runner) say whether it staged",
    ),
    "staged": (staged_mode, STAGED_INPUTS, "(propose) say whether any runner did"),
    "check": (check_mode, CANDIDATES, "refuse any entry outside the corpus shapes"),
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
        prog="belt propose-fuzz-corpus",
        description="Propose what the scheduled fuzz search kept as a PR",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, (_, _, words) in MODES.items():
        modes.add_parser(name, help=words)
    mode, inputs, _ = MODES[parser.parse_args(argv, namespace=Args()).mode]
    if unset(inputs):
        return 1
    return mode()
