"""task_shell.py's reading of a body, on shell nobody wrote.

- `mise_runs` finds exactly the runs a body executes, by their line in the
  source: one standing as its own command or in a substitution, quoted or
  not, never one a string says, nor one continued onto the line before as
  an argument (#1332, #3621).
- `read` ends on any text in a script or in shfmt's own refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib

from hypothesis import example, given
from hypothesis import strategies as st

from belt import shell_tree, task_shell

# Shell-shaped text: the characters bash treats specially, plus ordinary
# ones, so quotes, escapes, substitutions and comments open and close at
# random.
SHELL_TEXT = st.text(alphabet="ab $=#'\"`\\\n\r\t;&|(){}<", max_size=200)


# A filler word that is never a command prefix or an assignment, so a
# line of them is a command that is not `mise`.
WORD = st.from_regex(r"x[a-z]{0,6}", fullmatch=True)


RUN = "mise run fix:x"


# A line that executes RUN wherever it stands, for its substitution.
SUBSTITUTED = [f'xa "$({RUN})"', f"xa $({RUN})", f'xa "b `{RUN}`"']


# A line that only says it.
SAID = [f'xa "{RUN}"', f"xa '$({RUN})'", f"xa {RUN}", f"# {RUN}"]


def filler(words: list[str], *, continued: bool) -> str:
    """Join filler words, continued onto the next line when asked.

    Returns:
        The line.

    """
    return " ".join(words) + (" \\" if continued and words else "")


WORDS: st.SearchStrategy[list[str]] = st.lists(WORD, max_size=4)


FILLER = st.builds(filler, WORDS, continued=st.booleans())


LINE = st.one_of(FILLER, st.sampled_from([RUN, *SUBSTITUTED, *SAID]))


# Two runs a continued line hides, or does not.
HIDDEN_RUN: list[str] = ["xa \\", "xb", RUN]


CONTINUED_RUN: list[str] = ["xa \\", RUN]


# Every executed `mise run`, on the line it is written on.
@given(st.lists(LINE, max_size=12))
@example(HIDDEN_RUN)
@example(CONTINUED_RUN)
def test_exactly_the_executed_lines(lines: list[str]) -> None:
    """A run is executed unless the line before continues onto it."""
    script = shell_tree.read(("\n".join(lines) + "\n").encode(), "x")
    expected = [
        at
        for at, line in enumerate(lines, 1)
        if line in SUBSTITUTED
        or (line == RUN and not (at > 1 and lines[at - 2].endswith("\\")))
    ]
    assert [run.line for run in task_shell.mise_runs(script)] == expected


@given(SHELL_TEXT)
@example('x="$(a\\\nb)" # c')
def test_any_text_is_read_or_refused_by_name(source: str) -> None:
    """Every line it says is one of the text's; any other end is a refusal."""
    with contextlib.suppress(shell_tree.UnparsedError):
        script = shell_tree.read(source.encode(), "x")
        said = {c.line for c in script.commands} | script.comments.keys()
        assert said <= set(range(1, source.count("\n") + 2))
