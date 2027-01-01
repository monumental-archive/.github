"""lint:agreement: each author of a change accepted the contributor agreement.

A repository takes contributions on the sign-off alone, which lint:dco
holds, or on the sign-off and an agreement (#3906). `agreement` in its
`.github/canon.toml` names the agreement's tracked file; where neither the
change nor its base has the key, this skips.

THE RECORD is RECORD, a tracked Markdown table: under its heading and its
rule, a row for each acceptance, whose four fields are the person's name,
the email of their commits, the date, and the SHA-256 of the agreement's
file as they accepted it:

    | Ada Lovelace | <ada@example.org> | 2027-01-31 | `<64 hex digits>` |

The first row is the holder's, the one the agreement is made with, and
that name alone ends in ` (holder)`. A row is the whole line, one space
about each field. Every run holds that form, at the change's head
(queue_head.py's `head`).

THE FOOTING IS THE BASE'S on a run that has one, a pull request's or the
merge queue's (queue_head.py's `base`): its key, its agreement's file, its
record, and its holder, whom the record's first row names. What the change
makes of them is read from HEAD, the change landed on that base.

- The key and the agreement's file are the holder's alone. Where a pull
  request unsets the key or points it elsewhere, or changes or removes the
  file, the base's holder is the author of every one of its commits. The
  queue's run cannot ask that, and does not.
- The record only grows: every row of the base's is still there, as it was,
  and its first is still the first. Nobody may do otherwise, so this is
  held on both runs.
- A change that unsets the key may take the record and the file with it,
  and nothing below is asked of it.

ON A PULL REQUEST'S RUN, and nowhere else, the authors are judged. The
commits are dco.py's `ahead`, from that base:

- each author's email is named by a row whose hash is the agreement's file
  as it is at the head, so a changed agreement asks everyone again;
- a commit that adds a row, one none of its parents holds, is authored by
  the email the row names;
- where the base has no footing, a commit of the pull request adds the
  first row, and so the holder's own commit does.

AUTOMATION needs no row: the release App, the propose App and Renovate sign
their commits off and author no work of their own. They add no one's row
either.

Everywhere else the last commit may be GitHub's squash, authored by whoever
opened the pull request under an address GitHub chose, so no history but
the pull request's own says who added a row, and none is asked. A row on
the default branch is trusted because it came by a pull request held here.

Usage:
  belt agreement                      (in the repository, from its root)

Exit 0 with one line, 1 with a finding for each thing that does not hold.
"""

import argparse
import hashlib
import os
import re
from typing import NamedTuple

from belt import canon_files, dco, decoded, findings, queue_head, tracked
from belt.skipped import skipped
from belt.workflow_command import say

NAME = "lint:agreement"
RECORD = "CLA-SIGNERS.md"
# The automation that signs its own commits off, in order: the App that writes
# the release commit; the one that writes proposals, and the locks on Renovate's
# branches (belt/release/proposal.py); and Renovate (default.json).
AUTOMATION = frozenset({
    "374778159+monumental-archive-release[bot]@users.noreply.github.com",
    "374778355+monumental-archive-propose[bot]@users.noreply.github.com",
    "29139614+renovate[bot]@users.noreply.github.com",
})
ROW = re.compile(
    r"\| ([^|\s][^|]*?)( \(holder\))? \| <([^|<>\s]+)>"
    r" \| ([0-9]{4}-[0-9]{2}-[0-9]{2}) \| `([0-9a-f]{64})` \|"
)
# A table's heading and the rule under it.
HEADING = 2
# The runs that have a base to read the footing from.
BASED = frozenset({"pull_request", "merge_group"})


class Row(NamedTuple):
    """One person's acceptance, as the record holds it."""

    name: str
    holder: str | None
    email: str
    date: str
    digest: str


class Footing(NamedTuple):
    """What a commit takes contributions on, where it has an agreement."""

    path: str
    agreement: bytes | None
    signed: list[str]
    holder: str


