"""agreement.py, on records and pull requests nobody wrote down (#3906).

Each example is a real history, so what is judged is what git answers for it:

- V: an author of a pull request is named exactly when no row of the head's
  record holds their email beside the hash of the head's agreement, and the
  automation never is.
- V: a commit is named for each row it adds of another's, and for no other:
  one its parent held, or its own author's, is none.
- V: a pull request that unsets the key or changes the agreement's file names
  each author but the base's holder, and one by the holder alone none; one
  that unsets it is asked nothing more.
- V: while the key stands, each row of the base's that is gone is named, on a
  pull request's run and on the queue's, whoever wrote the change. The queue's
  names no one else.
- T: a row of a person's four fields reads back as them, whatever they hold.
- R: a line of the table that is no such row is named by its number, and a
  record of anything else at all is judged without a crash.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import given
from hypothesis import strategies as st

from belt import agreement
from tests.support import histories
from tests.support.ended import ended

TASK = "lint:agreement"
VALUES = ".github/canon.toml"
KEYED = 'default-branch = "main"\nagreement = "CLA.md"\n\n[workflows]\n'
UNKEYED = 'default-branch = "main"\n\n[workflows]\n'
TABLE = "| Name | Email | Date | SHA-256 |\n|---|---|---|---|\n"
HOLDER = "holder@example.invalid"
PEOPLE = [HOLDER, "a@example.invalid", "a+b@example.invalid", "A@example.invalid"]
AUTOMATION = sorted(agreement.AUTOMATION)
TEXTS = ["I agree.\n", "I agree, and more.\n"]


def digest(text: str) -> str:
    """Hash a text as the record does.

    Returns:
        Its SHA-256, in hex.

    """
    return hashlib.sha256(text.encode()).hexdigest()


class Accepted(NamedTuple):
    """A row: whose, and the text they accepted."""

    email: str
    text: str


class State(NamedTuple):
    """What a commit holds: the agreement, the rows, and the key or not."""

    text: str
    signers: list[Accepted]
    keyed: bool = True

    def record(self) -> str:
        """Write the record, the holder's row first and always the same.

        Returns:
            Its text.

        """
        first = f"| H (holder) | <{HOLDER}> | 2027-01-01 | `{digest(TEXTS[0])}` |\n"
        rows = (
            f"| N | <{email}> | 2027-01-01 | `{digest(text)}` |\n"
            for email, text in self.signers
        )
        return TABLE + first + "".join(rows)

    def files(self) -> dict[str, str]:
        """Write the whole tree.

        Returns:
            Each file's text by its path.

        """
        return {
            VALUES: KEYED if self.keyed else UNKEYED,
            "CLA.md": self.text,
            "CLA-SIGNERS.md": self.record(),
        }


SIGNERS = st.lists(
    st.builds(Accepted, st.sampled_from(PEOPLE), st.sampled_from(TEXTS)),
    max_size=3,
    unique=True,
)
AUTHOR = st.sampled_from([*PEOPLE, HOLDER, *AUTOMATION])
# One commit of a change, over its base's state: who wrote it, whether it keeps
# the key, whether it keeps the text, the rows it adds, and how many of the
# base's first ones it drops.
CHANGE = st.tuples(
    AUTHOR,
    st.sampled_from([True, True, True, False]),
    st.sampled_from([True, True, False]),
    SIGNERS,
    st.sampled_from([0, 0, 0, 1]),
)


class Change(NamedTuple):
    """A base, and the commits on it, each its author and what it holds."""

    base: State
    commits: list[tuple[str, State]]


def draw_change(draw: st.DrawFn) -> Change:
    """Draw a base under an agreement, and what a change makes of it.

    Returns:
        Both.

    """
    base = State(draw(st.sampled_from(TEXTS)), draw(SIGNERS))
    (other,) = {*TEXTS} - {base.text}
    commits: list[tuple[str, State]] = []
    for author, keyed, same, added, dropped in draw(
        st.lists(CHANGE, min_size=1, max_size=3)
    ):
        kept = base.signers[dropped:]
        new = [row for row in added if row not in kept]
        text = base.text if same else other
        commits.append((author, State(text, kept + new, keyed)))
    return Change(base, commits)


def expected(change: Change, event: str, ids: list[str]) -> set[tuple[str, ...]]:
    """Judge a change from what was drawn.

    Returns:
        Each finding, as its kind and what it names.

    """
    base, commits = change
    head = commits[-1][1]
    authors = {email for email, _ in commits} if event == "pull_request" else set()
    want: set[tuple[str, ...]] = set()
    for email in authors - {HOLDER}:
        if not head.keyed:
            want.add(("change", VALUES, email))
        if head.text != base.text:
            want.add(("change", "CLA.md", email))
    if head.keyed:
        gone = {*base.signers} - {*head.signers}
        want |= {("lost", row.email, digest(row.text)) for row in gone}
    if want or not head.keyed or not authors:
        return want
    accepted = {row.email for row in head.signers if row.text == head.text}
    if head.text == TEXTS[0]:
        accepted.add(HOLDER)
    want = {("author", email) for email in authors - {*AUTOMATION} - accepted}
    before = base
    for sha, (author, state) in zip(ids, commits, strict=True):
        for row in {*state.signers} - {*before.signers}:
            if row.email != author:
                want.add(("row", sha[:8], row.email, author))
        before = state
    return want


AUTHORED = re.compile(r"(?:has no|the) row (?:for|of) (\S+), the author of ")
ADDED = re.compile(r"(\S+) adds the row of (\S+), and its author is (\S+)$")
CHANGED = re.compile(
    r"^lint:agreement: (\S+): .* is the holder, and (.*) wrote commits of this change$"
)
# A row given back whole: what a finding asks an author for holds `<name>`.
LOST = re.compile(r"^  \| N \| <(\S+)> \| \S+ \| `(\w+)` \|$")


def found(err: str) -> set[tuple[str, ...]]:
    """Read the findings back from what the command wrote.

    Returns:
        Each, as its kind and whom it names.

    """
    got: set[tuple[str, ...]] = set()
    for line in err.splitlines():
        if (lost := LOST.search(line)) is not None:
            got.add(("lost", *lost.groups()))
        elif (author := AUTHORED.search(line)) is not None:
            got.add(("author", author[1]))
        elif (added := ADDED.search(line)) is not None:
            got.add(("row", *added.groups()))
        elif (changed := CHANGED.search(line)) is not None:
            got |= {("change", changed[1], email) for email in changed[2].split(", ")}
        elif not line.startswith("  ") and "the record only grows" not in line:
            got.add(("unread", line))
    return got


def stood(
    history: histories.History, base: str, head: str, event: str
) -> dict[str, str]:
    """Check a commit out, on a run of `event` whose base is `base`.

    Returns:
        The event's variables.

    """
    history.refs({"HEAD": head, "refs/remotes/origin/main": base})
    queued = {
        "base_sha": base,
        "head_sha": head,
        "head_ref": f"refs/heads/gh-readonly-queue/main/pr-1-{base}",
    }
    named = history.root / ".git" / "event.json"
    named.write_text(
        json.dumps({"pull_request": {"base": {"ref": "main"}}, "merge_group": queued})
    )
    return {"GITHUB_EVENT_NAME": event, "GITHUB_EVENT_PATH": str(named)}


@given(
    st.composite(draw_change)(),
    st.sampled_from(["pull_request", "pull_request", "merge_group"]),
)
def test_a_changes_findings_are_its_own(change: Change, event: str) -> None:
    """The footing's, or else each author with no row and each row of another's."""
    base, made = change
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        commits = [
            histories.Commit(files=state.files(), parents=(at,), email=author.encode())
            for at, (author, state) in enumerate(made)
        ]
        merge = histories.Commit(files=made[-1][1].files(), parents=(0, len(commits)))
        root, *ids, head = history.commit(
            histories.Commit(files=base.files()), *commits, merge
        )
        environ = stood(history, root, head, event)
        with histories.standing(history.root, environ):
            got = ended(TASK, lambda: agreement.main([]))
    want = expected(change, event, ids)
    assert found(got.err) == want
    assert got.status == bool(want)
    assert bool(got.out) != bool(want)


# What a field of a Markdown table's row can hold, and keep its ends.
FIELD = st.text(
    st.characters(codec="utf-8", exclude_characters="|\r\n"), min_size=1, max_size=12
).filter(lambda text: text == text.strip() and not text.endswith("(holder)"))
ADDRESS = st.from_regex(r"[^|<>\s]{1,12}", fullmatch=True)
DATE = st.dates().map(str)
HASH = st.binary(min_size=32, max_size=32).map(bytes.hex)


@given(FIELD, st.sampled_from([None, " (holder)"]), ADDRESS, DATE, HASH)
def test_a_row_reads_back(
    name: str, mark: str | None, email: str, date: str, hashed: str
) -> None:
    """Its name without the holder's mark, and the other three as written."""
    line = f"| {name}{mark or ''} | <{email}> | {date} | `{hashed}` |\n"
    (row,) = agreement.rows((TABLE + line).encode())
    assert row == agreement.Row(name, mark, email, date, hashed)


LINE = st.text(st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=12)
GOOD = f"| N | <{PEOPLE[1]}> | 2027-01-01 | `{digest(TEXTS[0])}` |"


@given(st.lists(LINE | LINE.map("| {} |".format) | st.just(GOOD), max_size=5))
def test_a_line_that_is_no_row_is_named(lines: list[str]) -> None:
    """By its number, prose between the rows counted and never judged."""
    state = State(TEXTS[0], [])
    opened, files = state.record(), state.files()
    files["CLA-SIGNERS.md"] = opened + "".join(f"{line}\n" for line in lines)
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        (head,) = history.commit(histories.Commit(files=files))
        environ = stood(history, head, head, "push")
        with histories.standing(history.root, environ):
            got = ended(TASK, lambda: agreement.main([]))
    first = opened.count("\n") + 1
    want = [
        at
        for at, line in enumerate(lines, first)
        if line.startswith("|") and line != GOOD
    ]
    named = re.compile(r"^lint:agreement: \S+ line ([0-9]+) is not", re.MULTILINE)
    assert [int(line[1]) for line in named.finditer(got.err)] == want
    assert got.status == bool(want)
