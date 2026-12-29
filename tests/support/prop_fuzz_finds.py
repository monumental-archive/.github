"""The inputs a fuzz search finds, drawn as the lines each covers (#3664).

A find here is a file that holds the numbers of the lines it covers, so a
stand-in measures a corpus by reading it (`covered`), and `one_at_a_time`
says which finds the search is to keep (#1897): each judged alone, in
order, over those kept before it. The rule's own property, Go's search
and Rust's each draw from it. The two searches draw a `CORPUS` for what a
run finds and one for what an unmerged proposal added: `kept` judges both
in the order the search does, and `git` answers for the proposal, every
other question being real git's.

What the reference promises, held here: on an exact figure what it keeps
covers every line all the finds together do, and no kept find adds none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from tests.support.answering import Answer, started

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from tests.support.answering import Call

# Few enough lines that finds overlap, enough that a rounded figure
# moves more than once.
COVERS: st.SearchStrategy[set[int]] = st.sets(st.integers(0, 29), max_size=4)
FINDS: st.SearchStrategy[list[set[int]]] = st.lists(COVERS, max_size=40)
type Corpus = dict[str, set[int]]
# A target's one tracked input, and files by name: a find or a proposed
# input may have the tracked one's name, or each other's.
SEED = "n0"
CORPUS: st.SearchStrategy[Corpus] = st.dictionaries(
    st.sampled_from([SEED, "n1", "n2", "n3", "n4"]), COVERS
)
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


def kept(
    seed: set[int], old: Corpus, finds: Corpus, linked: int, printed: str
) -> Corpus:
    """Judge what a proposal held and then a run's finds, each in name order.

    `seed` is what the tracked input covers. A file named as one the
    corpus holds is that input.

    Returns:
        Each input kept.

    """
    turns = {name: old[name] for name in sorted(old) if name != SEED}
    new = sorted(finds.keys() - old.keys() - {SEED})
    turns |= {name: finds[name] for name in new}
    names = one_at_a_time(turns.items(), linked, printed, seed)
    return {name: turns[name] for name in names}


def git(call: Call, proposals: Mapping[str, Corpus]) -> Answer:
    """Answer git about origin/fuzz-corpus, which holds each target's proposal.

    `proposals` is by the target's name, the last part of its corpus
    directory. A question about anything else is asked of git.

    Returns:
        The answer.

    """
    match call.argv[1:]:
        case ["show-ref", *_]:
            return Answer(status=0 if any(proposals.values()) else 2)
        case ["diff-tree", *_, directory]:
            target = Path(directory).name
            fields = (
                f":000000 100644 0 {target}/{name} A\0{directory}{name}\0"
                for name in sorted(proposals[target])
            )
            return Answer(out="".join(fields).encode())
        case ["cat-file", "blob", oid]:
            target, _, name = oid.partition("/")
            return Answer(out=content(proposals[target][name]))
        case _:
            return started(call)


@given(FINDS, COVERS)
def test_what_is_kept_covers_what_all_of_them_do(
    finds: list[set[int]], corpus: set[int]
) -> None:
    """Nothing a find covers is lost, and none is kept that adds nothing."""
    named = {str(at): lines for at, lines in enumerate(finds)}
    names = one_at_a_time(named.items(), 30, RUST, corpus)
    held = set(corpus)
    for name in names:
        assert named[name] - held
        held |= named[name]
    assert held == corpus.union(*finds)
