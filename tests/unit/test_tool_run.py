"""tool_run.py: a tool started on a file list, as `xargs -0` starts it (#2706).

The rows: no file is no invocation; a list that fits is one, the
files in order; a list longer than the argument limit is two, every
file handed once and in order; the worst status of the invocations is
returned, a signal as the shell counts it; the tool's own output passes
through; a tool not found, or not executable, is refused by name;
and the split itself at a limit the row names. A tool given an
environment of its own sees it, and the limit counts that one. A status
that is neither a pass nor the tool's findings is a refusal. That a
process ending in `become` is the command is read from a child, in
tests/repo/test_measured.py and tests/repo/test_go_test_exec.py.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tool_run
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The stand-in tool: each invocation appends its arguments, one a line,
# and a blank line, to the file `$0` names.
RECORDER = 'for f in "$@"; do printf "%s\\n" "$f"; done >> "$0"; echo >> "$0"'


def recorder(record: Path) -> list[str]:
    """Name the stand-in tool, recording into `record`.

    Returns:
        The command, files to be appended.

    """
    return [support.tool("sh"), "-c", RECORDER, str(record)]


def invocations(record: Path) -> list[list[str]]:
    """Read back what each invocation was handed.

    Returns:
        The files of each invocation, in order.

    """
    blocks = record.read_text().split("\n\n")
    return [block.splitlines() for block in blocks if block]


def test_no_file_is_no_invocation(tmp_path: Path) -> None:
    """A tool started with no file would walk the directory: it is not started."""
    record = tmp_path / "record"
    assert tool_run.over(recorder(record), []) == 0
    assert not record.exists()


def test_a_list_that_fits_is_one_invocation_in_order(tmp_path: Path) -> None:
    """Every file, as given, once."""
    record = tmp_path / "record"
    assert tool_run.over(recorder(record), ["b.sql", "a dir/c.sql", "a.sql"]) == 0
    assert invocations(record) == [["b.sql", "a dir/c.sql", "a.sql"]]


def test_a_list_past_the_argument_limit_is_two_invocations(tmp_path: Path) -> None:
    """Half again the limit's bytes: two, every file once, in order."""
    record = tmp_path / "record"
    count = os.sysconf("SC_ARG_MAX") * 3 // 2 // 100
    files = [f"{n:099d}" for n in range(count)]
    assert tool_run.over(recorder(record), files) == 0
    done = invocations(record)
    assert len(done) == 2
    assert [name for batch in done for name in batch] == files


