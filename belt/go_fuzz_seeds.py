"""lint:go-fuzz-seeds: every Go fuzz target's seed corpus passes, race on.

The task's file has the reasons (#445, #1413);
this is its body's logic (#2191). No go.mod tracked is the skip,
`lint:go-fuzz-seeds: no go.mod tracked, skipped` (#2706); the modules
and the unpinned-go red are belt/go_modules.py's. In each module, in
order:

  `go test -list '^Fuzz' ./...` names the targets; a listing that
  fails is red, printed above the finding, never a shorter list;
  a module with no target is passed over;
  each target belongs to the package whose `ok` line follows it, as the
  toolchain prints them; targets no `ok` line owns are red;
  `go test -race -run '^Fuzz'` runs exactly those packages, and a seed
  that fails is red naming them.

No target anywhere is a skip; green counts the targets.

Usage:
  belt go-fuzz-seeds                  (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding.
"""

import argparse
import os
import subprocess
import sys

from belt import decoded, findings, go_modules, pinned, workflow_command
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip, skipped

NAME = "lint:go-fuzz-seeds"
TARGETS = "^Fuzz"


def owners(listed: str) -> list[str]:
    """Name each package that a run of target names is followed by.

    Returns:
        The packages, in the listing's order.

    """
    targets = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    packages: list[str] = []
    for line in decoded.lines(listed):
        if line.startswith("Fuzz"):
            targets = True
            continue
        match line.split():
            case ["ok", package, *_] if targets:
                packages.append(package)
                targets = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    return packages


def module(directory: str) -> int:
    """List one module's targets and replay their packages' seeds.

    Returns:
        How many targets it holds.

    Raises:
        findings.RefusedError: the listing fails, no package line owns
            the targets, or a seed corpus fails.

    """
    env = os.environ | NO_REPOSITORY
    done = subprocess.run(
        [pinned.toolchain("go"), "test", "-list", TARGETS, "./..."],
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
    )
    if done.returncode != 0:
        workflow_command.say_lines(decoded.shown_text(done.stdout), stream=sys.stderr)
        raise findings.RefusedError(
            f"go test -list failed in {directory} — the fuzz targets cannot be"
            " enumerated"
        )
    listed = decoded.load_text(done.stdout)
    count = sum(1 for line in decoded.lines(listed) if line.startswith("Fuzz"))
    if count == 0:
        return 0
    packages = owners(listed)
    if not packages:
        workflow_command.say_lines(listed, stream=sys.stderr)
        raise findings.RefusedError(
            f"{count} target(s) listed in {directory} but no package line owns them"
        )
    run = [pinned.toolchain("go"), "test", "-race", "-run", TARGETS, *packages]
    if subprocess.run(run, cwd=directory, env=env).returncode != 0:
        raise findings.RefusedError(
            f"a seed corpus failed in {directory} — packages run: {' '.join(packages)}"
        )
    return count


def main(argv: list[str]) -> int:
    """Replay every tracked module's fuzz seed corpora.

    Returns:
        The task's status.

    """
    argparse.ArgumentParser(
        prog="belt go-fuzz-seeds", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)
    total = sum(module(directory) for directory in directories)
    if total == 0:
        return skipped("no Go fuzz targets")
    workflow_command.say(f"{NAME}: {total} target(s) built, seed corpora clean")
    return 0
