"""Propose what the scheduled fuzz search kept as a reviewed PR (#1897).

Org canon, run by repo-deep-tests.yml: `handover` by each fuzz runner,
the rest by the `propose` job, which runs no repository code and is the
only job of that workflow to mint a token.

    belt propose-fuzz-corpus handover  (a fuzz runner) say what it hands on
    belt propose-fuzz-corpus plan      (propose) work out the proposal
    belt propose-fuzz-corpus propose   rebuild the PR, or close it

The fuzz job is one runner per target (#1899) on each Linux platform the
repository names (#3910), and a matrix job's outputs are
last-writer-wins, so nothing reaches `propose` through them. Each runner
uploads up to two artifacts of its own, named for its leg, which no other
runner has: `fuzz-corpus-candidates-<leg>` when it
staged something, and `fuzz-corpus-summary-<leg>` when its search
reached the judging, kept or not. `propose` downloads every one of each
into two trees. CANDIDATES is the merged candidates tree: each file at
its repository path. That artifact was written by the job that ran the
repository's code, so its paths are input, not instructions. The whole
artifact is refused, red and naming each path, unless every entry is a
regular file at

    fuzz/corpus/<target>/<file>
    <dirs>/testdata/fuzz/Fuzz<Name>/<file>

with every segment `[A-Za-z0-9._-]+` and none `.` or `..`. A refused
artifact commits nothing.

`plan` works out what the proposal holds tonight (#3257), and only
reads. The old proposal is what the branch `fuzz-corpus` added, at a
corpus path: what it holds that its merge base with the default branch
does not. A file the default branch has since removed is on the branch
because the branch was cut from an older one, and is not the proposal's.
Each of its directories has one of three ends:

- its target reported tonight (SUMMARIES holds `<leg>.md` for every leg
  of it): each platform's search judged those inputs again, so what the
  runners staged is the directory's whole proposal, beside the old crash
  files, which no search replays;
- its target did not report, one of its legs silent: every old file is
  carried as it is, since an input may reach new code on that platform
  alone (#3910);
- no target of today's tree (FUZZ_TARGETS, the fuzz job's matrix) reads
  it: its files are dropped, each named.

It writes what is carried into CANDIDATES, which then holds the whole
proposal, and the pull request's body to BODY; and it says as the step
output `writes` whether `propose` has a commit to make or a proposal to
end, so the token is minted only then.

`propose` hands every file to belt/release/proposal.py's one proposer
(#2728): the branch `fuzz-corpus` is rebuilt as the default branch's
head plus ONE signed commit, and its pull request opened or updated; or,
with nothing left to propose, closed.

Inputs: CANDIDATES; for `handover` also SUMMARY, GITHUB_STEP_SUMMARY and
GITHUB_OUTPUT; for `plan` also SUMMARIES, FUZZ_TARGETS, BODY, GH_TOKEN
(the job's own), GITHUB_REPOSITORY, DEFAULT_BRANCH and GITHUB_OUTPUT;
for `propose` also BODY and what belt/release/proposal.py's `job` reads.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, fuzz_search, inputs, workflow_command
from belt.release import forge, proposal

if TYPE_CHECKING:
    from collections.abc import Mapping

BRANCH = "fuzz-corpus"
TITLE = "test: add inputs that reach new code"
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


@dataclass(frozen=True)
class Target:
    """One fuzz target of today's tree, as the pull request names it."""

    name: str
    # The legs that search it, one a platform (#3910).
    legs: tuple[str, ...]


def corpora(matrix: str) -> dict[str, Target]:
    """Read the fuzz job's matrix (belt/audit_legs.py's `fuzz_legs`).

    Returns:
        Each target, with every leg the matrix gives it, by the directory
        its corpus is tracked in.

    """
    where = "FUZZ_TARGETS"
    found: dict[str, Target] = {}
    for listed in decoded.as_array(decoded.load_json(matrix.encode()), where):
        entry = decoded.as_object(listed, f"an entry of {where}")
        name = decoded.as_str(entry.get("target"), f"a target of {where}")
        leg = decoded.as_str(entry.get("leg"), f"{name}'s leg")
        if entry.get("kind") == "go":
            package = decoded.as_str(entry.get("package"), f"{name}'s package")
            directory = fuzz_search.go_corpus(package, name)
        else:
            directory = fuzz_search.rust_corpus(name)
        legs = found[directory].legs if directory in found else ()
        found[directory] = Target(name, (*legs, leg))
    return found


