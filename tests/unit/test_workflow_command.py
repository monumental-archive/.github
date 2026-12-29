"""The one writer of workflow commands and plain lines (#1660, #3700).

Rows for `belt/workflow_command.py`: what it writes for a message that
carries a newline, a CR or a `%`, and for each property; what a plain
line is written as, for each text the runner would read a command in;
and the row
#1660 names, a helper that quoted outside text into a refusal printing
it as ONE line; and the law's reader, `command_strings`, on each shape
it must find. The law, which keeps it the one writer, reads the
canon's tree, and is tests/repo/test_workflow_command.py's.

And rows for the writer of a step's outputs and a job's variables
(#3708), its file read back as the runner reads it.
"""

import io
import secrets
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import launcher, workflow_command
from belt.release import pgrx_images
from tests.support.workflow_command import (
    Runner,
    command_strings,
    read_back,
    stream_writes,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support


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


@pytest.mark.parametrize(
    ("text", "line"),
    [
        pytest.param("naïve 50% ✓ a::b ::c", "naïve 50% ✓ a::b ::c", id="as given"),
        pytest.param("a\n::error::b", "a\\n::error::b", id="newline"),
        pytest.param("a\r\nb", "a\\r\\nb", id="carriage return"),
        pytest.param("::error::x", "\\::error::x", id="command"),
        pytest.param(" \u00a0::error::x", " \u00a0\\::error::x", id="blanks first"),
        pytest.param("a ##[group]##[b", "a ##\\[group]##\\[b", id="bracket command"),
        pytest.param("bad\udcffname", "bad\\udcffname", id="not UTF-8"),
        pytest.param("", "", id="empty"),
    ],
)
def test_a_plain_line(capfd: pytest.CaptureFixture[str], text: str, line: str) -> None:
    """One line, in which the runner reads no command."""
    workflow_command.say(text)
    assert capfd.readouterr() == (f"{line}\n", "")


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        pytest.param("a\n\n::error::b", "a\n\n\\::error::b\n", id="each its own"),
        pytest.param("a\n", "a\n", id="the last line's end adds none"),
        pytest.param("a\n\n", "a\n\n", id="a blank last line"),
        pytest.param("a\r\nb\rc", "a\\r\nb\\rc\n", id="a carriage return"),
        pytest.param("a\u2028b\fc", "a\u2028b\fc\n", id="no other line end"),
        pytest.param("\n", "\n", id="one blank line"),
        pytest.param("", "", id="no text"),
    ],
)
def test_a_longer_text_is_a_plain_line_for_each_of_its_own(
    capfd: pytest.CaptureFixture[str], text: str, lines: str
) -> None:
    """A tool's output: a line ends at a newline alone, and is escaped."""
    workflow_command.say_lines(text)
    assert capfd.readouterr() == (lines, "")


def test_a_value_is_written_unchanged(capfd: pytest.CaptureFixture[str]) -> None:
    """What a program reads: nothing escaped, and no line end added."""
    workflow_command.value("::a\0b ##[c")
    assert capfd.readouterr() == ("::a\0b ##[c", "")


# Each command, written to the stream it was handed, and its line.
LINES = {
    "say": "x\n",
    "say_lines": "x\n",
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
        "say": lambda: workflow_command.say("x", stream=err),
        "say_lines": lambda: workflow_command.say_lines("x", stream=err),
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


def test_each_way_to_a_standard_stream_is_seen() -> None:
    """A print, one handed on, and a write to either stream or its buffer."""
    source = (
        'print("x")\n'
        "say = print\n"
        'sys.stdout.write("x")\n'
        "sys.stderr.writelines(lines)\n"
        'sys.stdout.buffer.write(b"x")\n'
        "sys.stdout.flush()\n"
        'out.write("x")\n'
        "run(argv, stdout=sys.stderr)\n"
        'workflow_command.say("x", stream=sys.stderr)\n'
        "# print(x)\n"
    )
    assert stream_writes(source) == [1, 2, 3, 4, 5]


# A step's outputs and a job's variables, read back as the runner does (#3708).
def test_a_value_cannot_add_an_output(runner: Runner) -> None:
    """A value holding a newline and a name is that one output's, whole."""
    values = {"merge": "false", "reason": "a\nmerge=true", "pr": "7"}
    workflow_command.assign(runner.outputs_file, values)
    assert read_back(runner.outputs()) == [*values.items()]


def test_a_value_of_one_line_is_written_as_it_is(runner: Runner) -> None:
    """`name=value`, after what the file already holds; an empty value too."""
    runner.outputs_file.write_text("before=1\n")
    workflow_command.assign(runner.outputs_file, {"a-b": "c=d<<e%", "_n0": ""})
    assert runner.outputs() == "before=1\na-b=c=d<<e%\n_n0=\n"


def test_a_delimiter_is_no_line_of_the_value(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One the value holds is drawn again."""
    drawn = iter(["held", "free"])
    monkeypatch.setattr(secrets, "token_hex", lambda: next(drawn))
    workflow_command.assign(runner.outputs_file, {"n": "a\nheld\nmerge=true"})
    assert runner.outputs() == "n<<free\na\nheld\nmerge=true\nfree\n"


@pytest.mark.parametrize("name", ["", "a=b", "a<<b", "a\nb", "a b", "1a", "é"])
def test_a_name_that_is_none_is_refused(runner: Runner, name: str) -> None:
    """A name the runner would not read back whole: nothing is written."""
    with pytest.raises(ValueError, match="is not the name of an output"):
        workflow_command.assign(runner.outputs_file, {"good": "1", name: "x"})
    assert not runner.outputs()


def test_a_value_that_is_not_utf_8_is_written_as_its_escape(runner: Runner) -> None:
    """A file name's stray byte, as `os.fsdecode` reads it."""
    workflow_command.assign(runner.outputs_file, {"file": "a\udcff"})
    assert runner.outputs() == "file=a\\udcff\n"
