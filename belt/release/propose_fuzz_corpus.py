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
import re
from pathlib import Path

from belt import decoded, fuzz_search, inputs
from belt.release import proposal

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


def artifact() -> Path:
    """Read CANDIDATES, the input every mode takes.

    Returns:
        The merged candidates tree.

    """
    return Path(
        inputs.required("CANDIDATES", "the downloaded fuzz-corpus-candidates artifact")
    )


def staged(candidates: Path, outputs: Path) -> bool:
    """Write the step output `staged=true` when `candidates` holds a file.

    Else `staged=false`, also when `candidates` is absent.

    Returns:
        Whether `candidates` holds a file.

    """
    anything = proposal.holds_a_file(candidates)
    proposal.write_staged(outputs, staged=anything)
    return anything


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


def handover_mode() -> int:
    """Run `handover`: a fuzz runner's last word, search passed or failed.

    SUMMARY (this runner's file) goes to the job's own page, and
    `staged` tells the two upload steps whether there is anything to
    hand the propose job.

    Returns:
        0: the runner's last word is said whatever it staged.

    """
    summary = Path(inputs.required("SUMMARY"))
    page = Path(inputs.required("GITHUB_STEP_SUMMARY"))
    candidates = artifact()
    outputs = Path(inputs.required("GITHUB_OUTPUT"))
    if summary.is_file():
        with page.open("a") as out:
            out.write(decoded.load_text(summary.read_bytes()))
    if staged(candidates, outputs):
        print("the search staged inputs; the propose job opens them as a pull request")
    else:
        print("the search staged nothing; nothing to propose")
    return 0


def staged_mode() -> int:
    """Run `staged`.

    Returns:
        0: nothing staged ends the job green.

    """
    if not staged(artifact(), Path(inputs.required("GITHUB_OUTPUT"))):
        print(
            "nothing staged: no runner kept an input or a crash, so nothing is proposed"
        )
    return 0


def check_mode() -> int:
    """Run `check`; a refused artifact ends the command at the launcher.

    Returns:
        0.

    """
    files = proposal.check(artifact(), corpus_path_refusal)
    print(f"the artifact holds {len(files)} corpus file(s), every one at a corpus path")
    return 0


def propose_mode() -> int:
    """Run `propose`: check, then commit and open the PR.

    The one proposer (belt/release/proposal.py) commits the checked
    files, with every runner's summary as the PR's body. A refused
    artifact or forge call ends the command at the launcher.

    Returns:
        0.

    """
    candidates = artifact()
    inputs.required("GH_TOKEN", "the release App token")
    repo = inputs.required("GITHUB_REPOSITORY")
    default = inputs.required("DEFAULT_BRANCH")
    slug = inputs.required("APP_SLUG", "the create-github-app-token app-slug output")
    summaries = Path(
        inputs.required("SUMMARIES", "the downloaded fuzz-corpus-summary-* tree")
    )
    files = proposal.check(candidates, corpus_path_refusal)
    proposal.propose(
        repo,
        default,
        slug,
        proposal.Proposal(
            BRANCH,
            TITLE,
            body(summaries),
            {path: (candidates / path).read_bytes() for path in files},
        ),
    )
    return 0


MODES = {
    "handover": (handover_mode, "(a fuzz runner) say whether it staged"),
    "staged": (staged_mode, "(propose) say whether any runner did"),
    "check": (check_mode, "refuse any entry outside the corpus shapes"),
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
        prog="belt propose-fuzz-corpus",
        description="Propose what the scheduled fuzz search kept as a PR",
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
