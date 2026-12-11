"""The canon's own tree against lint:licence's text check (#1589).

The canon's REUSE.toml names licences other than its own (the fixtures
copied from edtf, `MIT OR Apache-2.0`), so its LICENSES/ holds their
texts, and dropping either is red. Read from the canon's tracked tree;
the command's rows are tests/unit/test_licence_texts.py's.
"""

from belt import licence_texts as lt
from tests.repo import support as repo_support


def test_the_canons_own_tree_is_green() -> None:
    """The canon's REUSE.toml against the canon's LICENSES/."""
    tracked = ["REUSE.toml"] + [
        f"LICENSES/{path.name}" for path in (repo_support.CANON / "LICENSES").iterdir()
    ]
    assert lt.missing(repo_support.CANON, tracked) == []
    # The relabel is what makes this row mean something: the canon
    # names licences other than its own, and drops either text red.
    for name in ("MIT", "Apache-2.0"):
        without = [p for p in tracked if p != f"LICENSES/{name}.txt"]
        assert lt.missing(repo_support.CANON, without) == [
            f"REUSE.toml names {name}, and LICENSES/{name}.txt is not tracked"
        ]
