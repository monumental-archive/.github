"""task_shell.py's reading of a body, on shell nobody wrote.

- `scrub` keeps every offset (#764, #2189): same length, every
  character either itself or blanked, and a newline blanked only when
  a backslash escapes it (a continuation joins two lines into one
  command).
- `nested_runs` reports exactly the lines that execute `mise run`, by
  their line in the source: one standing as its own command, never one
  continued onto the line before as an argument (#1332).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import task_shell

# Shell-shaped text: the characters scrub treats specially, plus ordinary
# ones, so quotes, escapes and comments open and close at random.
SHELL_TEXT = st.text(alphabet="ab $=#'\"\\\n\t;&|(){}", max_size=200)


# A filler word that is never a command prefix or an assignment, so a
# line of them is a command that is not `mise`.
WORD = st.from_regex(r"x[a-z]{0,6}", fullmatch=True)


RUN = "mise run fix:x"


def filler(words: list[str], *, continued: bool) -> str:
    """Join filler words, continued onto the next line when asked.

    Returns:
        The line.

    """
    return " ".join(words) + (" \\" if continued and words else "")


WORDS: st.SearchStrategy[list[str]] = st.lists(WORD, max_size=4)


FILLER = st.builds(filler, WORDS, continued=st.booleans())


# Two runs a continued line hides, or does not.
HIDDEN_RUN: list[str] = ["xa \\", "xb", RUN]


CONTINUED_RUN: list[str] = ["xa \\", RUN]


# An offset into the scrubbed text is an offset into the source.
@given(SHELL_TEXT)
@example("foo \\\n  bar\nmise run x\n")
@example('x="a\\\nb"\nmise run y\n')
def test_every_offset_survives(source: str) -> None:
    """Same length; kept or blanked; only an escaped newline blanked."""
    scrubbed = task_shell.scrub(source)
    assert len(scrubbed) == len(source)
    for i, (got, was) in enumerate(zip(scrubbed, source, strict=True)):
        assert got in {was, " "}
        if was == "\n" and got != was:
            assert source[i - 1] == "\\", f"newline {i} blanked unescaped"


# Every executed `mise run`, on the line it is written on.
@given(st.lists(st.one_of(FILLER, st.just(RUN)), max_size=12))
@example(HIDDEN_RUN)
@example(CONTINUED_RUN)
def test_exactly_the_executed_lines(lines: list[str]) -> None:
    """A run is executed unless the line before continues onto it."""
    source = "\n".join(lines) + "\n"
    expected = [
        i
        for i, line in enumerate(lines)
        if line == RUN and not (i and lines[i - 1].endswith("\\"))
    ]
    assert list(task_shell.nested_runs(source)) == expected
