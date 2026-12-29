"""What `mise ls <tool> --json` prints, drawn (#3567).

One generator for every property whose code reads mise's listing of a
tool's versions: `listings` over a strategy of versions. An entry is any
mix of active and installed, as mise reports a version pinned and not
installed, or installed by hand and pinned by nothing.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path
from typing import TypedDict

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, msrv_plan, pgrx_postgres


class Entry(TypedDict):
    """One version of the tool, as mise prints it."""

    version: str
    active: bool
    installed: bool
    install_path: str


def listings(
    versions: st.SearchStrategy[str], *, max_size: int = 6
) -> st.SearchStrategy[list[Entry]]:
    """Draw a listing of these versions.

    Returns:
        The strategy; an install path is empty where mise names none.

    """
    entry = st.builds(
        Entry,
        version=versions,
        active=st.booleans(),
        installed=st.booleans(),
        install_path=st.sampled_from(["", "/mise/installs/tool/1", "/sp ace/2"]),
    )
    return st.lists(entry, max_size=max_size)


def pinned(listing: list[Entry], *, installed: bool = True) -> list[Entry]:
    """Take the entries a repository's config pins, installed or not.

    Returns:
        The active entries that are installed, or those that are not.

    """
    return [e for e in listing if e["active"] and e["installed"] is installed]


@given(listings(st.text(max_size=8)))
def test_a_listing_is_what_both_readers_read(listing: list[Entry]) -> None:
    """Each entry is read as it was drawn, by either of the belt's readers."""
    printed = decoded.load_json(json.dumps(listing).encode())
    want = [(e["version"], e["active"], e["installed"]) for e in listing]
    postgres = pgrx_postgres.entries(printed)
    rust = msrv_plan.toolchains(printed)
    assert [(e.version, e.active, e.installed) for e in postgres] == want
    assert [(e.version, e.active, e.installed) for e in rust] == want
    paths = [Path(e["install_path"]) if e["install_path"] else None for e in listing]
    assert [e.install_path for e in postgres] == paths
