"""The programs a block starts, answered in this process (#3689).

A property runs its test hundreds of times, so a program planted on PATH
costs it a process an example. Here `subprocess.run` and
`subprocess.Popen` are stood in for the length of a block, and the block's
own function says what each command prints and how it ends:

    def answer(call: Call) -> Answer | None:
        return Answer(1, err=b"no") if call.program == "cargo" else None

    with answering(answer, real=["git"], CI="1") as tools:
        ...                         # the code under test
    assert tools.programs() == ["cargo"]

What it answers reaches the caller as `subprocess` gives it: captured or
not, bytes or text, written to the file handed over, merged, discarded, and
raised where the caller checks. What no process can be started with is
refused as the real one refuses it, and a keyword neither knows is a
`TypeError`, so a call this would answer wrongly is red. Output nobody
takes reaches the block's own two streams, kept as `tools.out` and
`tools.err`. They hold each line the block prints as it was said, never as
the log holds it (tests/support/ended.py, `as_said`).

A command the function answers None to is the test's failure, by name, and
never a real start. A program named in `real` is run for real, and never
asked of the function; one that is not installed is the function's to say,
by raising `FileNotFoundError`. `pinned.tool` and `pinned.toolchain` name
each program by its own name. The variables given are added to the block's
environment, which is put back whole after it.
"""

import contextlib
import io
import os
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Self, TextIO, TypedDict, Unpack

import pytest

from belt import pinned
from tests.support.ended import as_said, kept, stream

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Mapping, Sequence

RUN, POPEN = subprocess.run, subprocess.Popen

type Handle = int | IO[bytes] | IO[str] | None
type Printed = bytes | str | None


@dataclass(frozen=True)
class Call:
    """One command started: its words, and what it was started with."""

    argv: list[str]
    # The environment it has, the block's own where the caller gave none.
    env: dict[str, str]
    cwd: str | None = None
    # The input as the caller gave it, or what a file given has left. None for
    # a pipe: its writer can be the test, so it is never read here.
    stdin: bytes | str | None = None

    @property
    def program(self) -> str:
        """Name the program, whatever path it was started by."""
        return Path(self.argv[0]).name

    def after(self, flag: str) -> str:
        """Take the word after a flag, or the value of `flag=value`.

        Returns:
            The value. A command without the flag is the test's failure.

        """
        for at, word in enumerate(self.argv):
            if word == flag:
                return self.argv[at + 1]
            if word.startswith(f"{flag}="):
                return word.removeprefix(f"{flag}=")
        pytest.fail(f"{self.argv} has no {flag}")


@dataclass(frozen=True)
class Answer:
    """How a command ends, and what it prints."""

    status: int = 0
    out: bytes = b""
    err: bytes = b""


class Starting(TypedDict, total=False):
    """The keywords of `subprocess.Popen` it answers by."""

    stdin: Handle
    stdout: Handle
    stderr: Handle
    cwd: str | Path | None
    env: Mapping[str, str] | None
    text: bool
    encoding: str | None
    errors: str | None


class Running(Starting, total=False):
    """The keywords of `subprocess.run` it answers by."""

    input: bytes | str | None
    capture_output: bool
    check: bool


def known(options: Starting, names: frozenset[str]) -> None:
    """Refuse a keyword the stand-in does not answer by.

    Raises:
        TypeError: there is one, named.

    """
    unknown = sorted(options.keys() - names)
    if unknown:
        raise TypeError(f"the stand-in for subprocess knows no {', '.join(unknown)}")


def startable(call: Call) -> None:
    """Refuse what no process can be started with, as `subprocess` does.

    `os.fsencode` refuses a lone surrogate no file name decodes to.

    Raises:
        ValueError: a NUL in a word, a variable or the directory, or a
            variable's name that holds `=`.

    """
    if any("=" in name for name in call.env):
        raise ValueError("illegal environment variable name")
    words = [*call.argv, *call.env, *call.env.values(), call.cwd or ""]
    if any(b"\0" in os.fsencode(word) for word in words):
        raise ValueError("embedded null byte")


def reached(cwd: str) -> None:
    """Refuse a directory no program can be started in, as `subprocess` does.

    The system's error names it: one that is not there, or is no directory.
    """
    os.scandir(cwd).close()


