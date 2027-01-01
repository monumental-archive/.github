"""One call of a command, ended as the launcher ends it, for a property.

A property cannot take pytest's `capfd` and `monkeypatch`: they are set up
once for all the examples it draws. So it ends a command here (#3686):

    said = ended("lint:biome", lambda: biome.main(["lint"]))
    assert (said.status, said.out, said.err) == (0, ..., "")

A refusal is written and ended as in production; any other exception
leaves the call, and fails the property. The streams are what Python's own
are in a job: standard output writes a file name that is not UTF-8 as its
bytes and refuses any other surrogate, and standard error escapes both.

A function or an object that prints with no launcher round it is called
through `captured`, which gives what it returned beside the same two streams:

    got = captured(lambda: step_output.named(text, NAMES))
    assert (got.returned, got.out) == (..., ...)

Each line is given as the command said it, never as the log holds it
(#3975): `as_said` stands the text itself in for what
belt/workflow_command.py escapes of it. So an expectation is the plain
text, and a workflow command is `::<command> <properties>::<message>` with
its message as said. How a line is escaped is held once, by
tests/unit/test_workflow_command.py and tests/unit/prop_workflow_command.py.
"""

import contextlib
import io
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import launcher, workflow_command

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


class Ended(NamedTuple):
    """How a command ended, and what it said."""

    status: int
    out: str
    err: str


class Captured[T](NamedTuple):
    """What a call returned, and what it wrote."""

    returned: T
    out: str
    err: str


def stream(errors: str) -> io.TextIOWrapper:
    """Make a UTF-8 stream over bytes that are kept, its line ends as written.

    Returns:
        The stream.

    """
    return io.TextIOWrapper(
        io.BytesIO(), encoding="utf-8", errors=errors, newline="", write_through=True
    )


def kept(written: io.TextIOWrapper) -> str:
    """Read a stream from its start.

    Returns:
        All that was written to it.

    """
    written.seek(0)
    return written.read()


@contextlib.contextmanager
def as_said() -> Generator[None]:
    """Have the writer print each text as it is given one, for a block.

    A character UTF-8 cannot carry is still written as its escape: that is
    what a stream takes, and no form of the log's.

    Yields:
        Nothing: what is printed in the block is what was said.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(workflow_command, "plain", workflow_command.encodable)
        patched.setattr(workflow_command, "escape_data", str)
        patched.setattr(workflow_command, "escape_property", str)
        yield


def captured[T](call: Callable[[], T]) -> Captured[T]:
    """Make one call, its two streams kept.

    Returns:
        What it returned, and each stream.

    """
    out, err = stream("surrogateescape"), stream("backslashreplace")
    with (
        as_said(),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        returned = call()
    return Captured(returned, kept(out), kept(err))


def ended(task: str, call: Callable[[], int | None]) -> Ended:
    """End one call as `task`, its findings printed and recorded nowhere.

    Returns:
        Its status and both streams.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("MISE_TASK_NAME", task)
        patched.setenv("ORG_FINDINGS", "")
        return Ended(*captured(lambda: launcher.ended(call)))
