"""The program `go` runs each binary through under a measured run (#1651).

`measured` appends `-exec=<the belt's Python> -I <belt> go-test-exec` to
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

It ends in `os.execve` (#2313): this process becomes the binary, so the
exit status and the signals are the binary's, as go reads them.
"""

from __future__ import annotations

import argparse
import errno
import os
import shutil
import sys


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

    binary: str | None
    arguments: list[str]


def main(argv: list[str]) -> int:
    """Run the binary, a test binary into the run's directory.

    Returns:
        2 with no binary, 1 with no run directory for a test binary,
        127 or 126 as a shell's `exec` when the binary cannot be run;
        otherwise it does not return: this process becomes the binary.

    """
    parser = argparse.ArgumentParser(
        prog="belt go-test-exec", description=__doc__.splitlines()[0]
    )
    parser.add_argument("binary", nargs="?", help="the binary go built")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    if args.binary is None:
        sys.stderr.write(
            "go-test-exec: no binary — go runs it as <binary> [<argument>…]\n"
        )
        return 2
    command = [args.binary, *args.arguments]
    if args.binary.endswith(".test"):
        run = os.environ.get("ORG_COVERAGE_RUN")
        if not run:
            sys.stderr.write(
                "go-test-exec: ORG_COVERAGE_RUN: unset — the belt names the run"
                " directory (#1667)\n"
            )
            return 1
        command = handed(args.binary, args.arguments, run)
    path = shutil.which(command[0])
    if path is None:
        sys.stderr.write(f"go-test-exec: {command[0]}: {os.strerror(errno.ENOENT)}\n")
        return 127
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execve(path, command, os.environ)
    except OSError as err:
        sys.stderr.write(f"go-test-exec: {command[0]}: {err.strerror}\n")
        return 127 if isinstance(err, FileNotFoundError) else 126
