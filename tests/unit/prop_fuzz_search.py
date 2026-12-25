"""fuzz_search.py's selection, on finds nobody wrote down.

The property of `test_fuzz_search.py`'s fixed rows (#3168), over
generated finds, each the lines it covers, on a figure printed exactly
as Rust's is and rounded as Go's is:

- Invariance (V): the finds `select` keeps, in the order it keeps
  them, are those the rule keeps when it measures each find alone,
  in name order, over the ones kept before it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import fuzz_search

# Few enough lines that finds overlap, enough that a rounded figure
# moves more than once.
FINDS: st.SearchStrategy[list[set[int]]] = st.lists(
    st.sets(st.integers(0, 29), max_size=4), max_size=40
)
# The lines the target links, and the format its figure is printed in:
# Rust's is exact, Go's is rounded to a tenth of a percent.
LINKED: st.SearchStrategy[int] = st.sampled_from([30, 900, 2000, 7000])
PRINTED: st.SearchStrategy[str] = st.sampled_from([".16g", ".1f"])


def one_at_a_time(finds: list[set[int]], linked: int, printed: str) -> list[str]:
    """Judge each find alone, over those kept before it: the reference.

    Returns:
        The kept finds' names.

    """
    covered: set[int] = set()
    kept: list[str] = []
    for i, lines in enumerate(finds):
        before = format(len(covered) * 100 / linked, printed)
        after = format(len(covered | lines) * 100 / linked, printed)
        if float(after) > float(before):
            covered |= lines
            kept.append(f"{i:02}")
    return kept


@given(FINDS, LINKED, PRINTED)
@example([{0}, {0}, {1}, {0, 1}, {2}], 30, ".16g")
@example([set(), set(), set(), {1}, {2}, {3}, {4}], 7000, ".1f")
def test_groups_keep_what_one_at_a_time_keeps(
    finds: list[set[int]], linked: int, printed: str
) -> None:
    """The kept names are the reference's, in its order."""
    kept: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        corpus = Path(scratch) / "corpus"
        candidates: list[Path] = []
        for i, lines in enumerate(finds):
            candidates.append(Path(scratch) / f"{i:02}")
            candidates[-1].write_text(" ".join(map(str, lines)))

        def measure() -> str:
            files = [f.read_text().split() for f in corpus.iterdir()]
            covered = len({line for lines in files for line in lines})
            return format(covered * 100 / linked, printed)

        fuzz_search.select(
            "fuzz-x", corpus, measure, lambda f: kept.append(f.name), candidates
        )
    assert kept == one_at_a_time(finds, linked, printed)