@dataclass(frozen=True)
class Ends:
    """What becomes of an old proposal's files tonight (#3257)."""

    # Each file kept as it is, its blob id by its path.
    carried: dict[str, str]
    # The targets that hold files and did not report, each with its silent legs.
    silent: list[Target]
    # Each path no target of today's tree reads.
    dropped: list[str]


def ends(
    old: Mapping[str, str], targets: Mapping[str, Target], reported: set[str]
) -> Ends:
    """Give each file of an old proposal its end, by its directory's target.

    `old` is each file's blob id by its path, and `reported` the legs
    whose search reached the judging.

    Returns:
        The three ends; a file in none is one its target judged again.

    """
    carried: dict[str, str] = {}
    silent: dict[str, Target] = {}
    dropped: list[str] = []
    for path, oid in old.items():
        directory, _, name = path.rpartition("/")
        target = targets.get(directory)
        if target is None:
            dropped.append(path)
        elif missing := tuple(leg for leg in target.legs if leg not in reported):
            silent[directory] = Target(target.name, missing)
            carried[path] = oid
        elif name.startswith(fuzz_search.CRASHES):
            carried[path] = oid
    return Ends(carried, list(silent.values()), dropped)


def old_proposal(repo: str, main: str, held: Mapping[str, str]) -> dict[str, str]:
    """List the files the proposal's branch added to the default branch.

    `main` is the default branch's head and `held` its files. What the
    branch added is what it holds that their merge base does not. A path
    the default branch holds is its own, whatever the branch says of it:
    a proposal only ever adds files.

    Returns:
        Each corpus file's blob id by its path; none with no branch.

    """
    head = forge.head(repo, BRANCH)
    if not head:
        return {}
    before = proposal.blobs(repo, forge.merge_base(repo, main, head))
    return {
        path: oid
        for path, oid in proposal.blobs(repo, head).items()
        if path not in before and path not in held and not corpus_path_refusal(path)
    }


def carry(repo: str, carried: Mapping[str, str], candidates: Path) -> None:
    """Write each carried file into the candidates, its bytes the forge's.

    Raises:
        findings.RefusedError: a file staged tonight stands where a carried
            one's directory goes, or the other way round.

    """
    for path, oid in carried.items():
        text = proposal.blob(repo, path, oid)
        to = candidates / path
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(text)
        except OSError as err:
            msg = f"could not write {path} from the old proposal"
            raise findings.RefusedError(msg) from err


def body(summaries: Mapping[str, str], old: Ends) -> str:
    """Write the pull request's body.

    Every reporting runner's summary under its leg, in name order, since two
    platforms' summaries of one target name it alike (#3910); then each
    target carried because it did not report, and each path dropped.

    Returns:
        The body.

    """
    paragraphs = [
        "The scheduled fuzz search kept these inputs (#1897):",
        "each raised its target's corpus coverage, or crashed it.",
        *(
            f"`{workflow_command.encodable(leg)}`:\n\n{text}".rstrip("\n")
            for leg, text in summaries.items()
        ),
        "\n".join(
            f"- `{target.name}` ({', '.join(target.legs)}): did not report on this run;"
            " what was proposed for it is carried as it was"
            for target in old.silent
        ),
    ]
    if old.dropped:
        paragraphs += [
            "Dropped: no target reads these",
            "\n".join(f"- `{path}`" for path in old.dropped),
        ]
    paragraphs.append(
        "This branch is rebuilt on every run, and a commit pushed to it is lost."
        " A `crash-` file is a failing input: fix it in a pull request of its own"
        " that carries the file."
    )
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph)


