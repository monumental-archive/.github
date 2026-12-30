"""The one reader of a belt command's inputs (#2909).

A command reads each input its step states through here, once, and
hands the value on: the check and the read are one call, so no name is
checked in one place and read in another, and a name not set is never a
`KeyError`. The refusal is one sentence, `<NAME> must be set`, with its
reason in brackets where the site has one.

Which call a name takes is decided by the step that runs the command,
the workflow or task file that states the name:

- every step states it and it cannot be empty: `required`;
- every step states it and its expression can be empty: `stated`;
- a step does not state it, or the code has a fallback for it: it is
  optional, and read with `.get`.

A value of more than one line is always such an input, never an argument
(#3859): mise starts a task on Windows through a command line, and a line
end inside an argument does not survive it.

A repository's name, `GITHUB_REPOSITORY` in most steps, is taken apart
by `repository` alone (#3723).

Imported, never run; stdlib only.
"""

import os
from typing import TYPE_CHECKING, NamedTuple

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Mapping


def sentence(name: str, why: str) -> str:
    """Word the refusal of an input not set.

    Returns:
        `<NAME> must be set`, then ` (<why>)` where a reason is given.

    """
    return f"{name} must be set" + (f" ({why})" if why else "")


def required(
    name: str,
    why: str = "",
    *,
    env: Mapping[str, str] | None = None,
    annotate: bool = False,
    status: int = 1,
) -> str:
    """Read an input that is never empty, from `env` or the environment.

    Returns:
        Its value.

    Raises:
        findings.RefusedError: it is unset or empty.

    """
    value = (os.environ if env is None else env).get(name)
    if not value:
        raise findings.RefusedError(
            sentence(name, why), annotate=annotate, status=status
        )
    return value


def stated(
    name: str,
    why: str = "",
    *,
    env: Mapping[str, str] | None = None,
    annotate: bool = False,
    status: int = 1,
) -> str:
    """Read an input that may be stated blank, from `env` or the environment.

    Returns:
        Its value, which may be empty.

    Raises:
        findings.RefusedError: it is unset.

    """
    value = (os.environ if env is None else env).get(name)
    if value is None:
        raise findings.RefusedError(
            sentence(name, why), annotate=annotate, status=status
        )
    return value


class Repository(NamedTuple):
    """A repository's name, in its two halves."""

    owner: str
    name: str


def repository(text: str, *, annotate: bool = False) -> Repository:
    """Take a repository's `owner/name` apart.

    Returns:
        Its two halves, neither of them empty.

    Raises:
        findings.RefusedError: the text is not two halves around one slash.

    """
    owner, _, name = text.partition("/")
    if not owner or not name or "/" in name:
        raise findings.RefusedError(
            f"{text!r} is not a repository's owner/name", annotate=annotate
        )
    return Repository(owner, name)