def held(revision: str, path: str) -> bytes | None:
    """Read a file as a commit holds it.

    Returns:
        Its content; None where the commit has no such file.

    """
    command = ["ls-tree", "-z", revision, "--", path]
    for entry in tracked.split(tracked.answer(f"find {path} at {revision}", command)):
        about, _, name = entry.partition("\t")
        _, kind, blob = about.split()
        if (name, kind) == (path, "blob"):
            return tracked.answer(
                f"read {path} at {revision}", ["cat-file", "blob", blob]
            )
    return None


def entries(record: bytes | None) -> list[tuple[int, str]]:
    """List the lines that are to be rows of a record, where there is one.

    Returns:
        Each line of its table but the heading and the rule, and its number.

    """
    if record is None:
        return []
    numbered = enumerate(decoded.lines(os.fsdecode(record)), 1)
    return [(at, line) for at, line in numbered if line.startswith("|")][HEADING:]


def rows(record: bytes | None) -> list[Row]:
    """Read the rows of a record, where there is one.

    Returns:
        Each, in order; a line that is none is left out.

    """
    found = (ROW.fullmatch(line) for _, line in entries(record))
    return [Row(*row.groups()) for row in found if row is not None]


def named(revision: str) -> str | None:
    """Read which file a commit's agreement is.

    Returns:
        Its path; None where the commit names none.

    """
    document = held(revision, canon_files.VALUES)
    path = None if document is None else canon_files.agreement(document)
    return None if path is None else str(path)


def footing(revision: str) -> Footing | None:
    """Read the footing of a commit.

    Returns:
        It; None where the commit names no agreement, or no holder of one.

    """
    path, record = named(revision), held(revision, RECORD)
    signers = rows(record)
    if path is None or not signers:
        return None
    return Footing(
        path=path,
        agreement=held(revision, path),
        signed=[line for _, line in entries(record)],
        holder=signers[0].email,
    )


def retaken(old: Footing, path: str | None, commits: list[dco.Commit]) -> None:
    """Write a finding for each change to the footing that is not its holder's."""
    others = sorted({commit.email for commit in commits} - {old.holder})
    if not others:
        return
    now = held("HEAD", old.path)
    keyed = f"the agreement {old.path}"
    changes: list[tuple[str, str]] = []
    if path is None:
        changes.append((canon_files.VALUES, f"no longer names {keyed}"))
    elif path != old.path:
        changes.append((canon_files.VALUES, f"names {path} in place of {keyed}"))
    if now != old.agreement:
        changes.append((old.path, "is removed" if now is None else "is changed"))
    for subject, change in changes:
        findings.finding(
            subject,
            f"{change}, which is the holder's alone to do: {old.holder} is the"
            f" holder, and {', '.join(others)} wrote commits of this change",
        )


def grown(old: Footing) -> None:
    """Write a finding where the record lost a row of the base's, or its first."""
    now = [line for _, line in entries(held("HEAD", RECORD))]
    lost = [line for line in old.signed if line not in now]
    if lost:
        findings.finding(
            RECORD,
            "a row of the base's is changed or removed, and the record only grows",
            ["put it back as it was; a right one may follow it:", *lost],
        )
    elif now[0] != old.signed[0]:
        findings.finding(
            RECORD,
            "the base's first row is no longer the first",
            ["add a row below the others:", old.signed[0]],
        )


def formed(record: bytes) -> bool:
    """Hold a record's form, with a finding for each thing out of it.

    Returns:
        True when every row is whole, and the first alone is the holder's.

    """
    broken = [(at, line) for at, line in entries(record) if not ROW.fullmatch(line)]
    for at, line in broken:
        findings.finding(
            RECORD,
            f"line {at} is not a row of four whole fields: {line}",
            [wanted("email", "SHA-256 of the agreement")],
        )
    if broken:
        return False
    signers = rows(record)
    holders = [row for row in signers if row.holder]
    if holders and holders == signers[:1]:
        return True
    findings.finding(
        RECORD,
        "its first row, and no other, is the holder's",
        ["end the holder's name in ` (holder)`"],
    )
    return False


def wanted(email: str, digest: str) -> str:
    """Write the row a person adds.

    Returns:
        The row, its name and its date left to them.

    """
    return f"| <name> | <{email}> | <YYYY-MM-DD> | `{digest}` |"


