"""propose_fuzz_corpus.py's reading of an old proposal, on trees nobody wrote.

The properties of `test_propose_fuzz_corpus.py`'s fixed rows (#3257),
over generated paths and generated runs. An old proposal's branch can
hold anything a person pushed, and its paths become files on the runner
and entries of a commit:

- Containment (V): a path the rule accepts, joined to a directory, names
  a file inside it, at a corpus path of a target; and the refusal of any
  other path is said, never raised.
- Conservation (P): every file of an old proposal is carried with its own
  blob id, or dropped, or its target's to have judged again, and one of
  them alone.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import posixpath

from hypothesis import example, given
from hypothesis import strategies as st

from belt import fuzz_search
from belt.release import propose_fuzz_corpus

# Segments the shapes are made of, those a path must never hold, and any
# text at all.
SEGMENTS: st.SearchStrategy[str] = (
    st.sampled_from(["fuzz", "corpus", "testdata", "FuzzX", "t", "a-1", "", ".", ".."])
    | st.text()
)
PATHS: st.SearchStrategy[str] = st.lists(SEGMENTS, max_size=7).map("/".join)
SHAPED: st.SearchStrategy[str] = st.builds(
    "{}/{}".format,
    st.sampled_from(["fuzz/corpus/t", "fuzz/corpus", "a/testdata/fuzz/FuzzX"]),
    SEGMENTS,
)

# Few enough directories and names that files share one, and a target
# reported, silent or gone each comes up.
DIRECTORIES: st.SearchStrategy[str] = st.sampled_from(["a", "b", "c", "d"])
NAMES: st.SearchStrategy[str] = st.builds(
    "{}{}".format, st.sampled_from(["", *fuzz_search.CRASHES]), st.integers(0, 9)
)
OLD: st.SearchStrategy[dict[str, str]] = st.dictionaries(
    st.builds("{}/{}".format, DIRECTORIES, NAMES), st.text("0123456789abcdef")
)


@given(PATHS | SHAPED)
@example("fuzz/corpus/t/..")
@example("fuzz/corpus/t/a\n")
@example("/fuzz/corpus/t/a")
def test_an_accepted_path_stays_inside_a_corpus_directory(path: str) -> None:
    """Accepted: normal, relative, and one name under a corpus directory."""
    if propose_fuzz_corpus.corpus_path_refusal(path):
        return
    assert posixpath.normpath(path) == path
    assert not posixpath.isabs(path)
    directory, name = posixpath.split(path)
    assert name
    parent = posixpath.dirname(directory)
    assert parent == "fuzz/corpus" or f"/{parent}".endswith("/testdata/fuzz")


@given(OLD, st.sets(DIRECTORIES), st.sets(DIRECTORIES))
def test_every_old_file_has_one_end(
    old: dict[str, str], tracked: set[str], reported: set[str]
) -> None:
    """Carried whole, dropped by name, or left to the search that judged it."""
    targets = {d: propose_fuzz_corpus.Target(d, f"fuzz-{d}") for d in tracked}
    legs = {f"fuzz-{directory}" for directory in reported}
    ends = propose_fuzz_corpus.ends(old, targets, legs)
    judged = {
        path
        for path in old
        if path[0] in tracked & reported
        and not path[2:].startswith(fuzz_search.CRASHES)
    }
    assert sorted([*ends.carried, *ends.dropped, *judged]) == sorted(old)
    assert ends.carried.items() <= old.items()
    assert {path[0] for path in ends.dropped}.isdisjoint(tracked)
    assert {target.name for target in ends.silent} == {
        path[0] for path in old if path[0] in tracked - reported
    }
