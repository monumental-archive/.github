"""repro_resolve.py's manifest reader, on any JSON.

The properties of `test_repro_resolve.py`'s fixed rows (#1556), over
generated evidence manifests:

- V: `types_its_entries` reads the first entry and only the first: what
  follows it, and the order of what follows it, never moves the answer,
  and the answer is whether `jq -r '.entries[0].name // empty'` prints
  anything (null, false and "" print nothing, as does a first entry
  that is not an object).
- R: on any JSON document and any bytes, it answers or refuses by name
  (`findings.RefusedError`); it never dies with anything else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import repro_resolve as resolve
from tests.support import shared as support

if TYPE_CHECKING:
    import random

# A JSON scalar: JSON has no NaN or Infinity, and the manifest is read
# strictly (#1676), so a float that is not finite is not one.
SCALAR: st.SearchStrategy[object] = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(),
)


def nested(inner: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values in an array or an object.

    Returns:
        The strategy one level deeper.

    """
    arrays: st.SearchStrategy[object] = st.lists(inner, max_size=3)
    objects: st.SearchStrategy[object] = st.dictionaries(
        st.text(max_size=6), inner, max_size=3
    )
    return arrays | objects


JSON: st.SearchStrategy[object] = st.recursive(SCALAR, nested, max_leaves=12)
SUBJECT: st.SearchStrategy[object] = st.just("build-subject")
ENTRY: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"name": JSON, "type": SUBJECT | JSON}
)
# A manifest whose entries are anything.
ENTRIES: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"entries": SCALAR | JSON}
)
# Entries that are not a list.
ENTRIES_TRUE: dict[str, object] = {"entries": True}
ENTRIES_OBJECT: dict[str, object] = {"entries": {"a": 1}}


def model(first: object) -> bool:
    """Say whether `jq -r '.entries[0].name // empty'` prints anything.

    Returns:
        True when it prints the first entry's name.

    """
    if not decoded.is_object(first):
        return False
    name = first.get("name")
    if name is None or name is False:
        return False
    return bool(name if isinstance(name, str) else json.dumps(name))


def read(doc: object) -> bool:
    """Read one manifest's typing.

    Returns:
        The answer.

    """
    return resolve.types_its_entries(doc)


# V: the first entry decides; the rest, in any order, do not.
@given(ENTRY | JSON, st.lists(ENTRY | JSON, max_size=4), st.randoms())
def test_the_rest_never_moves_it(
    first: object, rest: list[object], shuffle: random.Random
) -> None:
    """Same first entry, any tail in any order: the same answer."""
    alone = read({"entries": [first]})
    assert alone == model(first)
    shuffle.shuffle(rest)
    assert read({"entries": [first, *rest]}) == alone


# R: answered or refused by name on anything.
@given(ENTRIES | JSON)
@example(ENTRIES_TRUE)
@example(ENTRIES_OBJECT)
def test_any_json(doc: object) -> None:
    """Any JSON document: an answer, or the step's own refusal."""
    try:
        typed = resolve.types_its_entries(doc)
    except findings.RefusedError as refused:
        said = str(refused)
    else:
        assert isinstance(typed, bool)
        return
    assert said.startswith(f"{resolve.MANIFEST} is not "), said


@given(st.binary())
def test_any_bytes(manifest: bytes) -> None:
    """Any bytes: a document, or the refusal naming the file."""
    try:
        support.from_file(resolve.document, manifest)
    except findings.RefusedError as refused:
        named = refused.subject
    else:
        return
    assert Path(named).name == "document"
