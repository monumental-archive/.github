"""deny_config.py, on a repository's file nobody wrote down (#3861).

The properties of `test_deny_config.py`'s fixed rows:

- Round trip (T): lists of any entries compose to a document that decodes,
  the file's bytes at its top, each list read back as written and every key
  of the policy kept.
- Refusal (R): a file with any other key is refused, each such key named
  once; any other bytes are answered with a config that holds the policy, or
  with refusals on the file.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, deny_config, tracked
from tests.support import prop_toml
from tests.support.outcome import words

BUILT = ["x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc"]
type Table = dict[str, object]
ENTRY = st.dictionaries(st.text(max_size=6), prop_toml.VALUE, max_size=3)
LISTED = st.dictionaries(
    st.sampled_from(deny_config.LISTS), st.lists(ENTRY, min_size=1, max_size=3)
)


def lists(drawn: dict[str, list[Table]]) -> str:
    """Write each entry as a table of an array, as the file holds it.

    Returns:
        The TOML text.

    """
    return "".join(
        f"[[{name}]]\n{prop_toml.written(entry)}"
        for name, entries in drawn.items()
        for entry in entries
    )


def under(document: Table, name: str) -> object:
    """Look a dotted name up.

    Returns:
        What the document holds there, None where it holds nothing.

    """
    found: object = document
    for key in name.split("."):
        found = decoded.as_object(found, name).get(key, {})
    return found or None


def composed(content: bytes) -> bytes:
    """Compose the config of a workspace whose file holds this.

    Returns:
        The document.

    """
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as at:
        Path(scratch, "deny.toml").write_bytes(content)
        at.chdir(scratch)
        at.setattr(tracked, "has", lambda _path: True)
        return deny_config.repository("Cargo.toml", BUILT)


def policy_of(document: Table) -> Table:
    """Take the lists out of a composed document.

    Returns:
        What is left: the policy, its two lines filled.

    """
    kept: Table = {}
    for section, table in document.items():
        kept[section] = {
            key: (
                {
                    k: v
                    for k, v in value.items()
                    if k not in {"allow-build-scripts", "bypass"}
                }
                if key == "build" and decoded.is_object(value)
                else value
            )
            for key, value in decoded.as_object(table, section).items()
            if f"{section}.{key}" not in deny_config.LISTS
        }
    return kept


def policy() -> Table:
    """Read the policy as it is filled for BUILT, its lists taken out.

    Returns:
        Its document.

    """
    return policy_of(
        decoded.load_toml(deny_config.policy(BUILT, scripts=True).encode())
    )


@given(LISTED, st.sampled_from(["", "\n", "# why"]))
def test_any_lists_compose(drawn: dict[str, list[Table]], end: str) -> None:
    """`repr` tells `nan` and `True`; an end with no line break is ended."""
    source = (lists(drawn) + end).encode()
    document = composed(source)
    assert document.startswith(source + b"\n")
    whole = decoded.load_toml(document)
    assert policy_of(whole) == policy()
    for name in deny_config.LISTS:
        assert repr(under(whole, name)) == repr(drawn.get(name))
    build = decoded.as_object(decoded.as_object(whole["bans"], "")["build"], "")
    # With no key at all, cargo-deny lets every build script run.
    assert "allow-build-scripts" in build


@given(
    LISTED,
    st.lists(
        st.sampled_from(["", "bans.", "bans.build.", "licenses."]).flatmap(
            lambda above: st.from_regex(r"x[a-z]{0,4}", fullmatch=True).map(
                above.__add__
            )
        ),
        min_size=1,
        max_size=4,
        unique=True,
    ),
)
def test_any_other_key_is_named(drawn: dict[str, list[Table]], keys: list[str]) -> None:
    """Once each, whatever lists stand beside it."""
    foreign = "".join(f"[{key}]\n" for key in keys)
    said = words(lambda: composed((lists(drawn) + foreign).encode()))
    assert sorted(said) == sorted(
        f"{key} is the org's policy — a repository's deny.toml holds its lists"
        for key in keys
    )


@given(
    st.binary()
    | prop_toml.document("bans", "licenses").map(prop_toml.written).map(str.encode)
)
@example(b"[bans]\nskip = []\n")
@example(b"[bans.skip]\n")
def test_any_file_composes_or_is_refused(content: bytes) -> None:
    """No file weakens the policy, and none ends in a traceback."""
    documents: list[bytes] = []
    refused = words(lambda: documents.append(composed(content)))
    assert bool(refused) != bool(documents)
    for document in documents:
        assert policy_of(decoded.load_toml(document)) == policy()
