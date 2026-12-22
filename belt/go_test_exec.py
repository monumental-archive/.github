"""The program `go` runs each binary through under a measured run (#1651).

`measured` appends `-exec=<the belt's Python> -I <tree> go-test-exec` to
GOFLAGS, beside `-cover -coverpkg=./... -covermode=atomic`, and names the
run's directory as GOCOVERDIR. `go test` then starts every test binary as

    go-test-exec <dir>/<pkg>.test -test.<flag>… [the test's own arguments]

handing it a `-test.gocoverdir` of go's own temporary directory among
the leading `-test.*` arguments, and setting GOCOVERDIR to that same
directory for the process (measured on go 1.27.4: this program sees
go's directory there, not the one `measured` named). So the run's
directory is read from the belt's own ORG_COVERAGE_RUN, which go passes
through. For a `*.test` binary this inserts
`-test.gocoverdir=$ORG_COVERAGE_RUN/go` after those leading arguments,
where the later flag wins, so every test process writes its counters
into the run's directory, named by hash, process and time: any number
of `go test` runs, from any shell, script or task, are measured and
nothing is overwritten. It is never put after the test's own arguments
or an `-args` tail, which reach the test as they were given.

`-exec` applies to `go run` too: any binary that is not `*.test` runs
unchanged, so a program that parses its own flags is never handed a
test flag. Built with `-cover`, it writes its counters into GOCOVERDIR
itself.

It ends in `os.execvp` (#2313): this process becomes the binary, so the
exit status and the signals are the binary's, as go reads them. A
binary that cannot be run is refused with the shell's status
(belt/tool_run.py `unstarted`), and a test binary with no run directory
is refused by name.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING

from belt import findings, tool_run

if TYPE_CHECKING:
    from typing import NoReturn


def handed(binary: str, arguments: list[str], run: str) -> list[str]:
    """Name what a `*.test` binary is run with.

    Returns:
        The binary, go's leading `-test.*` arguments, the run's
        directory, then the test's own arguments.

    """
    lead = next(
        (
            i
            for i, argument in enumerate(arguments)
            if not argument.startswith("-test.")
        ),
        len(arguments),
    )
    inserted = f"-test.gocoverdir={run}/go"
    return [binary, *arguments[:lead], inserted, *arguments[lead:]]


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    binary: str
    arguments: list[str]


def main(argv: list[str]) -> NoReturn:
    """Run the binary, a test binary into the run's directory.

    It does not return: this process becomes the binary, or ends in
    argparse's 2 with no binary or in a refusal, `tool_run.unstarted`'s
    when the binary cannot be run.

    Raises:
        findings.RefusedError: a test binary with no run directory.

    """
    parser = argparse.ArgumentParser(
        prog="belt go-test-exec", description=__doc__.splitlines()[0]
    )
    parser.add_argument("binary", help="the binary go built")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    command = [args.binary, *args.arguments]
    if args.binary.endswith(".test"):
        run = os.environ.get("ORG_COVERAGE_RUN")
        if not run:
            raise findings.RefusedError(
                "unset — the belt names the run directory (#1667)",
                subject="ORG_COVERAGE_RUN",
            )
        command = handed(args.binary, args.arguments, run)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvp(command[0], command)
    except OSError as err:
        tool_run.unstarted(err, command[0])
