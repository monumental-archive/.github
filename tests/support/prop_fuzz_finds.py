"""The inputs a fuzz search finds, drawn as the lines each covers (#3664).

A find here is a file that holds the numbers of the lines it covers, so a
stand-in measures a corpus by reading it (`covered`), and `one_at_a_time`
says which finds the search is to keep (#1897): each judged alone, in
order, over those kept before it. The rule's own property, Go's search
and Rust's each draw from it.

What the reference promises, held here: on an exact figure what it keeps
covers every line all the finds together do, and no kept find adds none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from pathlib import Path

# Few enough lines that finds overlap, enough that a rounded figure
# moves more than once.
COVERS: st.SearchStrategy[set[int]] = st.sets(st.integers(0, 29), max_size=4)
FINDS: st.SearchStrategy[list[set[int]]] = st.lists(COVERS, max_size=40)
# How each language's figure is printed: Rust's is exact, Go's is rounded
# to a tenth of a percent.
RUST = ".16g"
GO = ".1f"


def content(lines: Collection[int]) -> bytes:
    """Write a find: the numbers of the lines it covers.

    Returns:
        The file's bytes.

    """
    return " ".join(map(str, sorted(lines))).encode()


def covered(files: Iterable[Path]) -> set[int]:
    """Read the lines a corpus covers.

    Returns:
        The lines of every file together.

    """
    return {int(line) for file in files for line in file.read_text().split()}


def one_at_a_time(
    finds: Iterable[tuple[str, set[int]]],
    linked: int,
    printed: str,
    corpus: Collection[int] = (),
) -> list[str]:
    """Judge each find alone, over the corpus and those kept before it.

    `linked` is how many lines the target links, `printed` the format its
    figure is printed in.

    Returns:
        The kept finds' names.

    """
    held = set(corpus)
    kept: list[str] = []
    for name, lines in finds:
        before = format(len(held) * 100 / linked, printed)
        after = format(len(held | lines) * 100 / linked, printed)
        if float(after) > float(before):
            held |= lines
            kept.append(name)
    return kept


@given(FINDS, COVERS)
def test_what_is_kept_covers_what_all_of_them_do(
    finds: list[set[int]], corpus: set[int]
) -> None:
    """Nothing a find covers is lost, and none is kept that adds nothing."""
    named = {str(at): lines for at, lines in enumerate(finds)}
    kept = one_at_a_time(named.items(), 30, RUST, corpus)
    held = set(corpus)
    for name in kept:
        assert named[name] - held
        held |= named[name]
    assert held == corpus.union(*finds)
