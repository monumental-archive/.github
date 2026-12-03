"""lint:go-fuzz-seeds: every Go fuzz target's seed corpus passes, race on.

The task's comment in mise/config.toml has the reasons (#445, #1413);
this is its body's logic (#2191). The task file skips when no go.mod
is tracked; the modules and the missing-go red are belt/go_modules.py's.
In each module, in order:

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
import shutil
import subprocess
import sys

from belt import findings, go_modules

NAME = "lint:go-fuzz-seeds"
TARGETS = "^Fuzz"


def go() -> str:
    """Name the go on PATH, which go_modules.py has found.

    Returns:
        Its path, or the bare name.

    """
    return shutil.which("go") or "go"


def owners(listed: str) -> list[str]:
    """Name each package that a run of target names is followed by.

    Returns:
        The packages, in the listing's order.

    """
    pending = 0
    packages: list[str] = []
    for line in listed.split("\n"):
        if line.startswith("Fuzz"):
            pending += 1
        words = line.split()
        if line.startswith(("ok ", "ok\t")) and pending:
            packages.append(words[1])
            pending = 0
    return packages


def module(directory: str) -> tuple[int, int]:
    """List one module's targets and replay their packages' seeds.

    Returns:
        The status, 1 after a finding; and how many targets it holds.

    """
    done = subprocess.run(
        [go(), "test", "-list", TARGETS, "./..."],
        cwd=directory,
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    listed = done.stdout.rstrip("\n")
    if done.returncode != 0:
        print(listed, file=sys.stderr, flush=True)
        findings.finding(
            "",
            f"go test -list failed in {directory} — the fuzz targets cannot be"
            " enumerated",
        )
        return 1, 0
    count = sum(1 for line in listed.split("\n") if line.startswith("Fuzz"))
    if count == 0:
        return 0, 0
    packages = owners(listed)
    if not packages:
        print(listed, file=sys.stderr, flush=True)
        findings.finding(
            "", f"{count} target(s) listed in {directory} but no package line owns them"
        )
        return 1, count
    run = [go(), "test", "-race", "-run", TARGETS, *packages]
    if subprocess.run(run, cwd=directory, check=False).returncode != 0:
        findings.finding(
            "",
            f"a seed corpus failed in {directory} — packages run: {' '.join(packages)}",
        )
        return 1, count
    return 0, count


def main(argv: list[str]) -> int:
    """Replay every tracked module's fuzz seed corpora.

    Returns:
        The task's status.

    """
    argparse.ArgumentParser(
        prog="belt go-fuzz-seeds", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    status, directories = go_modules.found()
    if status:
        return status
    total = 0
    for directory in directories:
        status, count = module(directory)
        if status:
            return status
        total += count
    if total == 0:
        print(f"{NAME}: no Go fuzz targets, skipped")
        return 0
    print(f"{NAME}: {total} target(s) built, seed corpora clean")
    return 0
