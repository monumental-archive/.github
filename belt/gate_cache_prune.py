"""Delete the cache entries a push to the default branch has replaced (#3908).

GitHub holds a repository to 10 GB of cache entries and ejects the one read
longest ago. A push that replaces an entry has often restored the old one
first, so the old one was read as lately as anything that push saved, and
outlives an entry with fewer readers that a pull request still needs. Nothing
else deletes it.

WHAT REPLACES WHAT. Two keys that differ only in the part that moves name one
thing at two contents. That part is what follows a key's last `-`: the digest
of what the entry was made from, or the commit (belt/gate_cache_key.py has the
law). Of the entries of one such set, the one read last is kept, the later
made where two were read at once, and the rest are deleted. Not the newest: a
push that goes back to an earlier lock restores the earlier entry exactly and
saves nothing, and the newest is then the one no run needs. A set whose
earlier parts moved, as at a compiler's bump, is replaced by nothing: it goes
unread, which GitHub ejects first. A key with no `-` is a set of its own.

ANOTHER PARTY'S KEYS are its own to spell, so MOVING says what moves in each
family that was read, by how its keys begin. CodeQL's default setup saves an
entry for each language on every push to the default branch, deletes none, and
ends its key in the commit, the run and the attempt. It restores the newest
under the key up to its CodeQL version, so the entries that share that much
are one set (`src/overlay/caching.ts` in github/codeql-action, read at
6530cf33). A key of a family with any other ending is a set of its own: where
the party changes its spelling, nothing of its is deleted.

WHOSE ENTRIES. Every one on the ref the run is of, whichever workflow saved
it. `gate (cache prune)` in ci.yml runs this on a push to the default branch
alone, so that ref is the default branch's. The entries are listed oldest
first, so one saved while the pages are read lands after them all and moves
none.

Each key deleted is said with its size, and then what the ref holds, in the
binary units GitHub counts its limit in. An entry already gone is no failure.
Any other answer that is not a success is a refusal that names the key.

GH_TOKEN needs `actions: write`. The repository is GITHUB_REPOSITORY, the ref
GITHUB_REF; belt/github_api.py says how GitHub is asked.

Usage:
  belt gate-cache-prune
"""

import argparse
import datetime as dt
import re
import time
import urllib.parse
from http import HTTPStatus
from typing import NamedTuple

from belt import decoded, findings, github_api, inputs, typed_std, workflow_command

NAME = "gate-cache-prune"
# The most entries GitHub lists on a page.
PAGE = 100
# What GitHub asks a client that makes many deletes to leave between two, or
# its secondary rate limit refuses them.
PAUSE_SECONDS = 1
# What moves in a key when its contents are replaced: by how the keys of
# another party's family begin, and in every other key.
MOVING = {"codeql-overlay-base-database-": re.compile(r"-[0-9a-f]{40}-[0-9]+-[0-9]+\Z")}
LAST_PART = re.compile(r"-[^-]*\Z")
MIB = 2**20
GIB = 2**30


class UnsuccessfulError(findings.RefusedError):
    """An answer that is no success, with what GitHub said of it."""

    def __init__(self, about: str, answer: typed_std.Answer) -> None:
        """Say what was asked about, and the status and body that came back."""
        super().__init__(
            f"{about}: GitHub answered HTTP {answer.status}",
            decoded.lines(decoded.shown_text(answer.body)),
        )


class Entry(NamedTuple):
    """One cache entry, as GitHub lists it."""

    id: int
    key: str
    size: int
    read: dt.datetime
    made: dt.datetime

    @property
    def replaces(self) -> tuple[str, bool]:
        """What it shares with the entries it replaces, and whether any part moves.

        Where none does it is the whole key, which another's shared part may
        spell too: the two are no set.
        """
        moving = next(
            (part for begins, part in MOVING.items() if self.key.startswith(begins)),
            LAST_PART,
        )
        moved = moving.search(self.key)
        return (self.key[: moved.start()], True) if moved else (self.key, False)


def moment(value: object, where: str) -> dt.datetime:
    """Read a time GitHub wrote, which names its offset.

    Returns:
        The time.

    Raises:
        decoded.UndecodableError: it is no time, or names no offset.

    """
    text = decoded.as_str(value, where)
    try:
        read = dt.datetime.fromisoformat(text)
    except ValueError as err:
        raise decoded.UndecodableError(f"{where} is no time: {text!r}") from err
    if read.tzinfo is None:
        raise decoded.UndecodableError(f"{where} names no offset: {text!r}")
    return read


