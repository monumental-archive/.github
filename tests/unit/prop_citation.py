"""citation.py's derivation, on sources nobody wrote down (.github#3659).

What reads CITATION.cff back for a deposit is held by
`release/prop_mint_doi.py`; here is what writes it. The properties of
`test_citation.py`'s fixed rows, over generated REUSE.toml and
CITATION.cff files, in a repository with a commit or none:

- Invariance (V): the render states REUSE.toml's own facts, and each field
  the committed file holds in place of its default; a committed file git
  does not track holds none.
- Idempotence (I): a second run writes the bytes the first wrote.
- Refusal (R): any REUSE.toml and any CITATION.cff end in a render, a
  refusal said at 0 with nothing written, or a finding on the file that did
  not read.
- Agreement (A): `fix:citation` writes exactly where a tracked workflow has
  publish.yml mint a DOI, which is where `lint:citation` asks for the file.
  Where none does, the lint skips, or names a citation that is tracked; and
  a workflow that does not parse ends both in the same words (#3886).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import datetime as dt
import json
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import citation, citation_check, clock
from tests.support import checkouts, prop_toml, trees
from tests.support.citation import MINT, WORKFLOW
from tests.support.ended import ended

REUSE = "REUSE.toml"
CFF = "CITATION.cff"
TASK = "fix:citation"
LINT = "lint:citation"
# A date git takes for a commit.
DATE = st.dates(dt.date(1971, 1, 1), dt.date(2099, 12, 31))
# The moment the belt's clock is stopped at.
NOW = st.datetimes(timezones=st.just(dt.UTC))
# One line of text, as a field of either file holds: any character but the two
# the belt reads as a line's end (.github#3566).
LINE = st.text(
    st.characters(exclude_characters="\r\n", exclude_categories=["Cs"]),
    min_size=1,
    max_size=10,
)
WORD = st.from_regex(r"[A-Za-z][a-z'-]{0,8}", fullmatch=True)
DOI = st.from_regex(r"10\.[0-9]{4,5}/zenodo\.[0-9]{1,9}", fullmatch=True)
RELEASED = st.dates().map(dt.date.isoformat)


class Committed(NamedTuple):
    """The fields a committed CITATION.cff states, None for one it does not."""

    title: str | None = None
    version: str | None = None
    released: str | None = None
    concept: str | None = None
    quoted: bool = False

    def text(self) -> str:
        """Write the file, with a line of its own before and after each field.

        Returns:
            The text.

        """
        quote = '"' if self.quoted else ""
        lines = ["cff-version: 1.2.0", "authors:", "  - title: none of the file's"]
        if self.title is not None:
            lines.append(f"title: {self.title}")
        if self.version is not None:
            lines.append(f"version: {self.version}")
        if self.released is not None:
            lines.append(f"date-released: {quote}{self.released}{quote}")
        if self.concept is not None:
            lines += ["identifiers:", "  - type: doi", f"    value: {self.concept}"]
        return "\n".join([*lines, "# end", ""])


COMMITTED = st.builds(
    Committed,
    st.none() | LINE,
    st.none() | LINE,
    st.none() | RELEASED,
    st.none() | DOI,
    st.booleans(),
)


def noon(date: dt.date | None) -> int | None:
    """Time a commit on a date, None for no commit.

    Returns:
        The seconds since the epoch.

    """
    if date is None:
        return None
    return int(dt.datetime.combine(date, dt.time(12), dt.UTC).timestamp())


def reuse(supplier: str, url: str) -> str:
    """Write a REUSE.toml that states every fact.

    Returns:
        The TOML text.

    """
    return prop_toml.written({
        "SPDX-PackageSupplier": supplier,
        "SPDX-PackageDownloadLocation": url,
        "annotations": [{"SPDX-License-Identifier": "0BSD"}],
    })


@given(st.none() | DATE, NOW)
def test_the_date_is_the_last_commits_or_todays(
    date: dt.date | None, now: dt.datetime
) -> None:
    """Today's, in UTC, where the branch has no commit."""
    with (
        checkouts.standing({}, when=noon(date)),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(clock, "now", lambda: now)
        found = citation.last_commit_date()
    assert found == (date or now.date()).isoformat()


@given(st.lists(WORD, min_size=1, max_size=4))
def test_the_last_word_is_the_family_name(words: list[str]) -> None:
    """And what precedes it is given; one word is both."""
    family, given_ = citation.names(" ".join(words))
    assert family == words[-1]
    assert given_ == " ".join(words[:-1] or words)


class Drawn(NamedTuple):
    """A tree with both facts stated, and what holds the committed file."""

    person: str
    address: str
    owner: str
    repo: str
    committed: Committed
    how: str
    date: dt.date | None


TREE = st.builds(
    Drawn,
    st.lists(WORD, min_size=1, max_size=3).map(" ".join),
    st.sampled_from(["", " <a@example.invalid>", " <a@b> <c@d>"]),
    st.sampled_from(["https://github.com/o/", "o/", ""]),
    WORD,
    COMMITTED,
    st.sampled_from(["tracked", "untracked", "absent"]),
    st.none() | DATE,
)


@given(TREE, NOW)
@example(
    Drawn("A B", "", "o/", "x", Committed(title="a\x85b\u2028"), "tracked", date=None),
    dt.datetime(2026, 1, 2, tzinfo=dt.UTC),
)
def test_the_render_states_both_files_and_stands(
    drawn: Drawn, now: dt.datetime
) -> None:
    """Each field from the file that states it; a second run moves nothing."""
    repo, committed, how = drawn.repo, drawn.committed, drawn.how
    url = drawn.owner + repo
    files: dict[str, str | bytes | None] = {
        REUSE: reuse(drawn.person + drawn.address, url),
        WORKFLOW: MINT,
    }
    if how == "tracked":
        files[CFF] = committed.text()
    beside = {CFF: committed.text()} if how == "untracked" else {}
    kept = committed if how == "tracked" else Committed()
    with (
        checkouts.standing(files, untracked=beside, when=noon(drawn.date)) as root,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(clock, "now", lambda: now)
        done = ended(TASK, lambda: citation.main([]))
        text = Path(CFF).read_text()
        trees.git(root, "add", CFF)
        again = ended(TASK, lambda: citation.main([]))
        assert (again, Path(CFF).read_text()) == (done, text)
    assert (done.status, done.err) == (0, "")
    family, given_ = citation.names(drawn.person)
    lines = text.split("\n")
    assert lines[lines.index("type: software") - 1 :][:8] == [
        f"title: {kept.title or repo}",
        "type: software",
        "authors:",
        f"  - family-names: {family}",
        f"    given-names: {given_}",
        f"repository-code: {url}",
        "license: 0BSD",
        f"version: {kept.version or '0.0.0'}",
    ]
    released = kept.released or (drawn.date or now.date()).isoformat()
    assert citation.first(lines, "date-released: ") == released
    assert citation.read_citation(text).concept_doi == kept.concept


ANY_REUSE = st.dictionaries(
    st.sampled_from([
        "SPDX-PackageSupplier",
        "SPDX-PackageDownloadLocation",
        "annotations",
    ]),
    prop_toml.VALUE
    | st.lists(
        st.fixed_dictionaries({
            "SPDX-License-Identifier": st.sampled_from([
                "0BSD",
                "MIT",
                citation.PLACEHOLDER,
            ])
        }),
        max_size=2,
    ),
).map(lambda document: prop_toml.written(document).encode())
WHOLE_TEXT = (
    b'SPDX-PackageDownloadLocation = "o/x"\nSPDX-PackageSupplier = "A"\n'
    b'annotations = [{SPDX-License-Identifier = "0BSD"}]\n'
)
WHOLE = st.just(WHOLE_TEXT)


@given(
    st.none() | st.binary() | ANY_REUSE | WHOLE,
    st.sampled_from(["tracked", "gone", "absent"]),
    st.binary(),
)
@example(source=None, how="absent", content=b"")
@example(source=WHOLE_TEXT, how="gone", content=b"")
@example(
    source=b'annotations = [{SPDX-License-Identifier = "0BSD"}]',
    how="absent",
    content=b"",
)
def test_any_sources_are_rendered_or_refused(
    source: bytes | None, how: str, content: bytes
) -> None:
    """Nothing is written by a refusal, and a file that did not read is red."""
    files: dict[str, str | bytes | None] = {REUSE: source, WORKFLOW: MINT}
    committed = content if how == "tracked" else None
    if how != "absent":
        files[CFF] = committed
    with checkouts.standing(files):
        done = ended(TASK, lambda: citation.main([]))
        path = Path(CFF)
        left = path.read_bytes() if path.exists() else None
    if done.out.startswith(f"{citation.CALLER}: rendered "):
        assert left is not None
        assert left.decode().startswith(citation.HEADER)
        assert (done.status, how == "gone") == (0, False)
        return
    assert left == committed
    assert (done.status, done.out == "") in {(0, False), (1, True)}
    if done.status:
        assert done.err.startswith((
            f"{TASK}: {REUSE}: ",
            f"{TASK}: {CFF}: ",
        ))


@given(there=st.booleans())
def test_no_tracked_source_is_a_skip(*, there: bool) -> None:
    """On disk and not tracked is no source, and nothing is written."""
    beside = {REUSE: reuse("A", "o/x")} if there else {}
    with trees.standing({WORKFLOW: MINT}, untracked=beside):
        done = ended(TASK, lambda: citation.main([]))
        assert not Path(CFF).exists()
    said = f"{citation.CALLER}: no REUSE.toml, nothing to derive from\n"
    assert done == (0, said, "")


class Workflow(NamedTuple):
    """A file with one job that calls a workflow, or that is no YAML."""

    used: str
    asked: dict[str, object]
    parses: bool = True

    def text(self) -> str:
        """Write the file, as YAML's JSON.

        Returns:
            The text.

        """
        job = {"uses": self.used, "with": self.asked}
        return json.dumps({"jobs": {"r": job}}) if self.parses else "jobs: [\n"

    def mints(self) -> bool:
        """Say whether its job has publish.yml mint a DOI.

        Returns:
            True for the boolean alone, as GitHub reads the input.

        """
        publishes = self.used.partition("@")[0].endswith("/publish.yml")
        return publishes and self.asked.get("mint-doi") is True


# The places a file stands in, a workflow's and two that are not.
PLACE = st.sampled_from([
    ".github/workflows/a.yml",
    ".github/workflows/b.yaml",
    "workflow-templates/publish.yml",
    "a.yml",
])
WORKFLOWS = st.dictionaries(
    PLACE,
    st.builds(
        Workflow,
        st.sampled_from([
            "$/.github/workflows/publish.yml",
            "monumental-archive/.github/.github/workflows/publish.yml@v1",
            "monumental-archive/.github/.github/workflows/ci.yml@v1",
        ]),
        st.dictionaries(
            st.sampled_from(["mint-doi", "classes"]),
            st.sampled_from([True, False, None, 1, "true", ""]),
        ),
        st.sampled_from([True, True, True, False]),
    ),
    max_size=3,
)
MINTING = Workflow("$/.github/workflows/publish.yml", {"mint-doi": True})


@given(held=WORKFLOWS, loose=WORKFLOWS, cited=st.booleans())
@example(held={}, loose={}, cited=True)
@example(held={}, loose={".github/workflows/a.yml": MINTING}, cited=False)
@example(held={".github/workflows/a.yml": MINTING}, loose={}, cited=False)
@example(held={".github/workflows/a.yml": MINTING}, loose={}, cited=True)
@example(
    held={".github/workflows/a.yml": MINTING._replace(parses=False)},
    loose={},
    cited=True,
)
def test_the_fixer_writes_exactly_where_the_lint_asks(
    *, held: dict[str, Workflow], loose: dict[str, Workflow], cited: bool
) -> None:
    """Both halves give one answer, from the tracked workflows alone."""
    files: dict[str, str | bytes | None] = {
        name: workflow.text() for name, workflow in held.items()
    }
    files[REUSE] = WHOLE_TEXT
    if cited:
        files[CFF] = "title: x\n"
    beside = {name: loose[name].text() for name in loose.keys() - held.keys()}
    with trees.standing(files, untracked=beside) as root:
        asked = ended(LINT, lambda: citation_check.main([]))
        fixed = ended(TASK, lambda: citation.main([]))
        text = Path(CFF).read_text() if Path(CFF).exists() else ""
        trees.git(root, "add", "-A", "--", REUSE, *([CFF] if text else []))
        after = ended(LINT, lambda: citation_check.main([]))
    read = [held[name] for name in held if name.startswith(".github/workflows/")]
    if not all(workflow.parses for workflow in read):
        assert (asked.status, fixed.status) == (2, 2)
        assert asked.err.removeprefix(LINT) == fixed.err.removeprefix(TASK)
    elif any(workflow.mints() for workflow in read):
        assert asked.status == 1
        assert fixed.out.startswith(f"{TASK}: rendered {CFF} ")
        assert (after.status, after.err) == (0, "")
        return
    else:
        assert fixed == (0, f"{TASK}: no mint-doi request, skipped\n", "")
        skip = f"{LINT}: no CITATION.cff and no mint-doi request, skipped\n"
        assert (asked.status, asked.out) == ((1, "") if cited else (0, skip))
        assert asked.err.startswith(f"{LINT}: {CFF}: " if cited else "")
    assert text == ("title: x\n" if cited else "")
    assert after == asked
