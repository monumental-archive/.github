"""The launcher's dispatch (#2177): a command's name to its module's `main`.

`__main__.py`, at the tree's top, calls `launch` (#2743): the tree is
the application, `python -I <tree> <command>`. Everything that
decides is here, so a test calls it in process.

`<command>` is a module's name with dashes for underscores
(`testing-adoption` is `belt.testing_adoption`), looked up in the belt's
packages in the order PACKAGES names them; a name is one module's in
the whole package (tests/unit/test_launcher.py holds them to that). The
module's `main(argv)` is called with the arguments after the command,
and its status is the process's, but for one rule: a `main` that
returns 0 after a finding was written during the call ends 1, so a
finding is always red (#2280). A git that cannot list the tracked
files, or say whether a path is one, ends the command here as one
finding in git's own words and status 1 (#2453): no command catches
`tracked.GitUnanswerableError`. A refusal, `findings.RefusedError`,
ends it here as the one finding it carries and its status (#2675,
#2690). Every other exception keeps its traceback. The rule and those
two endings are `ended`, the one copy: a test that calls a command's
function in process ends it with it, and its status is the one
production gives.
`sys.argv[0]` becomes the command, so a helper that names itself (the
finding writer's fallback task name) names what was typed. An unknown
command, or none, exits 2 with the usage line, by argparse.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
from typing import TYPE_CHECKING, NoReturn, Protocol, runtime_checkable

from belt import findings, tracked

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

PACKAGES = (
    "belt",
    "belt.release",
    "belt.release.pgrx",
    "belt.rekor_monitor",
    "belt.testing",
)


@runtime_checkable
class Command(Protocol):
    """A command module: what the launcher calls."""

    def main(self, argv: list[str]) -> int:
        """Run the command."""
        ...


def launch(argv: list[str]) -> int:
    """Run one command's `main` with the rest of the arguments.

    Only the command is the launcher's to read: everything after it is
    handed to the command's own parser as typed, `--` included.

    Returns:
        The command's status as `ended` gives it; argparse's 2 when
        there is no such command.

    """
    module = found(argv[0]) if argv else None
    if module is None:
        no_command(argv[:1])
    command, *rest = argv
    sys.argv = [command, *rest]
    return ended(lambda: module.main(rest))


def no_command(argv: list[str]) -> NoReturn:
    """End a call whose first word, if it has one, names no command.

    The parser is built here alone, so a command that runs pays for none
    (#3919). It ends the call itself for `--help`, for another flag and
    for no word at all.
    """
    parser = argparse.ArgumentParser(
        prog="belt", description="Run one of the belt's commands"
    )
    parser.add_argument("command", help="a module's name, dashes for underscores")
    parser.parse_args(argv)
    parser.error(f"unknown command {argv[0]!r}")


def ended(call: Callable[[], int | None]) -> int:
    """Call a command's body, ending it as the launcher ends every command.

    A git that cannot answer is one finding in its words (#2453); a
    refusal writes the finding it carries (#2675). Several at once are
    an `ExceptionGroup` (PEP 654), nested or not: each is written, in
    the order raised (#2706). A body that returns nothing ended clean,
    and one that ends 0 after writing a finding during this call ends
    1 (#2280): the count is read before and after, so one process can
    end many commands.

    Returns:
        The call's status, 0 for none and 1 for a 0 after a finding;
        else the highest of its endings, 1 for a git that could not
        answer and each refusal's own.

    """
    before = findings.written()
    endings: list[int] = []
    try:
        status = call() or 0
    except* (tracked.GitUnanswerableError, findings.RefusedError) as group:
        for ending in leaves(group):
            if isinstance(ending, findings.RefusedError):
                ending.write()
                endings.append(ending.status)
            else:
                findings.finding("", str(ending))
                endings.append(1)
    else:
        return 1 if status == 0 and findings.written() > before else status
    return max(endings)


def leaves[E: Exception](group: BaseExceptionGroup[E]) -> Iterator[E]:
    """Walk a group's members, every nested group's in its place.

    The launcher's endings, or a walk's refusals that it writes and
    goes on past (#2706).

    Yields:
        Each member, in the order raised.

    """
    for member in group.exceptions:
        match member:
            case BaseExceptionGroup():
                yield from leaves(member)
            case _:
                yield member


def found(command: str) -> Command | None:
    """Find the module a command names, in the belt's packages in order.

    Returns:
        The module, or None when no package holds one by that name.

    """
    name = command.replace("-", "_")
    if "_" in command or not name.isidentifier():
        return None
    for package in PACKAGES:
        qualified = f"{package}.{name}"
        if importlib.util.find_spec(qualified) is None:
            continue
        module: object = importlib.import_module(qualified)
        return module if isinstance(module, Command) else None
    return None
