"""agreement.py, on records and pull requests nobody wrote down (#3906).

Each example is a real history, so what is judged is what git answers for it:

- V: an author of a pull request is named exactly when no row of the head's
  record holds their email beside the hash of the head's agreement, and the
  automation never is.
- V: a commit is named for each row it adds of another's, and for no other:
  one its parent held, or its own author's, is none.
- V: a pull request that changes the agreement names each author but the
  holder, and one that does not names none for it.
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
    """What a commit holds: the agreement, and the rows under the holder's."""

    text: str
    signers: list[Accepted]

    def record(self) -> str:
        """Write the record, the holder's row first.

        Returns:
            Its text.

        """
        first = f"| H (holder) | <{HOLDER}> | 2027-01-01 | `{digest(self.text)}` |\n"
        rows = (
            f"| N | <{email}> | 2027-01-01 | `{digest(text)}` |\n"
            for email, text in self.signers
        )
        return TABLE + first + "".join(rows)

    def rows(self) -> set[Accepted | tuple[str, Accepted]]:
        """Name each row, the holder's apart from any other of theirs.

        Returns:
            The rows.

        """
        return {("holder", Accepted(HOLDER, self.text)), *self.signers}

    def files(self) -> dict[str, str]:
        """Write the whole tree.

        Returns:
            Each file's text by its path.

        """
        return {VALUES: KEYED, "CLA.md": self.text, "CLA-SIGNERS.md": self.record()}


STATE = st.builds(
    State,
    st.sampled_from([TEXTS[0], *TEXTS]),
    st.lists(
        st.builds(Accepted, st.sampled_from(PEOPLE), st.sampled_from(TEXTS)),
        max_size=3,
        unique=True,
    ),
)
AUTHOR = st.sampled_from([*PEOPLE, *AUTOMATION])


def expected(
    base: State, changes: list[tuple[str, State]], ids: list[str]
) -> set[tuple[str, ...]]:
    """Judge a pull request from what was drawn.

    Returns:
        Each finding, as its kind and whom it names.

    """
    head = changes[-1][1]
    authors = {email for email, _ in changes} - {*AUTOMATION}
    accepted = {email for email, text in head.signers if text == head.text} | {HOLDER}
    want: set[tuple[str, ...]] = {("author", email) for email in authors - accepted}
    before = base
    for sha, (author, state) in zip(ids, changes, strict=True):
        for row in state.rows() - before.rows():
            email = row.email if isinstance(row, Accepted) else HOLDER
            if email != author:
                want.add(("row", sha[:8], email, author))
        before = state
    if head.text != base.text:
        want |= {("change", email) for email in authors - {HOLDER}}
    return want


AUTHORED = re.compile(r"(?:has no|the) row (?:for|of) (\S+), the author of ")
ADDED = re.compile(r"(\S+) adds the row of (\S+), and its author is (\S+)$")
CHANGED = re.compile(r"is the holder, and (.*) wrote commits of it$")


def found(err: str) -> set[tuple[str, ...]]:
    """Read the findings back from what the command wrote.

    Returns:
        Each, as its kind and whom it names.

    """
    got: set[tuple[str, ...]] = set()
    for line in err.splitlines():
        if line.startswith("  "):
            continue
        if (author := AUTHORED.search(line)) is not None:
            got.add(("author", author[1]))
        elif (added := ADDED.search(line)) is not None:
            got.add(("row", *added.groups()))
        elif (changed := CHANGED.search(line)) is not None:
            got |= {("change", email) for email in changed[1].split(", ")}
        else:
            got.add(("unread", line))
    return got


def stood(history: histories.History, head: str, event: str) -> dict[str, str]:
    """Check a commit out, as far as the command reads the disk.

    Returns:
        The event's variables.

    """
    history.refs({"HEAD": head})
    history.track(head)
    (history.root / ".github").mkdir()
    (history.root / VALUES).write_text(KEYED)
    named = history.root / ".git" / "event.json"
    named.write_text(json.dumps({event: {"base": {"ref": "main"}}}))
    return {"GITHUB_EVENT_NAME": event, "GITHUB_EVENT_PATH": str(named)}


@given(STATE, st.lists(st.tuples(AUTHOR, STATE), min_size=1, max_size=3))
def test_a_pull_requests_findings_are_its_authors(
    base: State, changes: list[tuple[str, State]]
) -> None:
    """Each author with no row, each row of another's, each hand in a change."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        commits = [
            histories.Commit(files=state.files(), parents=(at,), email=author.encode())
            for at, (author, state) in enumerate(changes)
        ]
        merge = histories.Commit(
            files=changes[-1][1].files(), parents=(0, len(commits))
        )
        root, *ids, head = history.commit(
            histories.Commit(files=base.files()), *commits, merge
        )
        history.refs({"refs/remotes/origin/main": root})
        environ = stood(history, head, "pull_request")
        with histories.standing(history.root, environ):
            got = ended(TASK, lambda: agreement.main([]))
    want = expected(base, changes, ids)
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
    opened = State(TEXTS[0], []).record()
    files = State(TEXTS[0], []).files()
    files["CLA-SIGNERS.md"] = opened + "".join(f"{line}\n" for line in lines)
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        (head,) = history.commit(histories.Commit(files=files))
        environ = stood(history, head, "push")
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
