"""lint:agreement: each author of a change accepted the contributor agreement.

A repository takes contributions on the sign-off alone, which lint:dco
holds, or on the sign-off and an agreement (#3906). `agreement` in its
`.github/canon.toml` names the agreement's tracked file; with no such key
this skips.

THE RECORD is RECORD, a tracked Markdown table: under its heading and its
rule, a row for each person who has accepted, whose four fields are their
name, the email of their commits, the date, and the SHA-256 of the
agreement's file as they accepted it:

    | Ada Lovelace | <ada@example.org> | 2027-01-31 | `<64 hex digits>` |

The first row is the holder's, the one the agreement is made with, and
that name alone ends in ` (holder)`. A row is the whole line, one space
about each field. Every run holds that form, at the change's head
(queue_head.py's `head`).

ON A PULL REQUEST'S RUN, and nowhere else, the authors are judged. The
commits are dco.py's `ahead`, from queue_head.py's `base`:

- each author's email is named by a row whose hash is the agreement's file
  as it is at the head;
- a commit that adds a row, one none of its parents holds, is authored by
  the email the row names;
- where the pull request changes the agreement's file, each of its authors
  is the holder: the one the base's record names, or the head's where the
  base has no record.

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
from belt.skipped import Skip, skipped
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


class Row(NamedTuple):
    """One person's acceptance, as the record holds it."""

    name: str
    holder: str | None
    email: str
    date: str
    digest: str


def named() -> str | Skip:
    """Read which file the repository's agreement is.

    Returns:
        Its path; a skip where the repository names none.

    """
    if not tracked.has(canon_files.VALUES):
        return Skip(f"no {canon_files.VALUES} tracked")
    path = canon_files.values().agreement
    if path is None:
        return Skip(f"{canon_files.VALUES} names no agreement")
    return str(path)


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


def entries(record: bytes) -> list[tuple[int, str]]:
    """List the lines of a record that are to be rows.

    Returns:
        Each line of its table but the heading and the rule, and its number.

    """
    numbered = enumerate(decoded.lines(os.fsdecode(record)), 1)
    return [(at, line) for at, line in numbered if line.startswith("|")][HEADING:]


def rows(record: bytes | None) -> list[Row]:
    """Read the rows of a record, where there is one.

    Returns:
        Each, in order; a line that is none is left out.

    """
    found = (ROW.fullmatch(line) for _, line in entries(record or b""))
    return [Row(*row.groups()) for row in found if row is not None]


def formed(record: bytes) -> None:
    """Write a finding for each thing out of the record's form.

    Every row is whole, and then the first alone is the holder's.
    """
    broken = [(at, line) for at, line in entries(record) if not ROW.fullmatch(line)]
    for at, line in broken:
        findings.finding(
            RECORD,
            f"line {at} is not a row of four whole fields: {line}",
            [wanted("email", "SHA-256 of the agreement")],
        )
    signers = rows(record)
    holders = [row for row in signers if row.holder]
    if not broken and (not holders or holders != signers[:1]):
        findings.finding(
            RECORD,
            "its first row, and no other, is the holder's",
            ["end the holder's name in ` (holder)`"],
        )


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
        if digest in accepted:
            continue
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


def judged(path: str, agreement: bytes, signers: list[Row]) -> int:
    """Judge the authors of a pull request.

    Returns:
        How many commits it holds.

    """
    base = queue_head.base()
    commits = dco.ahead(base)
    authors: dict[str, list[str]] = {}
    for commit in commits:
        if commit.email not in AUTOMATION:
            authors.setdefault(commit.email, []).append(commit.sha[: dco.SHORT])
    unaccepted(path, hashlib.sha256(agreement).hexdigest(), signers, authors)
    added_for_others(commits)
    # HEAD is the pull request merged onto its base, so they differ by it alone.
    if held("HEAD", path) != held(base, path):
        holder = (rows(held(base, RECORD)) or signers)[0].email
        others = [email for email in authors if email != holder]
        if others:
            findings.finding(
                path,
                "changed by a pull request that is not its holder's alone:"
                f" {holder} is the holder, and {', '.join(others)} wrote commits"
                " of it",
            )
    return len(commits)


def main(argv: list[str]) -> int:
    """Hold the record, and a pull request's authors to it.

    Returns:
        0: all hold, or skipped. 1: one or more do not.

    Raises:
        findings.RefusedError: the agreement or the record is not in the
            change's head; the subject is the file that is to be changed.

    """
    argparse.ArgumentParser(
        prog="belt agreement", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    path = named()
    if isinstance(path, Skip):
        return skipped(path.why)
    head = queue_head.head()
    agreement, record = held(head, path), held(head, RECORD)
    if agreement is None:
        raise findings.RefusedError(
            f"names the agreement {path}, which is not in the change's head",
            subject=canon_files.VALUES,
        )
    if record is None:
        raise findings.RefusedError(
            f"not in the change's head: it holds who accepted {path}",
            subject=RECORD,
        )
    before = findings.written()
    formed(record)
    if findings.written() > before:
        return 1
    signers = rows(record)
    said = f"{len(signers)} row(s) of {RECORD} are whole"
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        count = judged(path, agreement, signers)
        said += f", and hold the author of each of {count} commit(s)"
    if findings.written() > before:
        return 1
    say(f"{NAME}: {said}")
    return 0
