"""lint:go-tidy and fix:go-tidy: every Go module's go.mod matches its source.

The task's file has the reasons (#374, #445);
this is the two bodies' logic (#2191). No go.mod tracked is the
skip; the modules and the unpinned-go red are belt/go_modules.py's.
Each module runs `go mod tidy -diff` in its own directory, which
prints the diff tidy would apply and exits non-zero when there is one,
writing nothing; every module is judged, each untidy one named under
its diff and the run red once, and green counts the modules.

`--fix` runs `go mod tidy` in each module instead. tidy has no
finding to leave, so any non-zero is a failure, and a failure ends the
run with go's status: the fixer contract (#2496). It says nothing on
success. Where the run is offline, go makes no request (belt/offline.py).

Usage:
  belt go-tidy [--fix]                (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding, else go's status under
`--fix`.
"""

import argparse
import os
import subprocess
from pathlib import Path

from belt import findings, go_modules, offline, pinned, workflow_command
from belt.skipped import Skip, skipped


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    fix: bool


def tidy(directory: str, *args: str) -> int:
    """Run `go mod tidy` in a module's directory.

    Returns:
        go's status.

    """
    env = os.environ | offline.given(offline.GO)
    return subprocess.run(
        [pinned.toolchain("go"), "mod", "tidy", *args], cwd=directory, env=env
    ).returncode


def main(argv: list[str]) -> int:
    """Check, or with `--fix` rewrite, every tracked module's go.mod.

    Returns:
        The task's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt go-tidy", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--fix", action="store_true")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)
    red = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    for directory in directories:
        if args.fix:
            status = tidy(directory)
            if status:
                return status
        elif tidy(directory, "-diff"):
            manifest = Path(directory, "go.mod").as_posix()
            findings.finding(
                "",
                f"{manifest} does not match the source — apply the diff above",
                ["mise run fix:go-tidy"],
            )
            red = True
    if red:
        return 1
    if not args.fix:
        workflow_command.say(
            f"lint:go-tidy: {len(directories)} module(s) match their source"
        )
    return 0
