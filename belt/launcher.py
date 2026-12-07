"""The launcher's dispatch (#2177): a command's name to its module's `main`.

`belt/__main__.py` sets the path and calls `launch`; everything that
decides is here, so a test calls it in process.

`<command>` is a module's name with dashes for underscores
(`testing-adoption` is `belt.testing_adoption`), looked up in the belt's
packages in the order PACKAGES names them; a name is one module's in
the whole package (tests/test_launcher.py holds them to that). The
module's `main(argv)` is called with the arguments after the command,
and its status is the process's, but for one rule: a `main` that
returns 0 after a finding was written in this process exits 1, so a
finding is always red (#2280). A git that cannot list the tracked
files, or say whether a path is one, ends the command here as one
finding in git's own words and status 1 (#2453): no command catches
`tracked.GitUnanswerableError`. A refusal, `findings.RefusedError`,
ends it here as the one finding it carries and its status (#2675). A
failed read of cargo's account of the
workspace ends it here too (#2444): `cargo_workspace.WorkspaceError` is
its status, written nothing (cargo's own stderr, or the finding that
its output names no workspace, has said why). Every other exception
keeps its traceback.
`sys.argv[0]` becomes the command, so a helper that names itself (the
finding writer's fallback task name) names what was typed. An unknown
command, or none, exits 2 with the usage line, by argparse.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
from typing import Protocol, runtime_checkable

from belt import cargo_workspace, findings, tracked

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


class Args(argparse.Namespace):
    """The launcher's one argument, typed as parsed."""

    command: str


def launch(argv: list[str]) -> int:
    """Run one command's `main` with the rest of the arguments.

    Only the command is the launcher's to parse: everything after it is
    handed to the command's own parser as typed, `--` included.

    Returns:
        The command's status, 1 for a 0 after a finding was written or
        when git could not answer, the read's own when cargo's account
        of the workspace could not be read; argparse's 2 when there is
        no such command.

    """
    parser = argparse.ArgumentParser(
        prog="belt", description="Run one of the belt's commands"
    )
    parser.add_argument("command", help="a module's name, dashes for underscores")
    command, rest = (
        parser.parse_args(
            argv[:1],
            namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
        ).command,
        argv[1:],
    )
    module = found(command)
    if module is None:
        parser.error(f"unknown command {command!r}")
    sys.argv = [command, *rest]
    try:
        status = module.main(rest)
    except tracked.GitUnanswerableError as err:
        findings.finding("", str(err))
        return 1
    except findings.RefusedError as refused:
        refused.write()
        return refused.status
    except cargo_workspace.WorkspaceError as failed:
        return failed.status
    if status == 0 and findings.written():
        return 1
    return status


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
