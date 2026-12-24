"""The weekly TypeScript deal, on listings nobody wrote (#3121).

The properties of `test_mutants_typescript.py`'s recorded listing, over
generated files of nested nodes, some of them excluded at their site:

- Conservation (V): the shards of any `n` are together dealt every
  mutant, and each once.
- Safety (V): the plugin ignores a node that holds none of a shard's own
  live mutants. So a node a shard's run reaches, one inside a range of
  its own that holds such a mutant, has at its own place no live mutant
  of another shard's.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import itertools

from hypothesis import given
from hypothesis import strategies as st

from belt import mutants_typescript as mt
from belt.stryker_discover import Listing, Mutant

# A node, in the order source opens them: how many nodes it is inside, the
# reasons of its mutants (none where nothing changes it), and whether it
# starts a line.
type Node = tuple[int, list[str | None], bool]
NODES: st.SearchStrategy[list[Node]] = st.lists(
    st.tuples(
        st.integers(0, 3),
        st.lists(st.sampled_from([None, None, "why"]), max_size=2),
        st.booleans(),
    ),
    max_size=10,
)


def laid_out(path: str, nodes: list[Node]) -> Listing:
    """Lay nodes out as source, one bracket a column.

    Returns:
        Each mutant and its reason. A node inside more nodes than are open
        is inside them all.

    """
    listing: Listing = {}
    opened: list[tuple[int, int, list[str | None]]] = []
    line, column = 1, 1
    for depth, reasons, breaks in [*nodes, (0, [], False)]:
        while len(opened) > depth:
            column += 1
            start_line, start, inside = opened.pop()
            listing |= {
                Mutant(
                    *(path, start_line, start, line, column),
                    *("ObjectLiteral", str(index)),
                ): reason
                for index, reason in enumerate(inside)
            }
        line, column = (line + 1, 1) if breaks else (line, column + 1)
        opened.append((line, column, reasons))
    return listing


LISTINGS = st.builds(
    lambda first, second: laid_out("a.ts", first) | laid_out("b.ts", second),
    *(NODES, NODES),
)


@given(LISTINGS, st.integers(1, 6))
def test_every_mutant_is_one_shards(listing: Listing, n: int) -> None:
    """The pieces' mutants are the listing's, so round robin deals each once."""
    pieces = mt.pieces(listing)
    dealt = [m for k in range(n) for piece in pieces[k::n] for m in piece.mutants]
    assert sorted(dealt) == sorted(listing)


@given(LISTINGS, st.integers(1, 6))
def test_no_shard_runs_a_mutant_not_its_own(listing: Listing, n: int) -> None:
    """What the ranges and the plugin leave of the listing is the shard's own."""
    pieces = mt.pieces(listing)
    live = {mutant for mutant, reason in listing.items() if reason is None}
    for k in range(n):
        mine = pieces[k::n]
        own = {m for piece in mine for m in piece.mutants} & live
        run = {
            mutant
            for mutant, piece in itertools.product(live, mine)
            if mt.place(mutant).within(piece.place)
            and any(mt.place(m).within(mt.place(mutant)) for m in own)
        }
        assert run == own
