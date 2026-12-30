"""deny_skips.py's variants, one for each `skip-tree` of a config (#1555, #3861).

A variant is the config with that one entry gone and nothing else, so the
check run on it says whether the entry does anything. No `skip` is read:
cargo-deny says itself that one is dead, which tests/repo/test_deny_lint.py's
rows hold.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import deny_skips as ds

if TYPE_CHECKING:
    from pathlib import Path

TWO_VERSIONS = """\
[[bans.skip]]
crate = "syn@2"

[[bans.skip-tree]]
crate = "windows-sys@0.48"
reason = "a"

[[bans.skip-tree]]
crate = "windows-sys@0.52"
depth = 2

[bans]
wildcards = "deny"

[graph]
all-features = true
"""


def variants(tmp_path: Path, text: str) -> list[tuple[str, dict[str, object]]]:
    """Write a config and its variants, and read them.

    Returns:
        Each crate with its variant's document.

    """
    config = tmp_path / "deny.toml"
    config.write_text(text)
    return [
        (crate, decoded.toml_file(path))
        for crate, path in ds.variants(config, tmp_path)
    ]


def test_each_variant_is_the_config_without_its_own_entry(tmp_path: Path) -> None:
    """Two versions of one crate are two entries, each tested on its own."""
    bans = {"wildcards": "deny", "skip": [{"crate": "syn@2"}]}
    graph = {"all-features": True}
    first = {"crate": "windows-sys@0.48", "reason": "a"}
    second = {"crate": "windows-sys@0.52", "depth": 2}
    assert variants(tmp_path, TWO_VERSIONS) == [
        ("windows-sys@0.48", {"bans": bans | {"skip-tree": [second]}, "graph": graph}),
        ("windows-sys@0.52", {"bans": bans | {"skip-tree": [first]}, "graph": graph}),
    ]


@pytest.mark.parametrize("reason", ["\x07", "\x7f", 'a "b" \\ c\n', "é 𝄞"])
def test_any_text_is_written_as_it_was_read(reason: str) -> None:
    """A character TOML refuses raw is escaped, and one past the BMP is whole."""
    document: dict[str, object] = {"bans": {"skip": [{"reason": reason}]}}
    assert decoded.load_toml(ds.written(document).encode()) == document


@pytest.mark.parametrize(
    "text", ["", '[[bans.skip]]\ncrate = "a"\n[bans]\nwildcards = "deny"\n']
)
def test_no_skip_tree_writes_no_variant(tmp_path: Path, text: str) -> None:
    """No `[bans]` at all, or a `skip` alone: nothing to test."""
    assert variants(tmp_path, text) == []
    assert [path.name for path in tmp_path.iterdir()] == ["deny.toml"]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("bans = 1\n", "bans is not an object"),
        ("[bans]\nskip-tree = {}\n", "bans.skip-tree is not a list"),
        ('[bans]\nskip-tree = ["a"]\n', "bans.skip-tree is not an object"),
        (
            '[[bans.skip-tree]]\nname = "a"\n',
            "bans.skip-tree.crate is not a string",
        ),
    ],
)
def test_an_entry_that_cannot_be_tested_is_refused(
    tmp_path: Path, text: str, said: str
) -> None:
    """One this cannot name is one nothing checks, so none is passed over."""
    with pytest.raises(decoded.UndecodableError) as refused:
        variants(tmp_path, text)
    assert str(refused.value) == said
