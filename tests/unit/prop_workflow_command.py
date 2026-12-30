"""workflow_command.py, the writer of commands and plain lines, on any text.

The property #1660 asks for, over any message and any property values,
and the one #3700 asks for, over any text at all:

- T: what the writer prints is exactly one line, and unescaping it as
  the runner does gives back the message, and each property's value,
  as given — whatever `%`, CR, LF, `:` or `,` they carry.
- P: a plain line is exactly one line that UTF-8 can carry, and the
  runner reads no command in it: it does not begin with `::`, blanks
  aside, and holds no `##[`.
- O: a step output or a job variable, whatever its value, is read back by
  the runner's rules for the file as exactly that one name and value
  (#3708).

The runner's unescape is modelled apart from the writer: one scan left
to right, each `%25`, `%0D`, `%0A` (and, in a property, `%3A`, `%2C`)
read back as its character.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import re
import string
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import workflow_command
from tests.support.workflow_command import read_back

DATA = {"%25": "%", "%0D": "\r", "%0A": "\n"}
PROPERTY = {**DATA, "%3A": ":", "%2C": ","}
WRITERS = {
    "error": workflow_command.error,
    "warning": workflow_command.warning,
    "notice": workflow_command.notice,
}
# Text that leans on what must be escaped.
TEXT = st.text(alphabet=st.characters() | st.sampled_from(list("%\r\n:,0ADC")))

# Text that leans on what opens a command, lone surrogates included.
PLAIN = st.lists(
    st.text(alphabet=st.characters(exclude_categories=()))
    | st.sampled_from(["::", "##[", "#", "[", "\r", "\n", " ", "\u00a0", "\udcff"])
).map("".join)

LETTERS = f"{string.ascii_letters}_"
NAMES = st.builds(
    str.__add__,
    st.sampled_from(LETTERS),
    st.text(alphabet=f"{LETTERS}{string.digits}-", max_size=5),
)
# Text that leans on what the file's two forms are made of.
VALUE = st.lists(
    st.text() | st.sampled_from(["\n", "\r", "=", "<<", "merge=true", "a<<b"])
).map("".join)


def unescape(text: str, table: dict[str, str]) -> str:
    """Read escaped text back as the runner does.

    Returns:
        The text, each escape read once, left to right.

    """
    pattern = "|".join(re.escape(k) for k in table)

    def back(found: re.Match[str]) -> str:
        return table[found.group(0)]

    return re.sub(pattern, back, text)


# T: one line, and the runner reads back what was given.
@given(
    st.sampled_from(sorted(WRITERS)),
    TEXT,
    st.one_of(st.none(), TEXT),
    st.one_of(st.none(), st.integers(1, 10**6)),
    st.one_of(st.none(), TEXT),
)
@example("error", "a\n::error::b", None, None, None)
@example("notice", "%0A", "a:b,c", 7, "%")
def test_one_line_reads_back(
    command: str,
    message: str,
    file: str | None,
    line: int | None,
    title: str | None,
) -> None:
    """Exactly one line; message and properties read back whole."""
    out = io.StringIO()
    with redirect_stdout(out):
        WRITERS[command](message, file=file, line=line, title=title)
    text = out.getvalue()
    assert text.endswith("\n"), text
    body = text[:-1]
    assert "\n" not in body
    assert "\r" not in body
    head, sep, data = body[2:].partition("::")
    assert body.startswith("::"), body
    assert sep, body
    assert unescape(data, DATA) == message
    name, _, props = head.partition(" ")
    assert name == command
    given_props = {
        k: str(v)
        for k, v in (("file", file), ("line", line), ("title", title))
        if v is not None
    }
    read = {}
    if props:
        for pair in props.split(","):
            key, _, value = pair.partition("=")
            read[key] = unescape(value, PROPERTY)
    assert read == given_props


# P: one line, encodable, that opens no command.
@given(PLAIN)
@example("x: a\n::error::planted")
@example(" ::error::planted")
@example("a ##[error]planted")
@example("\udcff")
def test_a_plain_line_opens_no_command(text: str) -> None:
    """Exactly one line, encoded as UTF-8, with no command in it."""
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="utf-8", newline="\n")
    workflow_command.say(text, stream=out)
    line, end, rest = raw.getvalue().decode().partition("\n")
    assert (end, rest) == ("\n", "")
    assert "\r" not in line
    assert not line.lstrip().startswith("::")
    assert "##[" not in line


# O: one name, one value, whatever the value holds.
@given(st.dictionaries(NAMES, VALUE, max_size=3))
@example({"reason": "a\nmerge=true"})
@example({"reason": "\n"})
def test_the_file_reads_back(values: dict[str, str]) -> None:
    """Every name once, in order, with the value it was given."""
    with tempfile.NamedTemporaryFile() as named:
        workflow_command.assign(Path(named.name), values)
        written = named.read().decode()
    assert read_back(written) == [*values.items()]
