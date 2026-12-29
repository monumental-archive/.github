"""One call of a command, ended as the launcher ends it, for a property.

A property cannot take pytest's `capfd` and `monkeypatch`: they are set up
once for all the examples it draws. So it ends a command here (#3686):

    said = ended("lint:biome", lambda: biome.main(["lint"]))
    assert (said.status, said.out, said.err) == (0, ..., "")

A refusal is written and ended as in production; any other exception
leaves the call, and fails the property. The streams are what Python's own
are on a UTF-8 terminal, so a line the job could not print fails here too.
"""

import contextlib
import io
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import launcher

if TYPE_CHECKING:
    from collections.abc import Callable


class Ended(NamedTuple):
    """How a command ended, and what it said."""

    status: int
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


def ended(task: str, call: Callable[[], int | None]) -> Ended:
    """End one call as `task`, its findings printed and recorded nowhere.

    Returns:
        Its status and both streams.

    """
    out, err = stream("strict"), stream("backslashreplace")
    with (
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        patched.setenv("MISE_TASK_NAME", task)
        patched.setenv("ORG_FINDINGS", "")
        status = launcher.ended(call)
    return Ended(status, kept(out), kept(err))