def entries(source: bytes) -> list[Entry]:
    """Read one page of the listing.

    Returns:
        Its entries, in its order.

    """
    page = decoded.as_object(decoded.load_json(source), "the answer")
    listed = decoded.as_array(page.get("actions_caches"), "actions_caches")
    out: list[Entry] = []
    for at, raw in enumerate(listed):
        where = f"actions_caches[{at}]"
        entry = decoded.as_object(raw, where)
        out.append(
            Entry(
                id=decoded.as_int(entry.get("id"), f"{where}.id"),
                key=decoded.as_str(entry.get("key"), f"{where}.key"),
                size=decoded.as_int(
                    entry.get("size_in_bytes"), f"{where}.size_in_bytes"
                ),
                read=moment(entry.get("last_accessed_at"), f"{where}.last_accessed_at"),
                made=moment(entry.get("created_at"), f"{where}.created_at"),
            )
        )
    return out


def recency(entry: Entry) -> tuple[dt.datetime, dt.datetime]:
    """Order entries by when they were read, then by when they were made.

    Returns:
        The two times.

    """
    return entry.read, entry.made


def replaced(held: list[Entry]) -> list[Entry]:
    """Find the entries another has replaced.

    Returns:
        Every entry but the one read last of each set, in the order given.

    """
    kept = {entry.replaces: entry for entry in sorted(held, key=recency)}
    return [entry for entry in held if kept[entry.replaces] is not entry]


def ask(method: str, rest: str, about: str) -> typed_std.Answer:
    """Make one request of the repository's caches, `rest` the end of its path.

    Returns:
        The answer, whatever its status.

    Raises:
        findings.RefusedError: none came, naming what was asked about.

    """
    path = f"repos/{inputs.required('GITHUB_REPOSITORY')}/actions/caches{rest}"
    try:
        return github_api.answered(method, path, token=inputs.required("GH_TOKEN"))
    except typed_std.NoAnswerError as err:
        raise findings.RefusedError(f"{about}: {err.reason}") from err


def holding(ref: str) -> list[Entry]:
    """List every entry on a ref, oldest first.

    Returns:
        The entries of every page.

    Raises:
        UnsuccessfulError: GitHub did not list a page.
        findings.RefusedError: a page is not a listing.

    """
    out: list[Entry] = []
    while True:
        number = len(out) // PAGE + 1
        about = f"page {number} of the cache entries on {ref}"
        query = urllib.parse.urlencode({
            "ref": ref,
            "sort": "created_at",
            "direction": "asc",
            "per_page": PAGE,
            "page": number,
        })
        answer = ask("GET", f"?{query}", about)
        if not answer.ok:
            raise UnsuccessfulError(about, answer)
        try:
            page = entries(answer.body)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(f"{about}: {err}") from err
        out += page
        if len(page) < PAGE:
            return out


def delete(entry: Entry) -> None:
    """Delete one entry, and say so.

    Raises:
        UnsuccessfulError: GitHub did not, naming the key.

    """
    about = f"{entry.key} was not deleted"
    answer = ask("DELETE", f"/{entry.id}", about)
    if answer.ok:
        workflow_command.say(f"{NAME}: deleted {entry.key}, {entry.size / MIB:.2f} MiB")
    elif answer.status == HTTPStatus.NOT_FOUND:
        workflow_command.say(f"{NAME}: {entry.key} was already gone")
    else:
        raise UnsuccessfulError(about, answer)


def main(argv: list[str]) -> int:
    """Delete each entry of the run's ref that another has replaced.

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt gate-cache-prune", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    ref = inputs.required("GITHUB_REF")
    held = holding(ref)
    gone = replaced(held)
    for entry in gone:
        delete(entry)
        time.sleep(PAUSE_SECONDS)
    left = sum(entry.size for entry in held) - sum(entry.size for entry in gone)
    workflow_command.say(
        f"{NAME}: {ref} holds {len(held) - len(gone)} entries, {left / GIB:.2f} GiB,"
        f" after {len(gone)} replaced"
    )
    return 0