def read_summaries(summaries: Path) -> dict[str, str]:
    """Read every reporting runner's summary, `<leg>.md` in SUMMARIES.

    A link is not read. Any other entry by a summary's name that is no
    file, or that cannot be read, is proposal.handed_text's refusal.

    Returns:
        Each one's text by its leg, in name order; none when no runner
        reported and the download made no directory.

    """
    return {
        file.stem: proposal.handed_text(file, "a runner's summary")
        for file in sorted(summaries.glob("*.md"))
        if not file.is_symlink()
    }


def handover_mode() -> int:
    """Run `handover`: a fuzz runner's last word, search passed or failed.

    SUMMARY (this runner's file) goes to the job's own page. `staged` and
    `reported` tell the two upload steps whether there is an input, and a
    summary, to hand the propose job.

    Returns:
        0: the runner's last word is said whatever it staged.

    """
    summary = Path(inputs.required("SUMMARY"))
    page = Path(inputs.required("GITHUB_STEP_SUMMARY"))
    candidates = artifact()
    outputs = Path(inputs.required("GITHUB_OUTPUT"))
    reported = summary.is_file()
    if reported:
        with page.open("a") as out:
            out.write(decoded.text_file(summary))
    staged = any(path.is_file() for path in candidates.rglob("*"))
    workflow_command.assign(
        outputs, {"staged": json.dumps(staged), "reported": json.dumps(reported)}
    )
    workflow_command.say(
        "the search staged inputs; the propose job proposes them"
        if staged
        else "the search staged nothing"
    )
    return 0


def plan_mode() -> int:
    """Run `plan`: work out tonight's proposal, reading and never writing.

    A refused artifact or forge call ends the command at the launcher.

    Returns:
        0: nothing to write ends the job green.

    """
    candidates = artifact()
    summaries = Path(
        inputs.required("SUMMARIES", "the downloaded fuzz-corpus-summary-* tree")
    )
    targets = corpora(inputs.required("FUZZ_TARGETS", "the fuzz job's matrix"))
    words = Path(inputs.required("BODY", "where the pull request's body is written"))
    inputs.required("GH_TOKEN", "the job's own token")
    repo = inputs.required("GITHUB_REPOSITORY")
    default = inputs.required("DEFAULT_BRANCH")
    outputs = Path(inputs.required("GITHUB_OUTPUT"))
    proposal.make_absent(candidates)
    staged = proposal.check(candidates, corpus_path_refusal)
    said = read_summaries(summaries)
    main = forge.head(repo, default)
    held = proposal.blobs(repo, main)
    old = ends(old_proposal(repo, main, held), targets, set(said))
    for path in old.dropped:
        workflow_command.say(f"dropped {path}: no target reads it")
    for target in old.silent:
        workflow_command.say(
            f"{', '.join(target.legs)} did not report: what was proposed for"
            f" {target.name} is carried"
        )
    # What a runner staged tonight stands over an old file of its name.
    unstaged = {path: oid for path, oid in old.carried.items() if path not in staged}
    carry(repo, unstaged, candidates)
    words.write_text(body(said, old))
    files = proposal.unheld(proposal.check(candidates, corpus_path_refusal), held)
    workflow_command.say(
        f"{len(files)} corpus file(s) to propose, every one at a corpus path"
    )
    writes = proposal.writes(repo, BRANCH, files)
    workflow_command.assign(outputs, {"writes": json.dumps(writes)})
    return 0


def propose_mode() -> int:
    """Run `propose`: rebuild the pull request on what `plan` worked out.

    The one proposer (belt/release/proposal.py) commits the files, or
    ends the proposal with none. A refused artifact or forge call ends
    the command at the launcher.

    Returns:
        0.

    """
    candidates = artifact()
    words = Path(inputs.required("BODY", "the body `plan` wrote"))
    at = proposal.job()
    files = proposal.check(candidates, corpus_path_refusal)
    proposal.propose(
        at, proposal.Proposal(BRANCH, TITLE, decoded.text_file(words), files)
    )
    return 0


MODES = {
    "handover": (handover_mode, "(a fuzz runner) say what it hands on"),
    "plan": (plan_mode, "(propose) work out the proposal"),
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
