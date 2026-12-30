"""deny_skips.py's variants, on configs nobody wrote down (#1555, #3861).

The properties of `test_deny_skips.py`'s fixed rows, over generated
`[[bans.skip-tree]]` entries:

- Round trip (T): each entry's variant reads back as the same config with
  exactly that one entry gone. Names that share a prefix (`foo`,
  `foo-bar`) never take each other's entry, one written twice is two
  entries, each variant losing its own, and a `[[bans.skip]]` of the crate
  stays in every one.
- Refusal (R): any other config is answered with its variants or refused by
  name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt import deny_skips as ds
from tests.support import prop_toml
from tests.support.outcome import outcome

type Table = dict[str, object]
CRATE = st.from_regex(r"(foo|foo-bar|w)(@[0-9]\.[0-9]{1,2})?", fullmatch=True)
ENTRY: st.SearchStrategy[Table] = st.fixed_dictionaries(
    {"crate": CRATE},
    optional={"reason": st.text(max_size=8), "depth": st.integers(0, 9)},
)


def variants(content: bytes) -> list[tuple[str, Table]]:
    """Write a config and its variants, and read them.

    Returns:
        Each crate with its variant's document.

    """
    with tempfile.TemporaryDirectory() as scratch:
        config = Path(scratch, "deny.toml")
        config.write_bytes(content)
        return [
            (crate, decoded.toml_file(path))
            for crate, path in ds.variants(config, Path(scratch))
        ]


@given(st.lists(ENTRY, min_size=1, max_size=4), st.lists(ENTRY, max_size=2))
def test_each_variant_loses_exactly_its_entry(
    trees: list[Table], skips: list[Table]
) -> None:
    """In the config's order, each crate as its entry writes it."""
    bans: Table = {"wildcards": "deny", "skip": skips}
    document: Table = {"bans": bans | {"skip-tree": trees}, "graph": {}}
    assert variants(prop_toml.written(document).encode()) == [
        (
            entry["crate"],
            document
            | {"bans": bans | {"skip-tree": trees[:index] + trees[index + 1 :]}},
        )
        for index, entry in enumerate(trees)
    ]


@given(
    st.binary()
    | st.dictionaries(
        st.just("bans"),
        prop_toml.VALUE | st.dictionaries(st.just(ds.KEY), prop_toml.VALUE),
    ).map(lambda document: prop_toml.written(document).encode())
)
@example(b"\xff")
@example(b"bans = 1")
@example(b"[bans]\nskip-tree = [1]")
def test_any_config_is_read_or_refused(content: bytes) -> None:
    """One that is not a list of tables that name a crate has no variant."""
    found = outcome(lambda: variants(content))
    assert isinstance(found, findings.RefusedError) or found == []
