"""tests/support/answering.py answers as `subprocess` does (#3689).

A row that a real program can show makes one call twice, of a real `sh`
and of the stand-in told what that `sh` prints, and holds what the caller
sees alike: a stand-in that differed would have every property that uses
it hold a world of its own.
"""

import io
import os
import subprocess
import sys
from typing import IO, TYPE_CHECKING, NamedTuple, Unpack

import pytest

from belt import pinned, workflow_command
from tests.support.answering import (
    Answer,
    Call,
    Running,
    Starting,
    Tools,
    answering,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SAYS = ["sh", "-c", "printf 'a\\r\\nb\\377\\n'; printf 'bad\\n' >&2; exit 3"]
SAID = Answer(3, b"a\r\nb\xff\n", b"bad\n")


def answer(call: Call) -> Answer:
    """Answer as each row's `sh` does: SAYS its words, any other nothing.

    Returns:
        The answer.

    """
    return SAID if call.argv == SAYS else Answer()


def twice[T](call: Callable[[], T]) -> T:
    """Make one call for real, then in a block, and hold the two alike.

    Returns:
        What both gave.

    """
    real = call()
    with answering(answer):
        assert call() == real
    return real


class Seen(NamedTuple):
    """What a caller sees of a command: its end, and what it captured."""

    argv: object
    status: int | None
    out: object
    err: object
    raised: str = ""


def ran(argv: list[str], **options: Unpack[Running]) -> Seen:
    """Make one call of whatever `subprocess.run` is now.

    Returns:
        What the caller sees, an error it is raised by its kind and words.

    """
    try:
        done: subprocess.CompletedProcess[object] = subprocess.run(argv, **options)
    except subprocess.CalledProcessError as failed:
        out: object = failed.stdout
        err: object = failed.stderr
        return Seen(failed.cmd, failed.returncode, out, err, "checked")
    except (TypeError, ValueError, AttributeError) as refused:
        return Seen(argv, None, None, None, f"{type(refused).__name__}: {refused}")
    return Seen(done.args, done.returncode, done.stdout, done.stderr)


@pytest.mark.parametrize("check", [False, True])
@pytest.mark.parametrize(
    "options",
    [
        Running(capture_output=True),
        Running(capture_output=True, errors="replace"),
        Running(capture_output=True, encoding="latin-1"),
        Running(capture_output=True, text=True, errors="surrogateescape"),
        Running(stdout=subprocess.PIPE, stderr=subprocess.DEVNULL),
        Running(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace"),
        Running(stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True),
        Running(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
    ],
)
def test_a_command_is_captured_merged_or_discarded(
    options: Running, *, check: bool
) -> None:
    """Bytes or text, and raised where the caller checks, for either alike."""
    seen = twice(lambda: ran(SAYS, **options | Running(check=check)))
    assert (seen.status, seen.raised) == (SAID.status, "checked" if check else "")


@pytest.mark.parametrize("check", [False, True])
def test_text_that_does_not_decode_raises_where_it_is_read(*, check: bool) -> None:
    """Checked or not: the decoding is before the check, as the real one's."""
    seen = twice(lambda: ran(SAYS, capture_output=True, text=True, check=check))
    assert seen.raised.startswith("UnicodeDecodeError: 'utf-8' codec")


@pytest.mark.parametrize(
    ("argv", "options", "refusal"),
    [
        (["sh", "a\0"], Running(), "ValueError: embedded null byte"),
        (["true"], Running(env={"N": "a\0"}), "ValueError: embedded null byte"),
        (["true"], Running(env={"N\0": "a"}), "ValueError: embedded null byte"),
        (["true"], Running(cwd="a\0"), "ValueError: embedded null byte"),
        (["true", "\ud800"], Running(), "UnicodeEncodeError: "),
        (["true"], Running(env={"N": "\ud800"}), "UnicodeEncodeError: "),
        (["true"], Running(cwd="\ud800"), "UnicodeEncodeError: "),
        (
            ["true"],
            Running(env={"A=B": "1"}),
            "ValueError: illegal environment variable name",
        ),
        (["true"], Running(input="a"), "TypeError: a bytes-like object"),
        (
            ["true"],
            Running(input="a", stdout=subprocess.PIPE),
            "TypeError: memoryview: a bytes-like object",
        ),
        (["true"], Running(input=b"a", text=True), "TypeError: write() argument"),
        (
            ["true"],
            Running(input=b"a", text=True, stderr=subprocess.PIPE),
            "AttributeError: 'bytes' object",
        ),
        (["true"], Running(input="\ud800", text=True), "UnicodeEncodeError: "),
        (
            ["true"],
            Running(capture_output=True, stdout=subprocess.PIPE),
            "ValueError: stdout and stderr arguments may not be used",
        ),
        (
            ["true"],
            Running(input=b"", stdin=subprocess.DEVNULL),
            "ValueError: stdin and input arguments may not both be used.",
        ),
        (["true"], Running(capture_output=True, stdout=None), ""),
        (["true", "\udc80"], Running(), ""),
        (["true"], Running(env={"N": "\udc80"}), ""),
        (["true"], Running(input="\udc80", errors="surrogateescape"), ""),
        (["true"], Running(input=None, text=True), ""),
    ],
)
def test_what_starts_nothing_is_refused_in_the_real_ones_words(
    argv: list[str], options: Running, refusal: str
) -> None:
    """A NUL, half a surrogate pair, a bad name, or input of the other kind."""
    seen = twice(lambda: ran(argv, **options))
    assert seen.raised.startswith(refusal)
    assert bool(seen.raised) == bool(refusal)


@pytest.mark.parametrize("name", ["none", "file", ""])
@pytest.mark.parametrize("start", ["run", "Popen"])
def test_a_directory_that_is_not_one_starts_nothing(
    tmp_path: Path, start: str, name: str
) -> None:
    """The system's own error, naming what was given, and no call kept."""
    (tmp_path / "file").touch()
    where = str(tmp_path / name) if name else ""

    def refused() -> tuple[str, str]:
        begin = subprocess.run if start == "run" else subprocess.Popen
        with pytest.raises(OSError, match="Errno") as raised:
            begin(["true"], cwd=where)
        return type(raised.value).__name__, str(raised.value)

    assert repr(where) in twice(refused)[1]
    with answering(answer) as tools:
        refused()
    assert tools.calls == []


@pytest.mark.parametrize("mode", ["r", "rb"])
@pytest.mark.parametrize("start", ["run", "Popen"])
def test_a_file_given_is_read_from_where_it_stands(
    tmp_path: Path, start: str, mode: str
) -> None:
    """By its name or its number, and the file stands at its end after."""
    path = tmp_path / "given"
    path.write_bytes(b"passed\nleft \xff")

    def read(handle: IO[bytes] | IO[str] | int) -> bytes:
        if start == "run":
            done = subprocess.run(["cat"], stdin=handle, stdout=subprocess.PIPE)
            return done.stdout
        with subprocess.Popen(["cat"], stdin=handle, stdout=subprocess.PIPE) as run:
            return b"".join(run.stdout or ())

    def seen() -> list[tuple[bytes, int]]:
        out: list[tuple[bytes, int]] = []
        for by_number in (False, True):
            with path.open(mode) as given:
                os.lseek(given.fileno(), len(b"passed\n"), os.SEEK_SET)
                printed = read(given.fileno() if by_number else given)
                out.append((printed, os.lseek(given.fileno(), 0, os.SEEK_CUR)))
        return out

    real = seen()
    with answering(lambda call: Answer(out=given_to(call))):
        assert seen() == real
    assert real == [(b"left \xff", path.stat().st_size)] * 2


def given_to(call: Call) -> bytes:
    """Take a call's input as the bytes a program reads.

    Returns:
        The bytes; a call with none is the row's mistake.

    """
    assert isinstance(call.stdin, bytes)
    return call.stdin


def test_no_input_is_an_empty_one() -> None:
    """DEVNULL ends at once for a program that reads."""

    def read() -> bytes:
        return subprocess.run(
            ["cat"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE
        ).stdout

    real = read()
    with answering(lambda call: Answer(out=given_to(call))):
        assert read() == real == b""


def test_a_pipe_given_is_never_read() -> None:
    """Its writer can be the test itself, which would wait for ever."""
    out, into = os.pipe()
    with os.fdopen(out, "rb") as reader, os.fdopen(into, "wb") as writer:
        with answering(answer) as tools:
            subprocess.Popen(["cat"], stdin=reader).wait()
            subprocess.run(["cat"], stdin=out)
        writer.write(b"kept")
        writer.close()
        assert reader.read() == b"kept"
    assert [call.stdin for call in tools.calls] == [None, None]


def test_a_pipe_asked_for_is_refused() -> None:
    """A call it would answer wrongly is red, as an unknown keyword is."""
    with answering(answer), pytest.raises(TypeError, match="knows no stdin=PIPE"):
        subprocess.Popen(["cat"], stdin=subprocess.PIPE)


def test_a_command_that_has_ended_is_not_killed() -> None:
    """Its own status stays, as the real one leaves it."""

    def ended() -> tuple[int, int | None]:
        run = subprocess.Popen(
            SAYS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        status = run.wait()
        run.kill()
        return status, run.returncode

    assert twice(ended) == (SAID.status, SAID.status)


@pytest.mark.parametrize("mode", ["w", "wb"])
@pytest.mark.parametrize("merged", [False, True])
def test_a_file_handed_over_is_written_where_it_stands(
    tmp_path: Path, mode: str, *, merged: bool
) -> None:
    """By either call, both outputs where they are merged, by name or by number."""

    def written() -> list[bytes]:
        log = tmp_path / "log"
        texts: list[bytes] = []
        for start in ("run", "Popen"):
            with log.open(mode) as out:
                err = subprocess.STDOUT if merged else subprocess.DEVNULL
                if start == "run":
                    subprocess.run(SAYS, stdout=out, stderr=err)
                    subprocess.run(SAYS, stdout=out.fileno(), stderr=err)
                else:
                    subprocess.Popen(SAYS, stdout=out, stderr=err).wait()
            texts.append(log.read_bytes())
        return texts

    once = SAID.out + (SAID.err if merged else b"")
    assert twice(written) == [once * 2, once]


@pytest.mark.parametrize(
    "options",
    [
        Starting(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace"),
        Starting(stdout=subprocess.PIPE, stderr=subprocess.DEVNULL),
        Starting(stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="latin-1"),
    ],
)
def test_a_command_beside_the_caller_is_read_line_by_line(options: Starting) -> None:
    """Its streams in the block, and its status after it."""

    def read() -> tuple[object, ...]:
        with subprocess.Popen(SAYS, **options) as run:
            lines: list[object] = [*(run.stdout or ())]
            errors: list[object] = [*(run.stderr or ())]
            before: object = run.returncode
        return lines, errors, before, run.returncode, run.wait()

    *_, before, after, waited = twice(read)
    assert (before, after, waited) == (None, SAID.status, SAID.status)


OWN: list[tuple[Running, str, str]] = [
    (Running(), "a\r\nb\udcff\n", "bad\n"),
    (Running(stderr=subprocess.STDOUT), "a\r\nb\udcff\nbad\n", ""),
    (Running(stdout=2), "", "a\r\nb\\xff\nbad\n"),
    (Running(stdout=1, stderr=1), "a\r\nb\udcff\nbad\n", ""),
]


@pytest.mark.parametrize(("options", "out", "err"), OWN)
def test_what_nobody_takes_reaches_the_blocks_own_streams(
    options: Running, out: str, err: str, capfdbinary: pytest.CaptureFixture[bytes]
) -> None:
    """Between the lines the block prints, as a child's stands in a log."""
    subprocess.run(SAYS, **options)
    real = capfdbinary.readouterr()
    with answering(answer) as tools:
        print("before")
        subprocess.run(SAYS, **options)
        print("after")
    assert (tools.out, tools.err) == (f"before\n{out}after\n", err)
    assert real.out == out.encode(errors="surrogateescape")
    assert real.err == err.replace("\\xff", "\udcff").encode(errors="surrogateescape")


def test_what_the_block_says_is_kept_as_it_was_said() -> None:
    """A line that reads as a command, and a command's own message (#3975)."""
    with answering(answer) as tools:
        workflow_command.say("::notice::a")
        workflow_command.error("a\nb", stream=sys.stderr)
    assert (tools.out, tools.err) == ("::notice::a\n", "::error::a\nb\n")


def test_a_stream_put_in_the_blocks_place_is_the_one_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whatever it is made of, handed over or not, and `tools` keeps none."""
    out, err = io.StringIO(), io.StringIO()
    with answering(answer) as tools:
        monkeypatch.setattr(sys, "stdout", out)
        monkeypatch.setattr(sys, "stderr", err)
        subprocess.run(SAYS)
        subprocess.run(SAYS, stdout=sys.stderr, stderr=sys.stdout)
        monkeypatch.undo()
    assert (out.getvalue(), err.getvalue()) == (
        "a\r\nb\\xff\nbad\n",
        "bad\na\r\nb\\xff\n",
    )
    assert (tools.out, tools.err) == ("", "")


def test_each_call_is_kept_with_what_it_was_given(tmp_path: Path) -> None:
    """The words, the environment, the directory, and the input as it was."""
    with answering(answer, ADDED="1") as tools:
        subprocess.run(
            ["/opt/a", "b"], input="é", cwd=tmp_path, env={"N": "v"}, text=True
        )
        subprocess.run(["c"], input=b"\xff")
        subprocess.Popen(["d"], env={}).wait()
        own = dict(os.environ)
    assert tools.calls == [
        Call(["/opt/a", "b"], {"N": "v"}, str(tmp_path), "é"),
        Call(["c"], own, None, b"\xff"),
        Call(["d"], {}),
    ]
    assert own["ADDED"] == "1"
    assert tools.programs() == ["a", "c", "d"]


def test_a_flags_value_is_the_next_word_or_its_own() -> None:
    """Either spelling; a command without the flag fails the test by name."""
    call = Call(["go", "-o", "x", "--profile=y=z"], {})
    assert (call.after("-o"), call.after("--profile")) == ("x", "y=z")
    with pytest.raises(pytest.fail.Exception, match="has no -v"):
        call.after("-v")


def test_only_a_named_program_is_run_for_real(tmp_path: Path) -> None:
    """With its input, its directory and its environment; the rest are answered."""
    script = 'cat; pwd; printf "%s" "$N"; exit 4'

    def shown() -> Seen:
        return ran(
            ["sh", "-c", script],
            input="é\n",
            text=True,
            capture_output=True,
            cwd=tmp_path,
            env={"N": "v", "PATH": os.environ["PATH"]},
        )

    real = shown()
    with answering(answer, real=["sh"]) as tools:
        assert shown() == real
        with subprocess.Popen(["sh", "-c", "echo hi"], stdout=subprocess.PIPE) as run:
            assert [*(run.stdout or ())] == [b"hi\n"]
        assert ran(["cat"], capture_output=True).out == b""
    assert real.status == 4
    assert tools.programs() == ["sh", "sh", "cat"]


def test_a_program_nothing_answers_fails_the_test_by_name() -> None:
    """Never a real start, and never a silent success."""
    with (
        answering(lambda _call: None),
        pytest.raises(pytest.fail.Exception, match=r"answers nothing for \['sh'\]"),
    ):
        subprocess.run(["sh"])


def test_a_program_that_is_not_there_is_the_answers_to_say() -> None:
    """The real one's error, through the caller that catches it."""

    def absent(call: Call) -> Answer:
        raise FileNotFoundError(2, "No such file or directory", call.argv[0])

    def started() -> str:
        with pytest.raises(FileNotFoundError) as refused:
            subprocess.run(["no-such-program"])
        return str(refused.value)

    real = started()
    with answering(absent):
        assert started() == real


def test_a_keyword_it_does_not_know_is_refused() -> None:
    """A call it would answer wrongly is red, and none is kept."""
    with answering(answer) as tools:
        with pytest.raises(TypeError, match="knows no timeout"):
            subprocess.run(["sh"], timeout=1)
        with pytest.raises(TypeError, match="knows no bufsize"):
            subprocess.Popen(["sh"], bufsize=1)
    assert tools.calls == []


def test_a_pinned_program_is_its_own_name() -> None:
    """Found by no PATH and asked of no mise, in any environment or pin."""
    with answering(answer):
        assert pinned.tool("reuse", "pypi") == "reuse"
        assert pinned.toolchain("cargo", "rust@1.99.1") == "cargo"


def test_everything_is_put_back() -> None:
    """The environment whole, `subprocess` and the pins, a block that raises too."""
    before = dict(os.environ)
    held = (subprocess.run, subprocess.Popen, pinned.tool, pinned.toolchain, sys.stdout)

    def fails(tools: Tools) -> None:
        assert (os.environ["A"], tools.calls) == ("1", [])
        os.environ["B"] = "2"
        del os.environ["PATH"]
        raise InterruptedError

    with pytest.raises(InterruptedError), answering(answer, A="1") as tools:
        fails(tools)
    assert dict(os.environ) == before
    assert held == (
        subprocess.run,
        subprocess.Popen,
        pinned.tool,
        pinned.toolchain,
        sys.stdout,
    )
