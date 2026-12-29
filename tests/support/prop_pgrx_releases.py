"""A pgrx extension's published releases: its graph, and the forge's listing (#3656).

The one generator of what the pgrx release path reads about the past, for
every property that needs it. `EDGES` draws an upgrade graph and
`scripts` spells it as the `sql/` directory's file names; `rows` draws the
forge's listing of the tarballs its releases carry, `history` draws the
two together, and `Forge` answers `gh` from a listing. `model` answers
the predecessor from its definition, independently of the code.

The versions are a small pool, so graphs and listings meet, and 1.0.10
beside 1.0.2 is the order a string sort gets wrong.

What the generator promises, held here:

- T: a drawn listing is one gh can print: the helper reads back each row
  as drawn.
- T: a drawn graph is one a `sql/` directory can hold: the helper reads
  back every version drawn, and no stranger's.
- T: a history drawn together can have a predecessor, and can have none.

Run by `test:python-properties` under the belt's Hypothesis profile.
"""

import itertools
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import find, given
from hypothesis import strategies as st

from belt.release.pgrx import previous_release as previous
from tests.support.answering import Answer, Call

if TYPE_CHECKING:
    from collections.abc import Callable

VERSION = st.sampled_from(["0.2.0", "1.0.2", "1.0.10", "1.2.3", "1.3.0", "10.0.0"])
NAME = st.sampled_from(["demo", "demo_ext"])
TAG = st.one_of(
    VERSION.map("v{}".format),
    st.from_regex(r"[a-z-]{1,8}v[0-9.]{1,6}", fullmatch=True),
)
EDGES = st.lists(st.tuples(VERSION, VERSION), max_size=5)
# A major the base-image mapping never carried, and three it does.
MAJORS = ("9", "16", "17", "18")
ARCHES = ("amd64", "arm64")
CELLS = [f"pg{pg}-linux-{arch}" for pg, arch in itertools.product(MAJORS, ARCHES)]

Rows = list[tuple[str, str]]


def unserved(_: str) -> bytes | int:
    """Fail a download, for a property that asks for none.

    Returns:
        gh's own 1.

    """
    return 1


@dataclass(frozen=True)
class Forge:
    """What `gh` answers over one listing.

    `listed` is the status its listing ends with. `serve` gives an asset's
    bytes, or the status its download fails with; an asset the release
    does not carry fails with gh's own 1.
    """

    listing: Rows
    serve: Callable[[str], bytes | int] = unserved
    listed: int = 0

    def answer(self, call: Call) -> Answer:
        """Answer one `gh`, a download by writing its file.

        Returns:
            The status, and the listing's lines where that was asked.

        """
        match call.argv:
            case ["gh", "api", *_]:
                lines = "".join(f"{tag}\t{asset}\n" for tag, asset in self.listing)
                return Answer(self.listed, b"" if self.listed else lines.encode())
            case ["gh", "release", "download", tag, *_]:
                asset = call.after("--pattern")
                served = self.serve(asset) if (tag, asset) in self.listing else 1
                if isinstance(served, int):
                    return Answer(served)
                Path(call.after("--output")).write_bytes(served)
                return Answer()
            case _:
                pytest.fail(f"gh is asked something else: {call.argv}")


def released(
    name: str, versions: st.SearchStrategy[str] = VERSION
) -> st.SearchStrategy[Rows]:
    """Draw one release: some cells of one version, this extension's or another's.

    Returns:
        The strategy of `(tag, asset)` per asset, the noise every
        release carries after its tarballs.

    """

    def assets(
        tag: str, extension: str, version: str, cells: list[str], noise: list[str]
    ) -> Rows:
        tarballs = [f"{extension}-{version}-{cell}.tar.gz" for cell in cells]
        return [(tag, asset) for asset in (*tarballs, *noise)]

    return st.builds(
        assets,
        TAG,
        st.sampled_from([name, name, "other"]),
        versions,
        st.just(CELLS) | st.lists(st.sampled_from(CELLS), unique=True),
        st.lists(st.sampled_from(["checksums.txt", f"{name}.cdx.json"]), unique=True),
    )