def test_the_worst_status_is_returned(tmp_path: Path) -> None:
    """One invocation red, the next clean: the red one's status."""
    marker = tmp_path / "seen"
    script = f"if [ -e {marker} ]; then exit 0; fi; touch {marker}; exit 3"
    files = [f"{n:099d}" for n in range(os.sysconf("SC_ARG_MAX") * 3 // 2 // 100)]
    assert tool_run.over([support.tool("sh"), "-c", script, "tool"], files) == 3


def test_a_tool_a_signal_ends_is_128_and_its_number(tmp_path: Path) -> None:
    """As the shell counts it, so a killed tool is never read as clean."""
    command = [support.tool("sh"), "-c", 'kill -TERM "$$"', "tool"]
    assert tool_run.over(command, [str(tmp_path / "a")]) == 128 + 15


def test_the_tool_s_own_output_passes_through(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing captured or reworded: the tool's lines, on its own streams."""
    command = [support.tool("sh"), "-c", 'echo "out $1"; echo "err $1" >&2', "tool"]
    assert tool_run.over(command, ["a.sql"]) == 0
    assert capfd.readouterr() == ("out a.sql\n", "err a.sql\n")


@pytest.mark.parametrize(
    ("limit", "batches"),
    [
        pytest.param(10_000, [["aa", "bb", "cc"]], id="all fit"),
        pytest.param(
            # "tool", "aa" and "bb": each word's bytes, terminator and pointer.
            13 + 11 + 11,
            [["aa", "bb"], ["cc"]],
            id="exactly two fit",
        ),
        pytest.param(0, [["aa"], ["bb"], ["cc"]], id="none fits: one each"),
    ],
)
def test_the_split_fills_each_invocation_to_the_limit(
    limit: int, batches: list[list[str]]
) -> None:
    """The command's own words count; a file past the limit alone is still started."""
    assert tool_run.batches(["tool"], ["aa", "bb", "cc"], limit) == batches


def test_a_string_costs_its_bytes_its_terminator_and_its_pointer() -> None:
    """Counted as encoded: a two-byte letter is two."""
    assert (tool_run.cost("ab"), tool_run.cost("é")) == (11, 11)


def test_the_capacity_is_the_limit_less_the_environment_and_headroom(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every environment string, as the kernel counts it, and POSIX's 2048."""
    for name in list(os.environ):
        monkeypatch.delenv(name)
    monkeypatch.setenv("A", "b")
    assert tool_run.capacity() == os.sysconf("SC_ARG_MAX") - (3 + 1 + 8) - 2048


def test_the_capacity_counts_the_environment_it_is_given() -> None:
    """A named environment, not this process's, is what the limit counts."""
    assert tool_run.capacity({"A": "b"}) == os.sysconf("SC_ARG_MAX") - 12 - 2048


def test_the_tool_is_given_the_environment_named(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A variable of the tool's own reaches it, beside the rest."""
    command = [support.tool("sh"), "-c", 'echo "$OWN $1"', "tool"]
    env = support.environment(OWN="mine")
    assert tool_run.over(command, ["a.yml"], env) == 0
    assert capfd.readouterr() == ("mine a.yml\n", "")


def test_a_tool_not_on_path_is_refused_as_127(tmp_path: Path) -> None:
    """The refusal names the tool and why, with the shell's 127."""
    tool = str(tmp_path / "no-such-tool")
    with pytest.raises(
        findings.RefusedError, match=r"^No such file or directory$"
    ) as refused:
        tool_run.over([tool], ["a.sql"])
    assert (refused.value.subject, refused.value.status) == (tool, 127)


def test_a_tool_that_cannot_run_is_refused_as_126(tmp_path: Path) -> None:
    """A file that is not executable: its own reason, and 126."""
    tool = tmp_path / "tool"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o644)
    with pytest.raises(findings.RefusedError, match=r"^Permission denied$") as refused:
        tool_run.over([str(tool)], ["a.sql"])
    assert (refused.value.subject, refused.value.status) == (str(tool), 126)


def test_a_single_start_is_the_tool_s_own_status_and_output(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`run` starts it once: its words through, its status returned."""
    command = [support.tool("sh"), "-c", "echo said; exit 3"]
    assert tool_run.run(command) == 3
    assert capfd.readouterr() == ("said\n", "")


def test_a_single_start_is_given_its_input_and_its_environment(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The bytes handed to `run` are the tool's standard input, `env` its own."""
    command = [support.tool("sh"), "-c", 'read -r line; echo "$OWN $line"']
    env = support.environment(OWN="mine")
    assert tool_run.run(command, env, stdin=b"handed\n") == 0
    assert capfd.readouterr() == ("mine handed\n", "")


def test_a_single_start_a_signal_ends_is_128_and_its_number() -> None:
    """As the shell reads it: SIGTERM's 15 is 143."""
    assert tool_run.run([support.tool("sh"), "-c", "kill -TERM $$"]) == 143


def test_a_tool_not_found_names_the_environment_file_the_tree_lacks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The refusal's detail (#3589); one found and not executable has none."""
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    as_task("lint:python")
    tool = tmp_path / "ruff"
    with pytest.raises(findings.RefusedError) as absent:
        tool_run.run([str(tool)])
    lacks = (support.lacks("python"),)
    assert (absent.value.detail, absent.value.status) == (lacks, 127)
    tool.touch(0o644)
    with pytest.raises(findings.RefusedError) as inert:
        tool_run.run([str(tool)])
    assert (inert.value.detail, inert.value.status) == ((), 126)


def test_a_single_start_not_on_path_is_the_task_s_127(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One line, named by the task that started it, and 127; no traceback."""
    as_task("lint:trivy")
    tool = str(tmp_path / "no-such-tool")
    assert launcher.ended(lambda: tool_run.run([tool, "fs"])) == 127
    assert capfd.readouterr() == (
        "",
        f"lint:trivy: {tool}: No such file or directory\n",
    )


def test_a_single_start_that_cannot_run_is_refused_as_126(tmp_path: Path) -> None:
    """Not executable: the same refusal, and 126."""
    tool = tmp_path / "tool"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o644)
    with pytest.raises(findings.RefusedError, match=r"^Permission denied$") as refused:
        tool_run.run([str(tool)])
    assert (refused.value.subject, refused.value.status) == (str(tool), 126)


def test_a_tool_s_own_127_does_not_stop_the_invocations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a tool that cannot start ends the run; its own 127 is a status."""
    monkeypatch.setattr(tool_run, "capacity", lambda _env: 0)
    record = tmp_path / "record"
    command = [support.tool("sh"), "-c", f'echo "$1" >> {record}; exit 127', "t"]
    assert tool_run.over(command, ["a", "b", "c"]) == 127
    assert record.read_text() == "a\nb\nc\n"


@pytest.mark.parametrize(
    ("status", "reported"),
    [
        pytest.param(0, 1, id="a pass"),
        pytest.param(1, 1, id="findings"),
        pytest.param(2, 2, id="findings by another status"),
    ],
)
def test_a_tool_that_judged_is_no_refusal(status: int, reported: int) -> None:
    """A pass, or the status the tool reports findings by (#3995)."""
    assert tool_run.unjudged("tool", status, reported) is None


@pytest.mark.parametrize("subject", ["", "a/b"])
def test_a_tool_that_did_not_judge_is_a_refusal_with_its_status(subject: str) -> None:
    """1 too, where findings have another; on what it was run on, if said."""
    refusal = tool_run.unjudged("tool", 1, 2, subject=subject)
    assert refusal is not None
    assert (str(refusal), refusal.subject, refusal.status) == (
        "tool exited 1: it could not judge every file, and says why above",
        subject,
        1,
    )
    unnamed = tool_run.unjudged("tool", 3, 1)
    assert unnamed is not None
    assert (unnamed.subject, unnamed.status) == ("", 3)


def test_on_windows_the_command_runs_and_its_status_is_this_process_s(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No exec there: a child, waited for, given the environment (#3303)."""
    command = [support.tool("sh"), "-c", 'echo "$OWN"; exit 3']
    monkeypatch.setattr(sys, "platform", "win32")
    print("before")
    with pytest.raises(SystemExit) as ended:
        tool_run.become(command, support.environment(OWN="mine"))
    assert ended.value.code == 3
    assert capfd.readouterr() == ("before\nmine\n", "")


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_a_command_that_cannot_be_started_is_refused_on_windows_as_elsewhere(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's reason, the command named, and a shell's 127."""
    monkeypatch.setattr(sys, "platform", platform)
    command = str(tmp_path / "no-such-command")
    with pytest.raises(
        findings.RefusedError, match=r"^No such file or directory$"
    ) as refused:
        tool_run.become([command])
    assert (refused.value.subject, refused.value.status) == (command, 127)


def test_what_was_printed_is_out_before_the_process_is_the_command(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An exec drops what Python still holds, so both streams go first."""
    seen: list[object] = []

    def execd(*given: object) -> None:
        seen.extend([given, capfd.readouterr()])
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "execvpe", execd)
    print("out")
    sys.stderr.write("err")
    with pytest.raises(findings.RefusedError, match=r"^Permission denied$"):
        tool_run.become(["tool", "one"], {"OWN": "mine"})
    assert seen == [("tool", ["tool", "one"], {"OWN": "mine"}), ("out\n", "err")]
