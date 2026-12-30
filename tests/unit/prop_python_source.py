"""python_source.py's comments, on texts nobody wrote down (#3834).

The property of `test_python_source.py`'s fixed rows:

- Agreement (V): over a text whose lines end in a newline, a CRLF or a lone
  carriage return, `comments` gives the comments `tokenize` gives of the same
  text with every end a newline, each on the line `decoded.lines` puts it on
  and at the offset where it stands.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import tokenize

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, python_source

# One statement each, its lines; `{}` is where a comment stands.
STATEMENTS = st.sampled_from([
    ["x = 1"],
    ["x = 1  {}"],
    ["{}"],
    ["\f{}"],
    ["s = '# \u00e9\U0001f600'  {}"],
    ["s = '''", "# in a string", "'''  {}"],
    ["y = (  {}", "    1,  {}", ")  {}"],
    ["z = 1 \\", "    + 2  {}"],
    ["if x:  {}", "    {}", "    y = 1"],
    [""],
])
END = st.sampled_from(["\n", "\r\n", "\r"])


@given(st.lists(STATEMENTS, max_size=8), st.data())
def test_the_comments_are_pythons_and_their_lines_gits(
    statements: list[list[str]], data: st.DataObject
) -> None:
    """No two comments of a text are alike, so each stands in one place."""
    text = ""
    for n, line in enumerate(line for lines in statements for line in lines):
        text += line.format(f"# c{n};") + data.draw(END)
    newlines = text.replace("\r\n", "\n").replace("\r", "\n")
    words = [
        token.string
        for token in tokenize.generate_tokens(io.StringIO(newlines).readline)
        if token.type == tokenize.COMMENT
    ]
    found = python_source.comments(text)
    assert [comment.words for comment in found] == words
    for comment in found:
        on = [
            n for n, line in enumerate(decoded.lines(text), 1) if comment.words in line
        ]
        assert on == [comment.line]
        assert text.index(comment.words) == comment.offset
