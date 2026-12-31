"""Two standard-library values, typed where typeshed leaves them `Any` (#1676).

Under `mise/mypy.ini` almost every helper meets two values that are not
parsed documents and still arrive as `Any`: a regular expression's group
(typeshed types a group that did not take part as `Any`) and standard
input (`sys.stdin` is `TextIO | Any`). Each is read here once, typed,
with no cast, so no helper writes its own reader.

- `group(match, group)`: the group's text by its span, or None for a
  group that did not take part: for a group that may be absent (one
  under `?` or `*`, or in an alternation). For `findall` or `groups`, a
  helper iterates `finditer` and calls `group`.
- `required(match, group)`: the text of a group the pattern guarantees
  (group 0, or one under no `?`, `*` or alternation), as a plain str;
  a group that did not take part is a wrong pattern, refused by name
  (#2431).
- `stdin_bytes()`: all of standard input, as the bytes the process was
  given, refusing by name a process started without one. Its reader
  decodes them itself (a document's loader, a list of file names). A
  stream that carries text only (a test's `io.StringIO`) is its text,
  encoded.

Stdlib and the refusal (`belt/findings.py`) only; a module of the belt
package, imported as `from belt import typed_std` (#2177).
"""

import io
import sys
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    import re


NO_STDIN = "no standard input: the process was started without one"


class AbsentGroupError(LookupError):
    """A group the pattern was to guarantee did not take part."""


class NoStdinError(findings.RefusedError):
    """The process was started with no standard input to read."""


def group(match: re.Match[str], group: int | str = 0) -> str | None:
    """Read one group of a match by its span.

    Returns:
        The group's text, or None when the group did not take part.

    """
    start, end = match.span(group)
    if start < 0:
        return None
    return match.string[start:end]


def required(match: re.Match[str], group: int | str = 0) -> str:
    """Read one group the pattern guarantees.

    Returns:
        The group's text.

    Raises:
        AbsentGroupError: the group did not take part, which only a
            pattern that does not guarantee it can cause.

    """
    start, end = match.span(group)
    if start < 0:
        raise AbsentGroupError(
            f"group {group!r} of {match.re.pattern!r} did not take part:"
            " the pattern does not guarantee it"
        )
    return match.string[start:end]


def stdin_bytes() -> bytes:
    """Read all of standard input, as bytes.

    Returns:
        The bytes, from the stream's own descriptor; a stream that
        carries text only gives its text, encoded.

    Raises:
        NoStdinError: the process has no standard input.

    """
    stream: object = sys.stdin
    if isinstance(stream, io.TextIOWrapper):
        # From the stream's own descriptor: typeshed types the wrapper's
        # buffer as `Any`.
        with (
            open(
                stream.fileno(),
                "rb",
                closefd=False,  # pragma: no mutate -- open reads closefd for its truth, and None is false: the descriptor stays open either way
            ) as raw
        ):
            return raw.read()
    if isinstance(stream, io.TextIOBase):
        return stream.read().encode()
    raise NoStdinError(NO_STDIN)
