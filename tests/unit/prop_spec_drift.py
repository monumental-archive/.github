"""spec_drift.py's comparison, on pages, pins and mappings nobody wrote (#3668).

The page is another party's, so its rows, their ids and their ticks are
drawn, and so are the pin and the mappings a person keeps beside it.

- V: `extract` reads each requirement row's id and ticks, in page order,
  whatever stands between the rows.
- The command is red once for each thing that is wrong and for nothing
  else: an input not tracked, a page not fetched or with no row, a pin
  that is not the page, an id nothing maps, a mapped id the pin lacks;
  and it is green where there is none.
- R: whatever TOML the mappings hold, `mapped` gives their ids or the one
  refusal of a document.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, launcher, spec_drift, typed_std
from tests.support import answering
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    import urllib.request

TASK = "audit:spec-drift"
NOT_FOUND = 404


def is_an_id(text: str) -> bool:
    """Say whether a pin's line can hold an id: `#` opens a comment there.

    Returns:
        True for any text a comment does not open.

    """
    return not text.startswith("#")


# An id as HTML has it: any character but its five spaces, so a no-break one
# and each that ends a line to some reader are among them, in its quotes. No
# DEL, which a TOML string cannot hold as it is.
ANCHOR = st.text(
    st.characters(exclude_categories=["Cs"], exclude_characters=' \t\n\f\r"<\x7f'),
    min_size=1,
    max_size=6,
).filter(is_an_id)
# What stands in a row, and between rows, that is no tick and no id.
CELL = st.sampled_from(["<td></td>", "<td>Text</td>", "✓", "</tr>\n", "<td> ✓</td>"])
OTHER = st.sampled_from(["", '<tr class="x"><td>✓</td></tr>', "<tr><th>L1</th></tr>"])


class Row(NamedTuple):
    """A requirement row as the page has it, and its line in the pin."""

    html: str
    line: str
    anchor: str


@st.composite
def rows(draw: st.DrawFn) -> Row:
    """Draw one requirement row.

    Returns:
        The row.

    """
    anchor = draw(ANCHOR)
    cells = draw(st.lists(st.just("<td>✓</td>") | CELL, max_size=6))
    more = draw(st.sampled_from(["", ' class="x"']))
    html = f'<tr id="{anchor}"{more}>{"".join(cells)}{draw(OTHER)}'
    return Row(html, f"{anchor} {cells.count('<td>✓</td>')}", anchor)


def anchor_of(row: Row) -> str:
    """Key a row by its id, which a page has once.

    Returns:
        The id.

    """
    return row.anchor


ROWS = st.lists(rows(), max_size=5, unique_by=anchor_of)


@given(OTHER, ROWS)
def test_every_requirement_row_is_read(before: str, page: list[Row]) -> None:
    """Its id and its ticks, in page order, and no other row's."""
    html = before + "".join(row.html for row in page)
    assert spec_drift.extract(html) == [row.line for row in page]


class Tree(NamedTuple):
    """What one run of the audit reads."""

    answer: typed_std.Answer | None
    page: list[Row]
    pin: list[str]
    source: list[list[str]]
    declined: list[str]
    tracked: set[str]


@st.composite
def trees(draw: st.DrawFn) -> Tree:
    """Draw a page, a pin that is often the page, and mappings that often cover it.

    Returns:
        The tree.

    """
    page = draw(ROWS)
    lines = draw(st.permutations([row.line for row in page]))
    pin = draw(st.just(list(lines)) | st.just([row.line for row in draw(ROWS)]))
    ids = [row.anchor for row in page]
    named = draw(st.just(ids) | st.lists(st.sampled_from([*ids, "x", "y z"])))
    cut = draw(st.integers(0, len(named)))
    source = draw(st.sampled_from([[named[:cut]], [[], named[:cut]]]))
    html = "".join(row.html for row in page).encode()
    answer = draw(
        st.none()
        | st.builds(
            typed_std.Answer,
            st.sampled_from([200, 200, NOT_FOUND]),
            st.just(html),
            st.just("text/html"),
        )
    )
    inputs = [spec_drift.IDENTITY, spec_drift.MATRIX, spec_drift.REQUIREMENTS]
    lost = draw(st.sampled_from([None, None, None, *inputs]))
    return Tree(answer, page, pin, source, named[cut:], {*inputs} - {lost})


def quoted(text: str) -> str:
    """Write a TOML string.

    Returns:
        The text in quotes: JSON's escapes of a text with no control
        character are TOML's.

    """
    return json.dumps(text, ensure_ascii=False)


