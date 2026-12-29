"""mutation_pragmas.py's pragma finder, on modules nobody wrote down.

The properties of `test_mutation_pragmas.py`'s fixed rows (#1548), over
generated modules:

- Invariance (V): a pragma is reported exactly when it is a comment,
  at the line it is written on; the same text inside a string, a
  triple-quoted string across lines included, never is.
- Invariance (V): `without` takes one pragma's comment off and leaves
  every line in its place: the module's other pragmas are found where they
  were, and the source is what it was but for that comment (#3660).
- Invariance (V): `main` names each pragma of a region's form and each with
  no reason, at its line, and nothing else, and is red where it names one.
- Refusal (R): `main` answers any file with 0, or 1 and the file
  named on stderr, and never raises, whatever bytes the file holds.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import decoded
from belt import mutation_pragmas as mp
from tests.support.ended import ended

PRAGMA = "# pragma: no mutate"
# One logical statement each, as (source lines, the offsets of the lines
# that carry a pragma COMMENT).
PIECES = [
    (["x = 1"], []),
    ([f"x = 1  {PRAGMA}"], [0]),
    ([f"x = 1  {PRAGMA} -- a reason"], [0]),
    ([PRAGMA], [0]),
    ([f"s = '{PRAGMA}'"], []),
    ([f's = "{PRAGMA}"  {PRAGMA}'], [0]),
    (['s = """', PRAGMA, '"""'], []),
    (['s = """', PRAGMA, f'"""  {PRAGMA}'], [2]),
    (["y = (", f"    1,  {PRAGMA}", ")"], [1]),
    (["# pragma: mutate"], []),
]


def written(path: Path, data: bytes) -> Path:
    """Write bytes to a file.

    Returns:
        The path.

    """
    path.write_bytes(data)
    return path


# A comment is a pragma; a string never is. The examples are two picks
# the shrinker once found.
@given(st.lists(st.sampled_from(range(len(PIECES))), max_size=8))
@example([6])
@example([7, 1])
def test_exactly_the_comment_lines(picks: list[int]) -> None:
    """Every pragma comment, at its line, and nothing else."""
    lines: list[str] = []
    expected: list[int] = []
    for pick in picks:
        body, marks = PIECES[pick]
        expected += [len(lines) + 1 + m for m in marks]
        lines += body
    with tempfile.TemporaryDirectory() as scratch:
        path = written(Path(scratch) / "m.py", ("\n".join(lines) + "\n").encode())
        found = mp.pragmas(path)
    found_lines = [line for line, _ in found]
    assert found_lines == expected, lines
    for _, text in found:
        assert text.startswith("#")


# A module whose lines end as drawn, read as the leg reads one: LF alone.
@given(
    st.lists(st.sampled_from(range(len(PIECES))), min_size=1, max_size=8),
    st.sampled_from(["\n", "\r\n"]),
    st.data(),
)
def test_a_pragma_taken_off_leaves_the_rest(
    picks: list[int], end: str, data: st.DataObject
) -> None:
    """The comment goes, and no line and no other pragma moves."""
    lines = [line for pick in picks for line in PIECES[pick][0]]
    with tempfile.TemporaryDirectory() as scratch:
        path = written(Path(scratch) / "m.py", end.join([*lines, ""]).encode())
        found = mp.pragmas(path)
        source = decoded.text_file(path)
        assume(found)
        line, comment = data.draw(st.sampled_from(found))
        bare = mp.without(source, line, comment)
        after = mp.pragmas(written(path, bare.encode()))
    assert after == [one for one in found if one != (line, comment)]
    were, are = source.split("\n"), bare.split("\n")
    assert were[line - 1] == are[line - 1] + comment
    assert [*were[: line - 1], *were[line:]] == [*are[: line - 1], *are[line:]]


# What follows `no mutate`, and whether it is the line form with its reason.
SAID = {
    "": False,
    " -- a reason": True,
    ": -- a reason": True,
    " -- ": False,
    " --a reason": False,
    " block -- a reason": False,
    ": start, more -- a reason": False,
    " end": False,
    " blocks -- a reason": True,
}


@given(st.lists(st.sampled_from(sorted(SAID)), max_size=5))
def test_main_names_each_pragma_that_is_refused(said: list[str]) -> None:
    """Its file and line, and its form or its missing reason."""
    text = "".join(f"x = 1  {PRAGMA}{after}\n" for after in said)
    with tempfile.TemporaryDirectory() as scratch:
        path = written(Path(scratch) / "m.py", text.encode())
        ran = ended("lint:pragmas", lambda: mp.main([str(path)]))
    heads = [line for line in ran.err.splitlines() if not line.startswith("  ")]
    want = [n for n, after in enumerate(said, 1) if not SAID[after]]
    assert ran.status == int(bool(want))
    assert len(heads) == len(want)
    for n, head in zip(want, heads, strict=True):
        assert head.startswith(f"lint:pragmas: {path}:{n}: {PRAGMA}")
        region = said[n - 1].strip(" :").partition(" ")[0].strip(",")
        only = f"{region} — only the line form exists"
        assert (only if region in mp.REGIONS else "with no reason") in head


# Any file is answered by name, never a traceback.
@given(st.binary(max_size=200))
@example(b"x = '\xff'\n")
@example(b"\xef\xbb\xbf# coding: latin-1\n")
@example(b"s = '''\n")
def test_main_answers_any_bytes(data: bytes) -> None:
    """0, or 1 and the file named on stderr."""
    with tempfile.TemporaryDirectory() as scratch:
        path = written(Path(scratch) / "m.py", data)
        ran = ended("lint:pragmas", lambda: mp.main([str(path)]))
    assert ran.status in {0, 1}
    if ran.status == 1:
        assert str(path) in ran.err
