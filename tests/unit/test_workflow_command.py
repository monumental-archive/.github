"""The one writer of workflow commands (#1660).

Rows for `belt/workflow_command.py`: what it writes for a message that
carries a newline, a CR or a `%`, and for each property; and the row
#1660 names, a helper that quoted outside text into a refusal printing
it as ONE line; and the law's reader, `command_strings`, on each shape
it must find. The law, which keeps it the one writer, reads the
canon's tree, and is tests/repo/test_workflow_command.py's.
"""

import ast
import io
import re
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import launcher, workflow_command
from belt.release import pgrx_images

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support


# Any workflow command: `::` and a command name, then `::` or the space
# before properties. A name not yet used is refused without a list.
COMMAND = re.compile(r"::[A-Za-z][A-Za-z0-9_-]*(::| )")


class Annotation(Protocol):
    """error, warning or notice: one annotation, with its properties."""

    __name__: str

    def __call__(
        self,
        message: str,
        *,
        file: str | None = ...,
        line: int | None = ...,
        title: str | None = ...,
    ) -> None:
        """Print the annotation."""
        ...


def command_strings(source: str) -> list[int]:
    """Find the lines holding a string that begins a workflow command.

    Returns:
        The line of each plain literal, or f-string whose literal head,
        that begins a workflow command.

    """
    tree = ast.parse(source)
    # An f-string's literal pieces are read through the f-string: only
    # its head begins the printed text.
    inner = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in node.values
    }
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in inner:
            if isinstance(node.value, str) and COMMAND.match(node.value):
                lines.add(node.lineno)
        elif isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and COMMAND.match(first.value)
            ):
                lines.add(node.lineno)
    return sorted(lines)


# What the writer prints, one line each time.
def test_a_newline_cannot_begin_a_second_command(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """#1660's row: a message with a newline and a command is one line."""
    workflow_command.error("a\n::error::b")
    assert capfd.readouterr().out == "::error::a%0A::error::b\n"


def test_cr_and_percent_are_escaped_percent_first(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`%0A` written as text stays text: `%` is escaped before the rest."""
    workflow_command.warning("50%\r%0A")
    assert capfd.readouterr().out == "::warning::50%25%0D%250A\n"


def test_plain_text_is_unchanged(capfd: pytest.CaptureFixture[str]) -> None:
    """Text with no `%`, CR or LF goes out as it was."""
    workflow_command.notice("published v1.2.3 — done")
    assert capfd.readouterr().out == "::notice::published v1.2.3 — done\n"


@pytest.mark.parametrize(
    "annotate",
    [workflow_command.error, workflow_command.warning, workflow_command.notice],
)
def test_properties_also_escape_colon_and_comma(
    capfd: pytest.CaptureFixture[str], annotate: Annotation
) -> None:
    """file, line and title, in that order, each value escaped."""
    annotate("m", file="a:b,c", line=3, title="t\n%")
    command = annotate.__name__
    assert capfd.readouterr().out == (
        f"::{command} file=a%3Ab%2Cc,line=3,title=t%0A%25::m\n"
    )


def test_a_masked_value_with_a_newline_is_one_line(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The whole value is masked: one line, read back whole.

    Unescaped, the runner masked only up to the newline.
    """
    workflow_command.mask("abc\ndef%")
    out = capfd.readouterr().out
    assert out == "::add-mask::abc%0Adef%25\n"
    assert (
        out
        .removeprefix("::add-mask::")
        .removesuffix("\n")
        .replace("%0A", "\n")
        .replace("%25", "%")
    ) == "abc\ndef%"


def test_a_group_title_is_escaped_and_closed(capfd: pytest.CaptureFixture[str]) -> None:
    """The group title is escaped, and endgroup is the bare command."""
    workflow_command.group("log\n::error::x")
    assert capfd.readouterr().out == "::group::log%0A::error::x\n"
    workflow_command.endgroup()
    assert capfd.readouterr().out == "::endgroup::\n"


# Each command, written to the stream it was handed, and its line.
LINES = {
    "error": "::error::x\n",
    "warning": "::warning::x\n",
    "notice": "::notice::x\n",
    "mask": "::add-mask::x\n",
    "group": "::group::x\n",
    "endgroup": "::endgroup::\n",
}


@pytest.mark.parametrize("command", LINES)
def test_the_stream_is_the_callers(
    capfd: pytest.CaptureFixture[str], command: str
) -> None:
    """stream= takes the line, and stdout gets nothing."""
    err = io.StringIO()
    writers = {
        "error": lambda: workflow_command.error("x", stream=err),
        "warning": lambda: workflow_command.warning("x", stream=err),
        "notice": lambda: workflow_command.notice("x", stream=err),
        "mask": lambda: workflow_command.mask("x", stream=err),
        "group": lambda: workflow_command.group("x", stream=err),
        "endgroup": lambda: workflow_command.endgroup(stream=err),
    }
    writers[command]()
    assert not capfd.readouterr().out
    assert err.getvalue() == LINES[command]


def test_each_line_is_flushed(flushed: Callable[[], support.Flushed]) -> None:
    """A command reaches the log before anything the step prints after it."""
    out = flushed()
    workflow_command.notice("x")
    assert out.at == ["::notice::x\n"]


# #1660's helper row: pgrx_images quotes the major it was given.
def test_the_refusal_is_one_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A major carrying a newline refuses on one line, the text escaped.

    On main this printed two lines, the second `::error::b`.
    """
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", ["pgrx_images.py"])
    code = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--version",
            "1",
            "--crate-dir",
            "c",
            "--pg",
            "a\n::error::b",
            "--tarballs",
            str(tmp_path),
        ])
    )
    assert code == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx_images.py: missing {tmp_path}/c-1-pga%0A::error::b"
        "-linux-amd64.tar.gz — the extension build did not produce this cell\n"
    )


# The law's reader finds a command however it is written.
def test_the_law_sees_each_shape() -> None:
    """A literal, an f-string head and a concatenation are each found."""
    source = (
        'print("::error::x")\n'
        'say(f"::warning::{y}")\n'
        'm = ("::notice::a" " b")\n'
        'n = "a ::error:: in the middle"\n'
        'o = f"{z}::error::"\n'
    )
    assert command_strings(source) == [1, 2, 3]


def test_any_command_name_is_refused_by_line() -> None:
    """add-mask, group, debug and set-output, each on its own line."""
    source = (
        'say(f"::add-mask::{token}")\n'
        'say("::group::log")\n'
        'print("::debug::x")\n'
        'print(f"::set-output name=x::{v}")\n'
        'say("::endgroup::")\n'
    )
    assert command_strings(source) == [1, 2, 3, 4, 5]


def test_double_colons_mid_text_are_allowed() -> None:
    """`::` that does not begin a command name is no command."""
    source = (
        'a = "std::vec::Vec"\n'
        'b = "a ::error:: x"\n'
        'c = ":: spaced"\n'
        'd = "::9digit::x"\n'
        'e = f"{x}::group::"\n'
    )
    assert command_strings(source) == []
