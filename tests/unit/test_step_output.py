"""Rows for `belt step-output`, a step's outputs from its shell (#3735).

Each row hands stdin what a workflow's shell would, and reads the
runner's files back as the runner does.
"""

import io
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, step_output
from tests.support import shared as support
from tests.support.workflow_command import Runner, read_back

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

TASK = "step-output"
# Runs the command on this stdin, ended as the launcher ends it.
Given = Callable[["Sequence[str]", bytes], int]


@pytest.fixture
def given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Given:
    """Give a row the command, run on the stdin it names.

    Returns:
        The runner of it, which returns its status.

    """
    as_task(TASK)

    def run(argv: Sequence[str], stdin: bytes) -> int:
        (tmp_path / "stdin").write_bytes(stdin)
        with (tmp_path / "stdin").open() as stream:
            monkeypatch.setattr(sys, "stdin", stream)
            return launcher.ended(lambda: step_output.main([*argv]))

    return run


@pytest.mark.parametrize(
    ("stdin", "value"),
    [
        pytest.param(b"one line\n", "one line", id="the shell's line end is dropped"),
        pytest.param(b"no end", "no end", id="none to drop"),
        pytest.param(b"a\n\n", "a\n", id="one line end alone"),
        pytest.param(b"a\nother=b\n", "a\nother=b", id="a line that is an output's"),
        pytest.param(b"", "", id="nothing"),
        pytest.param(b"a\xff\n", "a\\udcff", id="not UTF-8"),
    ],
)
def test_text_is_one_outputs_value(
    given: Given,
    runner: Runner,
    capfd: pytest.CaptureFixture[str],
    stdin: bytes,
    value: str,
) -> None:
    """Whatever stdin holds, it is that one output's and nothing is printed."""
    assert given(["text", "list"], stdin) == 0
    assert read_back(runner.outputs()) == [("list", value)]
    assert runner.variables() == ""
    assert capfd.readouterr() == ("", "")


def test_text_sets_a_variable_when_asked(given: Given, runner: Runner) -> None:
    """GITHUB_ENV takes it, and the step has no output."""
    assert given(["text", "--variable", "stale"], b" a(9d) b(10d)\n") == 0
    assert (runner.outputs(), runner.variables()) == ("", "stale= a(9d) b(10d)\n")


def test_lines_take_the_named_ones_and_print_the_rest(
    given: Given, runner: Runner, capfd: pytest.CaptureFixture[str]
) -> None:
    """In the program's order; a value keeps its `=`, a name with no line is none."""
    said = b"licence: MIT\nepoch=1\nfacts\nfacts=a=b\n::error::x\nother=1\n"
    assert given(["lines", "facts", "epoch", "absent"], said) == 0
    assert read_back(runner.outputs()) == [("epoch", "1"), ("facts", "a=b")]
    assert capfd.readouterr() == ("licence: MIT\nfacts\n\\::error::x\nother=1\n", "")


def test_nothing_printed_is_no_output(given: Given, runner: Runner) -> None:
    """A program that says nothing gives none, and no blank line is printed."""
    assert given(["lines", "facts"], b"") == 0
    assert runner.outputs() == ""


def test_a_name_given_twice_is_refused(
    given: Given, runner: Runner, capfd: pytest.CaptureFixture[str]
) -> None:
    """A second line of a name is a planted one, or a fault: nothing is written."""
    assert given(["lines", "facts"], b"facts=a\nfacts=b\n") == 1
    assert runner.outputs() == ""
    said = f"::error::{TASK}: the program gave the output facts twice\n"
    assert capfd.readouterr() == ("", said)


@pytest.mark.parametrize(
    ("argv", "file"),
    [
        (["text", "a"], "GITHUB_OUTPUT"),
        (["text", "--variable", "a"], "GITHUB_ENV"),
        (["lines", "a"], "GITHUB_OUTPUT"),
    ],
)
@pytest.mark.usefixtures("runner")
def test_no_file_to_write_is_refused(
    argv: list[str], file: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off a runner: refused by the file's name."""
    monkeypatch.delenv(file)
    monkeypatch.setattr(sys, "stdin", io.StringIO("a=1"))
    with pytest.raises(findings.RefusedError, match=rf"^{file} must be set$"):
        step_output.main(argv)


@pytest.mark.parametrize("argv", [[], ["text"], ["lines"], ["text", "a", "b"]])
def test_a_bad_call_is_a_usage_error(argv: list[str]) -> None:
    """No form, no name, and one name too many."""
    with pytest.raises(SystemExit) as ended:
        step_output.main(argv)
    assert ended.value.code == support.USAGE