def unaccepted(
    path: str, digest: str, signers: list[Row], authors: dict[str, list[str]]
) -> None:
    """Write a finding for each author with no row for the agreement as it is."""
    for email, shas in authors.items():
        accepted = {row.digest for row in signers if row.email == email}
        if digest not in accepted:
            who = f"{email}, the author of {' '.join(shas)}"
            findings.finding(
                RECORD,
                f"the row of {who}, accepts another text of {path}"
                if accepted
                else f"has no row for {who}",
                [
                    "its author adds it, in a commit of their own (git commit -s):",
                    wanted(email, digest),
                ],
            )


def added_for_others(commits: list[dco.Commit]) -> None:
    """Write a finding for each row a commit adds that is not its author's."""
    # A commit is the parent of the next, and each one's record is read once.
    revisions = {sha for commit in commits for sha in (commit.sha, *commit.parents)}
    signed = {sha: rows(held(sha, RECORD)) for sha in revisions}
    for commit in commits:
        before = {row for parent in commit.parents for row in signed[parent]}
        for row in signed[commit.sha]:
            if row not in before and row.email != commit.email:
                findings.finding(
                    RECORD,
                    f"{commit.sha[: dco.SHORT]} adds the row of {row.email}, and"
                    f" its author is {commit.email}",
                    ["a row is added by the person it names, in their own commit"],
                )


def judged(
    path: str, agreement: bytes, signers: list[Row], commits: list[dco.Commit]
) -> None:
    """Judge the authors of a pull request."""
    authors: dict[str, list[str]] = {}
    for commit in commits:
        if commit.email not in AUTOMATION:
            authors.setdefault(commit.email, []).append(commit.sha[: dco.SHORT])
    unaccepted(path, hashlib.sha256(agreement).hexdigest(), signers, authors)
    added_for_others(commits)


def required(path: str, subject: str, why: str) -> bytes:
    """Read a file the change's head has to hold.

    Returns:
        Its content.

    Raises:
        findings.RefusedError: it is not there; `subject` is the file to
            change, and `why` what is wrong with it.

    """
    content = held(queue_head.head(), path)
    if content is None:
        raise findings.RefusedError(
            why,
            ["add it, or merge the base branch in where it is there already"],
            subject=subject,
        )
    return content


def accepted(path: str, commits: list[dco.Commit], before: list[Row] | None) -> str:
    """Hold the head's record, and the authors of `commits` to it.

    `before` is the record a base with no footing holds, None where the base
    has one.

    Returns:
        What was held.

    """
    agreement = required(
        path,
        canon_files.VALUES,
        f"names the agreement {path}, which is not in the change's head",
    )
    record = required(
        RECORD, RECORD, f"not in the change's head: it holds who accepted {path}"
    )
    signers = rows(record)
    said = f"{len(signers)} row(s) of {RECORD} are whole"
    if not formed(record) or not commits:
        return said
    if before and signers[0] in before:
        findings.finding(
            RECORD,
            "its first row was there before the agreement was named",
            ["the holder adds it, in a commit of this pull request"],
        )
    judged(path, agreement, signers, commits)
    return f"{said}, and hold the author of each of {len(commits)} commit(s)"


def main(argv: list[str]) -> int:
    """Hold the footing, the record, and a pull request's authors to it.

    Returns:
        0: all hold, or skipped. 1: one or more do not.

    """
    argparse.ArgumentParser(
        prog="belt agreement", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if tracked.unborn():
        return skipped("no commit yet")
    event = os.environ.get("GITHUB_EVENT_NAME")
    base = queue_head.base() if event in BASED else None
    old = None if base is None else footing(base)
    path = named("HEAD")
    if path is None and old is None:
        return skipped(f"no agreement named in {canon_files.VALUES}")
    # The commits whose authors are judged: none off a pull request's run.
    commits = dco.ahead(base) if base and event == "pull_request" else []
    written = findings.written()
    if old is not None:
        retaken(old, path, commits)
        if path is not None:
            grown(old)
    said = "the agreement is taken away, and no one is held to it"
    if path is not None and findings.written() == written:
        before = rows(held(base, RECORD)) if base and old is None else None
        said = accepted(path, commits, before)
    if findings.written() > written:
        return 1
    say(f"{NAME}: {said}")
    return 0