def requirements(tree: Tree) -> str:
    """Write the mappings.

    Returns:
        The document; a row with no id has no `spec_ids`.

    """
    listed = [
        f"[[source]]\nspec_ids = [{', '.join(map(quoted, ids))}]\n"
        if ids
        else "[[source]]\n"
        for ids in tree.source
    ]
    return "".join([
        *listed,
        *(f"[[declined]]\nspec_id = {quoted(i)}\n" for i in tree.declined),
    ])


def reds(tree: Tree) -> list[str]:
    """Say what is wrong with a tree, as the audit words it.

    Returns:
        Each red's line, the task's name left out, in the order said.

    """
    found: list[str] = []
    missing = [
        path
        for path in (spec_drift.MATRIX, spec_drift.REQUIREMENTS)
        if path not in tree.tracked
    ]
    if missing:
        named = " ".join(missing)
        found.append(f"on the canon, and input(s) this leg reads are missing: {named}")
    if spec_drift.MATRIX in missing:
        return found
    if tree.answer is None or not tree.answer.ok:
        return [*found, spec_drift.UNFETCHED]
    if not tree.page:
        said = "extracted zero requirement rows — the page shape changed;"
        return [*found, said]
    if {*tree.pin} != {row.line for row in tree.page}:
        return [*found, "the spec's requirement matrix moved:"]
    if missing:
        return found
    ids = {row.anchor for row in tree.page}
    named_ids = {i for row in tree.source for i in row} | {*tree.declined}
    order = [line.rpartition(" ")[0] for line in tree.pin]
    if uncovered := [i for i in order if i not in named_ids]:
        told = " ".join(uncovered)
        found.append(f"spec requirement(s) neither mapped nor declined: {told}")
    if stale := sorted(named_ids - ids):
        found.append(f"mapping names id(s) the spec does not have: {' '.join(stale)}")
    return found


@given(trees())
def test_the_audit_names_each_red_and_no_other(tree: Tree) -> None:
    """Green where page, pin and mappings agree; else each red, said once."""

    def git(call: answering.Call) -> answering.Answer:
        return answering.Answer(status=int(call.argv[-1] not in tree.tracked))

    def answered(asked: urllib.request.Request, *, timeout: float) -> typed_std.Answer:
        if tree.answer is None:
            raise typed_std.NoAnswerError(asked.full_url, f"none in {timeout} s")
        return tree.answer

    with (
        tempfile.TemporaryDirectory() as top,
        contextlib.chdir(top),
        answering.answering(git, MISE_TASK_NAME=TASK, ORG_FINDINGS="") as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        Path("slsa").mkdir()
        Path(spec_drift.MATRIX).write_text(
            "".join(f"{x}\n" for x in ["# a", *tree.pin])
        )
        Path(spec_drift.REQUIREMENTS).write_text(requirements(tree))
        patched.setattr(typed_std, "answered", answered)
        status = launcher.ended(lambda: spec_drift.main([]))
    said = [x for x in tools.err.split("\n") if x and not x.startswith("  ")]
    if spec_drift.IDENTITY not in tree.tracked:
        skip = f"{TASK}: no tracked {spec_drift.IDENTITY}, not the canon, skipped\n"
        assert (status, tools.out, said) == (0, skip, [])
        return
    wrong = [f"{TASK}: {line}" for line in reds(tree)]
    assert (status, said) == (int(bool(wrong)), wrong)
    green = f"{TASK}: {len(tree.pin)} requirement(s), matrix unchanged, all covered\n"
    assert tools.out == ("" if wrong else green)


# Mappings of any shape a TOML document can have.
IDS: st.SearchStrategy[object] = st.lists(st.text(max_size=3), max_size=3)
SOURCE: st.SearchStrategy[object] = st.fixed_dictionaries(
    {}, optional={"spec_ids": IDS | JSON}
)
DECLINED: st.SearchStrategy[object] = st.fixed_dictionaries(
    {}, optional={"spec_id": st.text(max_size=3) | JSON}
)
TABLE: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={
        "source": st.lists(SOURCE, max_size=3) | JSON,
        "declined": st.lists(DECLINED, max_size=3) | JSON,
    },
)


def texts(value: object) -> set[str]:
    """Collect every string a value holds, at any depth.

    Returns:
        The strings.

    """
    if decoded.is_object(value):
        return {*value}.union(*map(texts, value.values()))
    if decoded.is_array(value):
        return set[str]().union(*map(texts, value))
    return {value} if isinstance(value, str) else set()


@given(TABLE)
@example({"source": [{"spec_ids": "ab"}]})
def test_mappings_are_ids_or_a_refusal(table: dict[str, object]) -> None:
    """Distinct ids the table holds, sorted, or the one refusal."""
    try:
        ids = spec_drift.mapped(table)
    except decoded.UndecodableError:
        return
    assert ids == sorted({*ids})
    assert {*ids} <= texts(table)
