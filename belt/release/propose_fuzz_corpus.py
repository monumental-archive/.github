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

`propose` hands every file to belt/release/proposal.py's one proposer
(#2728): ONE signed commit on the branch `fuzz-corpus`, on its head
when it exists, so a night's finds accumulate until reviewed, else
created from the default branch's head. Then it opens the branch's
pull request, or updates the open one, with every file of SUMMARIES,
the merged summaries tree, in name order as its body.

Inputs: CANDIDATES; for `staged` also GITHUB_OUTPUT; for `handover`
also SUMMARY and GITHUB_STEP_SUMMARY; for `propose` also GH_TOKEN (the
release App's token), APP_SLUG, GITHUB_REPOSITORY, DEFAULT_BRANCH and
SUMMARIES.
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from belt import decoded, fuzz_search
from belt.release import proposal
from belt.release.release_pr import unset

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


def corpus_path_refusal(path: str) -> str:
    """Say why a path is no corpus path.

    Returns:
        The reason, or the empty string for a corpus path.

    """
    why = proposal.segment_refusal(path)
    if why:
        return why
    if any(shape.fullmatch(path) for shape in _SHAPES):
        return ""
    return _OUTSIDE


def staged() -> bool:
    """Write the step output `staged=true` when CANDIDATES holds a file.

    Else `staged=false`, also when CANDIDATES is absent.

    Returns:
        Whether CANDIDATES holds a file.

    """
    anything = proposal.holds_a_file(Path(os.environ["CANDIDATES"]))
    proposal.write_staged(staged=anything)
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
        with page.open("a") as out:
            out.write(decoded.load_text(summary.read_bytes()))
    if staged():
        print("the search staged inputs; the propose job opens them as a pull request")
    else:
        print("the search staged nothing; nothing to propose")


def body(summaries: Path) -> str:
    """Write the pull request's body: every runner's summary, in name order.

    One file per target that staged something.

    Returns:
        The body.

    """
    said = ""
    if summaries.is_dir():
        files = [
            p for p in proposal.entries(summaries) if not p.is_symlink() and p.is_file()
        ]
        said = "".join(decoded.load_text(p.read_bytes()) for p in files).rstrip("\n")
    return (
        "The scheduled fuzz search kept these inputs (#1897):\n\n"
        "each raised its target's corpus coverage, or crashed it.\n\n"
        f"{said}\n\n"
        "A crash- file keeps the gate red until its fix is pushed here."
    )


def propose(candidates: Path, files: list[str]) -> None:
    """Commit every file to fuzz-corpus, then open or update its PR.

    The one proposer (belt/release/proposal.py) commits the checked
    files, with every runner's summary as the PR's body.

    """
    proposal.propose(
        BRANCH,
        TITLE,
        body(Path(os.environ["SUMMARIES"])),
        {path: (candidates / path).read_bytes() for path in files},
    )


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
    """Run `check`; a refused artifact ends the command at the launcher.

    Returns:
        0.

    """
    files = proposal.check(Path(os.environ["CANDIDATES"]), corpus_path_refusal)
    print(f"the artifact holds {len(files)} corpus file(s), every one at a corpus path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then commit and open the PR.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0.

    """
    candidates = Path(os.environ["CANDIDATES"])
    propose(candidates, proposal.check(candidates, corpus_path_refusal))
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
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    mode, inputs, _ = MODES[args.mode]
    if unset(inputs):
        return 1
    return mode()
