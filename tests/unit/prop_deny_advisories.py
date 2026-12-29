"""deny_advisories.py's refusals, on deny.toml files nobody wrote down.

The properties of `test_deny_advisories.py`'s fixed rows (.github#3659),
over generated `[advisories]` tables:

- Invariance (V): the advisories refused are exactly the bare strings of
  `ignore` and the `id` of each table, in the file's order, whatever else
  the table and the document hold.
- Refusal (R): any TOML document, any bytes and a file that is gone are
  answered with refusals alone, one naming the file where it did not read.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import deny_advisories, findings
from tests.support import prop_toml
from tests.support import shared as support

ADVISORY = st.from_regex(r"RUSTSEC-20[0-9]{2}-[0-9]{4}", fullmatch=True) | st.text()
# Each entry as written, and the advisory it names, None for none.
ENTRY: st.SearchStrategy[tuple[object, str | None]] = st.one_of(
    ADVISORY.map(lambda name: (name, name)),
    st.tuples(ADVISORY, st.text()).map(
        lambda drawn: ({"id": drawn[0], "reason": drawn[1]}, drawn[0])
    ),
    st.text().map(lambda crate: ({"crate": crate}, None)),
    st.integers().map(lambda number: (number, None)),
    st.integers().map(lambda number: ({"id": number}, None)),
)


# Where a refusal's words name the file it read, wherever that was.
IGNORED = "an advisory ignore in deny.toml"


def refusals(path: Path) -> list[findings.RefusedError]:
    """Judge a file, and call it deny.toml in every refusal.

    Returns:
        The refusals, in order.

    """
    return [
        findings.RefusedError(
            str(refused).replace(str(path), "deny.toml"),
            subject=refused.subject.replace(str(path), "deny.toml"),
        )
        for refused in deny_advisories.refusals(str(path))
    ]


@given(st.lists(ENTRY, max_size=6), prop_toml.document())
def test_each_advisory_is_refused_once_in_order(
    entries: list[tuple[object, str | None]], rest: dict[str, object]
) -> None:
    """A table with no `id`, or one that is no string, names none."""
    ignored = [written for written, _ in entries]
    document = {**rest, "advisories": {"yanked": "deny", "ignore": ignored}}
    text = prop_toml.written(document)
    found = support.from_file(refusals, text.encode())
    named = [name for _, name in entries if name is not None]
    assert [refused.subject for refused in found] == named
    assert {str(refused) for refused in found} <= {IGNORED}


@given(
    st.none()
    | st.binary()
    | st.dictionaries(
        st.sampled_from(["advisories", "bans"]),
        prop_toml.VALUE | st.dictionaries(st.just("ignore"), prop_toml.VALUE),
    ).map(lambda document: prop_toml.written(document).encode())
)
@example(None)
@example(b"\xff")
def test_any_file_is_judged(content: bytes | None) -> None:
    """Refusals and nothing else, one alone where the file does not read."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "file")
        if content is not None:
            path.write_bytes(content)
        found = refusals(path)
    unread = [refused for refused in found if str(refused) != IGNORED]
    assert unread in ([], found)
    assert [refused.subject for refused in unread] == ["deny.toml"] * len(unread)
    assert len(unread) <= 1
    assert unread or content is not None
