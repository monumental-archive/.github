"""An in-process stand-in for `subprocess.run`, answering from the row (#3651).

A property runs its test hundreds of times, thousands in the deep tests,
so a program planted on PATH costs it a process an example. Here the row
answers each call itself, and nothing is started:

    def answer(call: programs.Call) -> programs.Answer:
        return programs.Answer(status, stdout)

    with programs.standing_in(answer) as calls:
        ...

What it answers is given to the caller as `subprocess.run` gives it:
captured or not, as bytes or as text, written to the file handed over as
`stdout`, and raised as `CalledProcessError` where the caller checks.
What no process can be started with is refused as the real one refuses
it: a NUL or a lone surrogate in an argument or in the environment.
Output nobody captures is dropped. A keyword it does not know is a
`TypeError`, so a call it would answer wrongly is red.

`pinned.tool` and `pinned.toolchain` name each program by its own name
while it stands, so a call is read as `gh ...` whatever is installed.
Only `subprocess.run` is stood in for: a caller of `Popen` starts one.
"""

import contextlib
import io
import os
import subprocess
from typing import IO, TYPE_CHECKING, NamedTuple, TypedDict, Unpack

import pytest

from belt import pinned

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path


class Call(NamedTuple):
    """One program started: what it was given."""

    argv: list[str]
    stdin: bytes | None
    cwd: str | Path | None
    env: Mapping[str, str] | None


class Answer(NamedTuple):
    """What a program did: its exit status and its two outputs."""

    status: int = 0
    stdout: bytes = b""
    stderr: bytes = b""


type Handle = int | IO[bytes] | IO[str] | None
type Output = str | bytes | None


class Options(TypedDict, total=False):
    """The keywords of `subprocess.run` it answers by."""

    input: str | bytes | None
    stdout: Handle
    stderr: Handle
    capture_output: bool
    check: bool
    cwd: str | Path | None
    env: Mapping[str, str] | None
    text: bool
    encoding: str | None
    errors: str | None


def startable(words: Sequence[str]) -> None:
    """Refuse what no process can be started with, as `subprocess` does.

    `os.fsencode` refuses a lone surrogate no file name decodes to.

    Raises:
        ValueError: a word holds a NUL.

    """
    if any(b"\0" in os.fsencode(word) for word in words):
        msg = "embedded null byte"
        raise ValueError(msg)


def routed(said: bytes, handle: Handle) -> bytes | None:
    """Send one output where the caller asked for it.

    Returns:
        The bytes, where the caller captures them; None where they went
        to its file, or nowhere.

    """
    if handle == subprocess.PIPE:
        return said
    if not isinstance(handle, int | None):
        with open(handle.fileno(), "wb", closefd=False) as out:
            out.write(said)
    return None


def read(raw: bytes | None, options: Options) -> Output:
    """Give captured bytes as the caller asked for them.

    Returns:
        Their text, its line breaks as Python reads them, where the caller
        asked for text; else the bytes, or None for none captured.

    """
    encoding, errors = options.get("encoding"), options.get("errors")
    if raw is None or not (options.get("text") or encoding or errors):
        return raw
    return io.TextIOWrapper(io.BytesIO(raw), encoding=encoding, errors=errors).read()


class Programs:
    """The stand-in: it answers each call, and keeps it."""

    def __init__(self, answer: Callable[[Call], Answer]) -> None:
        """Take the row's answers."""
        self.answer = answer
        self.calls: list[Call] = []

    def run(
        self, args: Sequence[str], **options: Unpack[Options]
    ) -> subprocess.CompletedProcess[Output]:
        """Answer one call as `subprocess.run` answers it.

        Returns:
            The finished process.

        Raises:
            TypeError: a keyword the stand-in does not answer by.
            CalledProcessError: the status is not 0 and the caller checks it.

        """
        unknown = options.keys() - Options.__optional_keys__
        if unknown:
            msg = f"the stand-in for subprocess.run knows no {', '.join(unknown)}"
            raise TypeError(msg)
        argv, env, given = list(args), options.get("env"), options.get("input")
        startable([*argv, *(f"{name}={value}" for name, value in (env or {}).items())])
        stdin = given.encode() if isinstance(given, str) else given
        call = Call(argv, stdin, options.get("cwd"), env)
        self.calls.append(call)
        status, said, erred = self.answer(call)
        stdout, stderr = options.get("stdout"), options.get("stderr")
        if stderr == subprocess.STDOUT:
            said, erred = said + erred, b""
        if options.get("capture_output"):
            stdout = stderr = subprocess.PIPE
        out = read(routed(said, stdout), options)
        err = read(routed(erred, stderr), options)
        if options.get("check") and status:
            raise subprocess.CalledProcessError(status, argv, out, err)
        return subprocess.CompletedProcess(argv, status, out, err)


def by_name(program: str, _pin: str = "") -> str:
    """Name a pinned program by its own name.

    Returns:
        The name.

    """
    return program


@contextlib.contextmanager
def standing_in(answer: Callable[[Call], Answer]) -> Generator[list[Call]]:
    """Answer every `subprocess.run` from `answer` while the block runs.

    Yields:
        The calls made, in order, as they are made.

    """
    programs = Programs(answer)
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(subprocess, "run", programs.run)
        patched.setattr(pinned, "tool", by_name)
        patched.setattr(pinned, "toolchain", by_name)
        yield programs.calls
