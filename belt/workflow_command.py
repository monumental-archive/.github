r"""The one writer of workflow commands and plain lines in the canon's Python (#1660).

`::error::`, `::warning::` and `::notice::` are read by the runner to the
end of the line. A helper that printed one with text it did not write —
a manifest field, a tag, a registry's answer — let a newline in that text
end the command and begin a line of the text's author's choosing,
itself a workflow command if they liked (found by the random-seed audit:
a package.json repository of one newline split pack-wasm's refusal).

So every command goes out through here (the three annotations, the
mask, and a log group's start and end), escaped by construction, as
the runner unescapes it: the message's `%`, CR and LF as `%25`, `%0D`
and `%0A`; a property's value (`file`, `line`, `title`) also its `:`
and `,` as `%3A` and `%2C`. One line, flushed. Nothing else in the
canon's Python prints any workflow command;
tests/repo/test_workflow_command.py holds that law over the tracked helpers.

A plain line that holds text the belt did not write (a file name, a
tool's answer) goes out through `say`, for the same reason (#3700): the
runner reads a line whose first non-blank characters are `::`, and
`##[` anywhere, as a command. `plain` is the line as `say` prints it,
and `encodable` the one escape a record of the line shares with it.
`say_lines` is `say` for each line of a longer text. A command's answer
that a program takes is no line of a log, and goes out unchanged through
`value`. No other module calls `print` or writes to a standard stream:
the same law holds that, with no line left to judge.
mise/workflow-command.sh's `org_say` is the plain writer for shell.

A step's output and a job's environment variable go out through here too
(#3708): `assign` appends each to the file that GITHUB_OUTPUT or
GITHUB_ENV names. A command that printed `name=value` for its step to
append let a newline in the value (a task's file name, a version in a
caller's config) begin an output of the text's author's choosing, and of
a name given twice the runner keeps the last. So a value that holds one
is written in GitHub's form for a value of several lines,
`name<<delimiter`, which it cannot close.

Every belt module reaches it the one way, `from belt import
workflow_command` (#2177).
"""

import re
import secrets
from itertools import starmap
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

# The runner's own escapes, in the order it reverses them: `%` first,
# so an escape this writes is never escaped twice.
_DATA = (("%", "%25"), ("\r", "%0D"), ("\n", "%0A"))
_PROPERTY = (*_DATA, (":", "%3A"), (",", "%2C"))
# The name of an output or a variable: nothing the runner ends a name at.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def escape_data(text: str) -> str:
    """Escape a command's message.

    Returns:
        The text with `%`, CR and LF escaped.

    """
    for raw, escaped in _DATA:
        text = text.replace(raw, escaped)
    return text


def escape_property(text: str) -> str:
    """Escape a command property's value.

    Returns:
        The text with `%`, CR, LF, `:` and `,` escaped.

    """
    for raw, escaped in _PROPERTY:
        text = text.replace(raw, escaped)
    return text


def render(
    command: str,
    message: str,
    *,
    file: str | None = None,
    line: int | None = None,
    title: str | None = None,
) -> str:
    """Render one workflow command as the runner reads it.

    Returns:
        `::command props::message`, one line.

    """
    props = [
        f"{key}={escape_property(str(value))}"
        for key, value in (("file", file), ("line", line), ("title", title))
        if value is not None
    ]
    head = f"{command} {','.join(props)}" if props else command
    return f"::{head}::{escape_data(message)}"


def encodable(text: str) -> str:
    r"""Write each character UTF-8 cannot carry as its backslash escape.

    A lone surrogate, as `os.fsdecode` makes of a file name that is not
    UTF-8, is written `\udcff`, so no stream's encoding refuses it (#1984).

    Returns:
        The text, every character encodable as UTF-8.

    """
    return text.encode(errors="backslashreplace").decode()