def rows(name: str) -> st.SearchStrategy[Rows]:
    """Draw a listing: this extension's tarballs, another's, and noise.

    Returns:
        The strategy of `(tag, asset)` per asset, in listing order.

    """
    return st.lists(released(name), max_size=6).map(
        lambda drawn: [row for release in drawn for row in release]
    )


def history(name: str) -> st.SearchStrategy[tuple[list[tuple[str, str]], Rows]]:
    """Draw a graph, and a listing that mostly carries what it upgrades to.

    Drawn apart, a graph and a listing seldom meet, and a property over a
    whole run then derives nothing.

    Returns:
        The strategy of the graph's edges and the listing's rows.

    """

    def published(
        edges: list[tuple[str, str]],
    ) -> st.SearchStrategy[tuple[list[tuple[str, str]], Rows]]:
        targets = st.sampled_from([to for _, to in edges]) if edges else VERSION
        carried = st.lists(released(name, targets), min_size=1, max_size=4)
        listing = carried.map(lambda drawn: [row for one in drawn for row in one])
        return st.tuples(st.just(edges), listing | rows(name))

    return EDGES.flatmap(published)


def numeric(version: str) -> list[int]:
    """Order a version of the pool by its parts.

    Returns:
        Them, as integers.

    """
    return [int(part) for part in version.split(".")]


def model(
    listing: Rows, edges: list[tuple[str, str]], name: str, version: str
) -> tuple[str, str] | None:
    """Answer the predecessor from its definition, independently.

    Returns:
        `(version, tag)`, or None.

    """
    carried: dict[str, str] = {}
    for tag, asset in listing:
        for _, to in edges:
            if asset.startswith(f"{name}-{to}-pg"):
                carried.setdefault(to, tag)
    lower = {v: t for v, t in carried.items() if numeric(v) < numeric(version)}
    if not lower:
        return None
    newest = max(lower, key=numeric)
    return newest, lower[newest]


def scripts(name: str, edges: list[tuple[str, str]]) -> list[str]:
    """Name the graph's scripts, beside a README and a stranger's.

    Returns:
        The `sql/` directory's file names.

    """
    edge = [f"{name}--{frm}--{to}.sql" for frm, to in edges]
    return ["README.md", "other--0.2.0--10.0.0.sql", *edge]


# T: what the forge prints of a drawn listing is that listing.
@given(NAME.flatmap(rows))
def test_a_drawn_listing_is_read_back(listing: Rows) -> None:
    """Each row, in order, through the stand-in forge the properties ask."""
    printed = Forge(listing).answer(Call(["gh", "api"], {}, None)).out
    assert previous.parse_listing(printed.decode()) == listing


# T: a history drawn together can have a predecessor, and can have none.
@pytest.mark.parametrize("found", [True, False], ids=["one", "none"])
def test_a_history_reaches_both_answers(*, found: bool) -> None:
    """For a version above every other, so a whole run derives."""

    def reached(drawn: tuple[list[tuple[str, str]], Rows]) -> bool:
        edges, listing = drawn
        prev = model(listing, edges, "demo", "11.0.0")
        return bool(edges) and (prev is not None) == found

    assert reached(find(history("demo"), reached))


# T: the graph's scripts name the drawn versions, newest first.
@given(NAME, EDGES)
def test_a_drawn_graph_is_read_back(name: str, edges: list[tuple[str, str]]) -> None:
    """The versions upgraded to, and every version named, each once."""
    named = {version for edge in edges for version in edge}
    assert previous.graph_of(scripts(name, edges), name) == previous.Graph(
        sorted({to for _, to in edges}, key=numeric, reverse=True),
        sorted(named, key=numeric, reverse=True),
    )