def left_in(handle: Handle) -> bytes | None:
    """Read what a program would of the standard input it is given.

    A file is read from where it stands, past what Python holds, and stands
    at its end after, as when a program reads it.

    Returns:
        The bytes, none of them for DEVNULL; None where nothing is given,
        and for a pipe.

    Raises:
        TypeError: the caller asks for a pipe to write to.

    """
    if handle is None:
        return None
    if handle == subprocess.DEVNULL:
        return b""
    number = handle if isinstance(handle, int) else handle.fileno()
    if number == subprocess.PIPE:
        raise TypeError("the stand-in for subprocess knows no stdin=PIPE")
    if not stat.S_ISREG(os.fstat(number).st_mode):
        return None
    with open(number, "rb", closefd=False) as file:
        return file.read()


def is_text(options: Starting) -> bool:
    """Say whether the caller asked for text, by any keyword that does.

    Returns:
        True where its streams are text.

    """
    return bool(options.get("text") or options.get("encoding") or options.get("errors"))


def taken(given: bytes | str, options: Starting) -> None:
    """Refuse an input that is not of the kind the caller's streams are.

    The real one writes the input to the program itself where it captures
    nothing, and hands it on beside the captured streams where it does, so
    the two refuse it differently.

    Raises:
        TypeError: it is of the other kind.
        AttributeError: bytes where the streams are text, one captured.

    """
    encoding, errors = options.get("encoding"), options.get("errors")
    captures = subprocess.PIPE in {options.get("stdout"), options.get("stderr")}
    if isinstance(given, str):
        if is_text(options):
            given.encode(encoding or "utf-8", errors or "strict")
            return
        wanted = "a bytes-like object is required, not 'str'"
        raise TypeError(f"memoryview: {wanted}" if captures else wanted)
    if is_text(options):
        if captures:
            raise AttributeError("'bytes' object has no attribute 'encode'")
        raise TypeError("write() argument must be str, not bytes")


def reader(printed: bytes, options: Starting) -> IO[bytes] | IO[str]:
    """Open what a command printed as the caller asked to read it.

    Returns:
        The stream: text with universal newlines, or bytes.

    """
    if not is_text(options):
        return io.BytesIO(printed)
    return io.TextIOWrapper(
        io.BytesIO(printed),
        encoding=options.get("encoding"),
        errors=options.get("errors"),
    )


def said(printed: bytes, stream: TextIO) -> None:
    """Write what a command printed to one of the block's own streams."""
    if isinstance(stream, io.TextIOWrapper):
        stream.flush()
        stream.buffer.write(printed)
        stream.buffer.flush()
    else:
        stream.write(printed.decode(errors="backslashreplace"))


def routed(printed: bytes, handle: Handle, own: int) -> bytes | None:
    """Send one output where the caller asked for it.

    `own` is the standard stream it reaches where the caller said nothing:
    1 or 2, each the block's, whatever that is at the time.

    Returns:
        The output where the caller captures it, else None.

    """
    if handle == subprocess.PIPE:
        return printed
    to = own if handle is None else handle
    if to in {1, sys.stdout}:
        said(printed, sys.stdout)
    elif to in {2, sys.stderr}:
        said(printed, sys.stderr)
    elif to != subprocess.DEVNULL:
        # As a child writes: where the file stands, past what Python holds.
        number = to if isinstance(to, int) else to.fileno()
        with open(number, "wb", closefd=False) as file:
            file.write(printed)
    return None


def outputs(ended: Answer, options: Starting) -> tuple[bytes | None, bytes | None]:
    """Send both outputs, the second into the first where the caller merges them.

    Returns:
        What the caller captures of each.

    """
    out, err = options.get("stdout"), options.get("stderr")
    if err == subprocess.STDOUT:
        return routed(ended.out + ended.err, out, 1), None
    return routed(ended.out, out, 1), routed(ended.err, err, 2)


class Started:
    """A command started beside the caller, as `subprocess.Popen` gives one.

    It has ended and printed all it prints; `returncode` is None until the
    caller waits, as the real one's is.
    """

    def __init__(self, ended: Answer, options: Starting) -> None:
        """Send its outputs, and keep the ones the caller reads."""
        self.status = ended.status
        self.returncode: int | None = None
        out, err = outputs(ended, options)
        self.stdout = None if out is None else reader(out, options)
        self.stderr = None if err is None else reader(err, options)

    def wait(self) -> int:
        """Wait for its end.

        Returns:
            Its status.

        """
        self.returncode = self.status
        return self.status

    def kill(self) -> None:
        """Pass over it: it has ended, and the real one leaves that alone."""

    def __enter__(self) -> Self:
        """Give the command to the block.

        Returns:
            Itself.

        """
        return self

    def __exit__(self, *_: object) -> None:
        """Wait for its end, as the block's does."""
        self.wait()