def plain(text: str) -> str:
    """Write text as one plain log line, which the runner reads no command in.

    CR and LF are written as a backslash and `r` or `n`, a leading `::`
    gets a backslash before it, `##[` gets one before its `[`, and a
    character UTF-8 cannot carry is written as its escape.

    Returns:
        The line as it is printed.

    """
    text = encodable(text)
    text = text.replace("\r", "\\r").replace("\n", "\\n").replace("##[", "##\\[")
    body = text.lstrip()
    if body.startswith("::"):
        text = f"{text[: len(text) - len(body)]}\\{body}"
    return text


def _emit(text: str, stream: TextIO | None) -> None:
    """Print one written line, flushed, to the stream (stdout by default)."""
    print(text, file=stream, flush=True)


def say(text: str, *, stream: TextIO | None = None) -> None:
    """Print one plain line, escaped."""
    _emit(plain(text), stream)


def say_lines(text: str, *, stream: TextIO | None = None) -> None:
    r"""Print text of several lines, a tool's or a report's, each a plain line.

    A line ends at `\n` alone, and the text's last one adds no line. No text
    is no line.
    """
    for line in text.removesuffix("\n").split("\n") if text else ():
        say(line, stream=stream)


def value(text: str) -> None:
    """Write a command's answer to stdout, unchanged, for the program that asked.

    Never for a line of a job's log: nothing in it is escaped.
    """
    print(text, end="", flush=True)


def error(
    message: str,
    *,
    file: str | None = None,
    line: int | None = None,
    title: str | None = None,
    stream: TextIO | None = None,
) -> None:
    """Print `::error::message`, escaped."""
    _emit(render("error", message, file=file, line=line, title=title), stream)


def warning(
    message: str,
    *,
    file: str | None = None,
    line: int | None = None,
    title: str | None = None,
    stream: TextIO | None = None,
) -> None:
    """Print `::warning::message`, escaped."""
    _emit(render("warning", message, file=file, line=line, title=title), stream)


def notice(
    message: str,
    *,
    file: str | None = None,
    line: int | None = None,
    title: str | None = None,
    stream: TextIO | None = None,
) -> None:
    """Print `::notice::message`, escaped."""
    _emit(render("notice", message, file=file, line=line, title=title), stream)


def mask(value: str, *, stream: TextIO | None = None) -> None:
    """Print `::add-mask::value`, escaped.

    Unescaped, a value with a newline was masked only up to it, and the
    rest went to the log in the clear.
    """
    _emit(render("add-mask", value), stream)


def group(title: str, *, stream: TextIO | None = None) -> None:
    """Print `::group::title`, escaped: the start of a folded log group."""
    _emit(render("group", title), stream)


def endgroup(*, stream: TextIO | None = None) -> None:
    """Print `::endgroup::`: the end of the open log group."""
    _emit(render("endgroup", ""), stream)


def _assignment(name: str, value: str) -> str:
    """Write one name and its value as the runner reads them back.

    Returns:
        `name=value`; for a value of several lines, the value between
        `name<<delimiter` and a delimiter that is none of its lines.

    Raises:
        ValueError: the name is not one the runner reads back whole.

    """
    if _NAME.fullmatch(name) is None:
        msg = f"{name!r} is not the name of an output or a variable"
        raise ValueError(msg)
    if "\n" not in value:
        return f"{name}={value}\n"
    delimiter = secrets.token_hex()
    while delimiter in value.split("\n"):
        delimiter = secrets.token_hex()
    return f"{name}<<{delimiter}\n{value}\n{delimiter}\n"


def assign(file: Path, values: Mapping[str, str]) -> None:
    """Append names and their values to a file the runner reads them from.

    `file` is the one GITHUB_OUTPUT names, for a step's outputs, or
    GITHUB_ENV, for the job's variables. A character UTF-8 cannot carry (a
    lone surrogate, from a file name that is not UTF-8) is written as its
    backslash escape.
    """
    lines = "".join(starmap(_assignment, values.items()))
    with file.open("a", errors="backslashreplace") as out:
        out.write(lines)
