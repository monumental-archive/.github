"""python_types_seams.py's findings, on sources nobody wrote down.

The properties of `test_python_types_seams.py`'s fixed rows (#3658):

- Invariance (V): over a file drawn line by line, `findings` names
  exactly the comments that configure mypy or ignore a type, and each use
  of a name that skips checking, at git's line, a lone carriage return above
  the name or none (#3698); the same text in a string is neither.
- Refusal (R): any bytes, however deep the code nests, are findings on
  lines the file has, or the one that says the file cannot be read.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from belt import python_types_seams as seams
from tests.support import trees

GAP = st.sampled_from(["", " ", "  ", "\t"])
INLINE = st.builds(
    lambda a, b, option: f"#{a}mypy{b}: {option}",
    GAP,
    GAP,
    st.sampled_from(["ignore-errors", "x"]),
)
IGNORE = st.builds(
    lambda a, b, code: f"#{a}type{b}:{a}ignore{code}",
    GAP,
    GAP,
    st.sampled_from(["", "[misc]", " why"]),
)
PASSED = st.sampled_from([
    "# see mypy: x",
    "# type: int",
    "# type: ignored",
    "#",
    "# \f\x85\u2028;",
])
# What stands before a name on git's line: nothing, or a lone carriage
# return in code, in a string or in a comment, where Python ends a line.
ABOVE = st.sampled_from(["", "a = 1\r", "a = '''\r'''; ", "# a\r"])
SKIPPER = st.sampled_from(sorted(seams.SKIPPERS))
CONFIGURED = "an inline `# mypy:` comment sets options for its file"
# A line, and what is found on it.
Line = tuple[str, list[str]]


def skipping(above: str, form: str, name: str) -> Line:
    """Write a use of a name that skips type checking.

    Returns:
        The line and its finding.

    """
    return above + form.format(name), [f"`{name}` skips type checking"]


LINE: st.SearchStrategy[Line] = st.one_of(
    INLINE.map(lambda said: (f"x = 1 {said}", [CONFIGURED])),
    IGNORE.map(lambda said: (f"x = 1 {said}", [seams.IGNORED])),
    st.builds(
        lambda inline, ignore: (f"{inline} {ignore}", [CONFIGURED]), INLINE, IGNORE
    ),
    st.builds(
        skipping,
        ABOVE,
        st.sampled_from(["x = {}", "x = t.{}", "from typing import {} as y", "{}.x"]),
        SKIPPER,
    ),
    st.one_of(INLINE, IGNORE, SKIPPER).map(lambda said: (f"x = {said!r}", [])),
    PASSED.map(lambda said: (said, [])),
)


@given(st.lists(LINE, max_size=8), st.sampled_from(["\n", "\r\n"]))
def test_exactly_the_seams_a_file_holds(lines: list[Line], end: str) -> None:
    """Each at git's line, whatever stands on the others."""
    text = "".join(f"{line}{end}" for line, _ in lines)
    assert decoded.lines(text) == [line for line, _ in lines]
    with trees.standing({"a.py": text.encode()}):
        found = seams.findings(Path("a.py"))
    assert found == [(n, why) for n, (_, said) in enumerate(lines, 1) for why in said]


@given(
    st.one_of(
        st.none(),
        st.binary(max_size=60),
        st.integers(1, 20_000).map(lambda depth: b"-" * depth + b"1"),
        st.integers(1, 400_000).map(lambda depth: b"x = a" + b".a" * depth),
    )
)
@example(None)
@example(b"\xff")
@example(b"-" * 20_000 + b"1")
@example(b"x = a" + b".a" * 400_000)
def test_any_file_is_answered(data: bytes | None) -> None:
    """Line 0, alone, for one that cannot be read."""
    with trees.standing({} if data is None else {"a.py": data}):
        found = seams.findings(Path("a.py"))
    lines = [line for line, _ in found]
    assert lines == [0] or 0 not in lines
    assert (data is not None and b"\xff" not in data) or lines == [0]