@dataclass
class Tools:
    """The commands started in a block, and what reached its two streams."""

    answer: Callable[[Call], Answer | None]
    real: Collection[str] = ()
    calls: list[Call] = field(default_factory=list[Call])
    # The streams as Python's own are in a job.
    stdout: io.TextIOWrapper = field(default_factory=lambda: stream("surrogateescape"))
    stderr: io.TextIOWrapper = field(default_factory=lambda: stream("backslashreplace"))

    @property
    def out(self) -> str:
        """Read what reached standard output."""
        return kept(self.stdout)

    @property
    def err(self) -> str:
        """Read what reached standard error."""
        return kept(self.stderr)

    def programs(self) -> list[str]:
        """Name each program started, in order.

        Returns:
            The names.

        """
        return [call.program for call in self.calls]

    def ended(
        self, argv: Sequence[str], options: Starting, given: bytes | str | None = None
    ) -> Answer:
        """Keep a command, and learn how it ends.

        Returns:
            The function's answer, or a real start's. None of either is
            the test's failure.

        """
        where, env = options.get("cwd"), options.get("env")
        call = Call(
            [os.fspath(word) for word in argv],
            dict(os.environ if env is None else env),
            None if where is None else os.fspath(where),
            left_in(options.get("stdin")) if given is None else given,
        )
        startable(call)
        if call.cwd is not None:
            reached(call.cwd)
        if given is not None:
            taken(given, options)
        self.calls.append(call)
        if call.program in self.real:
            return started(call)
        answer = self.answer(call)
        if answer is None:
            pytest.fail(f"the test answers nothing for {call.argv}")
        return answer

    def run(
        self, args: Sequence[str], **options: Unpack[Running]
    ) -> subprocess.CompletedProcess[Printed]:
        """Stand in for `subprocess.run`.

        Returns:
            The finished command.

        Raises:
            ValueError: a stream is named beside `capture_output`, or
                `stdin` beside `input`.
            CalledProcessError: the status is not 0, and the caller checks.

        """
        known(options, Running.__optional_keys__)
        if None not in {options.get("input"), options.get("stdin")}:
            raise ValueError("stdin and input arguments may not both be used.")
        if options.get("capture_output"):
            if options.get("stdout") is not None or options.get("stderr") is not None:
                raise ValueError(
                    "stdout and stderr arguments may not be used with capture_output."
                )
            options["stdout"] = options["stderr"] = subprocess.PIPE
        ended = self.ended(args, options, options.get("input"))
        out, err = (
            None if printed is None else reader(printed, options).read()
            for printed in outputs(ended, options)
        )
        if options.get("check") and ended.status:
            raise subprocess.CalledProcessError(ended.status, args, out, err)
        return subprocess.CompletedProcess(args, ended.status, out, err)

    def popen(self, args: Sequence[str], **options: Unpack[Starting]) -> Started:
        """Stand in for `subprocess.Popen`.

        Returns:
            The command.

        """
        known(options, Starting.__optional_keys__)
        return Started(self.ended(args, options), options)


def started(call: Call) -> Answer:
    """Run a command for real.

    Returns:
        How it ended.

    """
    given = call.stdin.encode() if isinstance(call.stdin, str) else call.stdin
    with pytest.MonkeyPatch.context() as patched:
        # The real `run` starts its command through the module's `Popen`.
        patched.setattr(subprocess, "Popen", POPEN)
        done = RUN(
            call.argv, input=given, capture_output=True, cwd=call.cwd, env=call.env
        )
    return Answer(done.returncode, done.stdout, done.stderr)


def by_name(program: str, _of: str = "") -> str:
    """Name a pinned program by its own name.

    Returns:
        The name.

    """
    return program


@contextlib.contextmanager
def answering(
    answer: Callable[[Call], Answer | None],
    *,
    real: Collection[str] = (),
    **env: str,
) -> Generator[Tools]:
    """Answer every command started in the block, `env` added to its environment.

    Yields:
        The commands started, and what reached the block's streams.

    """
    tools = Tools(answer, real)
    # Put back whole: the block may set or remove a variable of its own.
    saved = dict(os.environ)
    try:
        with (
            pytest.MonkeyPatch.context() as patched,
            as_said(),
            contextlib.redirect_stdout(tools.stdout),
            contextlib.redirect_stderr(tools.stderr),
        ):
            os.environ.update(env)
            patched.setattr(subprocess, "run", tools.run)
            patched.setattr(subprocess, "Popen", tools.popen)
            patched.setattr(pinned, "tool", by_name)
            patched.setattr(pinned, "toolchain", by_name)
            yield tools
    finally:
        os.environ.clear()
        os.environ.update(saved)
