"""The documents StrykerJS writes, drawn (#3661).

A listing (`stryker serve stdio`) and a run's report share one `files`
object: each file's mutants, by the schema mutation-testing-report-schema
1.0. `LISTING` draws the mutants of one, each with why its site excludes it,
and `files_of` spells them as StrykerJS does. `broken` draws a document with
one value of it, at any depth, replaced by any other or left out: what a
StrykerJS of another version might write.

What the two promise, held here: the belt reads back the mutants that were
spelled, and a broken document is another document.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import stryker_discover
from belt.stryker_discover import Listing, Mutant
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Mapping

# A name git can track, relative to the tree's top.
PART = st.text(
    st.characters(exclude_characters="/\0", exclude_categories=["Cs"]),
    min_size=1,
    max_size=6,
).filter(lambda part: part not in {".", ".."})
PATH = st.lists(PART, min_size=1, max_size=3).map("/".join)
MUTANT = st.builds(
    Mutant,
    st.sampled_from(["a.ts", "src/b.ts"]) | PATH,
    st.integers(1, 9),
    st.integers(1, 9),
    st.integers(1, 9),
    st.integers(1, 9),
    st.sampled_from(["BlockStatement", "StringLiteral"]),
    st.text(max_size=8),
)
# None where it is to be judged, "" for an exclusion that gives no reason.
REASON = st.none() | st.just("") | st.text(max_size=8)
LISTING: st.SearchStrategy[Listing] = st.dictionaries(MUTANT, REASON, max_size=6)


def spelled(mutant: Mutant) -> dict[str, object]:
    """Spell what every document says of a mutant.

    Returns:
        The mutant's object, with no status.

    """
    return {
        "id": "0",
        "location": {
            "start": {"line": mutant.line, "column": mutant.column},
            "end": {"line": mutant.end_line, "column": mutant.end_column},
        },
        "mutatorName": mutant.mutator,
        "replacement": mutant.replacement,
    }


def files_of(told: Mapping[Mutant, dict[str, object]]) -> dict[str, object]:
    """Spell a `files` object, with what is told of each mutant beside it.

    Returns:
        The object.

    """
    mutants: dict[str, list[dict[str, object]]] = {}
    for mutant, more in told.items():
        mutants.setdefault(mutant.path, []).append(spelled(mutant) | more)
    return {path: {"mutants": listed} for path, listed in mutants.items()}


def listed(listing: Listing) -> dict[str, object]:
    """Spell a listing as the server answers with it.

    Returns:
        Its `files`: a status only where a site excludes the mutant, and a
        reason only where the site gives one.

    """
    told: dict[Mutant, dict[str, object]] = {}
    for mutant, reason in listing.items():
        told[mutant] = {} if reason is None else {"status": "Ignored"}
        if reason:
            told[mutant]["statusReason"] = reason
    return files_of(told)


@st.composite
def broken(draw: st.DrawFn, document: object) -> object:
    """Replace one value of a document by any other, or leave it out.

    Returns:
        The document, the rest of it as it was.

    """
    if isinstance(document, dict) and document and draw(st.booleans()):
        key = draw(st.sampled_from([*document]))
        rest = {name: value for name, value in document.items() if name != key}
        if draw(st.booleans()):
            return rest
        return {**document, key: draw(broken(document[key]))}
    if isinstance(document, list) and document and draw(st.booleans()):
        index = draw(st.integers(0, len(document) - 1))
        changed = draw(broken(document[index]))
        return [*document[:index], changed, *document[index + 1 :]]
    return draw(JSON.filter(lambda value: json.dumps(value) != json.dumps(document)))


@given(LISTING)
def test_a_listing_reads_back(listing: Listing) -> None:
    """Every mutant spelled, with its reason, and no other."""
    assert stryker_discover.read_listing(listed(listing)) == listing


@given(LISTING.map(listed), st.data())
def test_a_broken_document_is_another(document: object, data: st.DataObject) -> None:
    """One value differs, as the document would be written."""
    other = data.draw(broken(document))
    assert json.dumps(other) != json.dumps(document)
