"""lint:go and fix:go: golangci-lint over every tracked Go module.

The task's comment in mise/config.toml has the reasons (#392, #445,
#572); this is the two bodies' logic (#2191). The modules are the
tracked `go.mod` files outside `vendor/`, each linted in its own
directory, because golangci-lint resolves one module context per
invocation. Each run's cache is pinned inside the invoking checkout's
own git dir (`git rev-parse --absolute-git-dir`), so no run reads
analysis state another checkout produced (#572).

In order, for the lint:

  no go.mod tracked is a skip;
  go missing is red: a repository with a go.mod pins it;
  golangci-lint missing is red: the belt pins it;
  no tracked .golangci.yml is red: without it golangci-lint runs its
  five default linters, not the org's `default: all`;
  each module's `golangci-lint run`, the first red module named;
  green counts the modules.

`--fix` runs `golangci-lint run --fix` then `golangci-lint fmt` in each
module instead, stopping at the first failure with its status, as the
fix body did under `set -e`; it says nothing on success.

Usage:
  belt go-lint [--fix]                (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding, else golangci-lint's status
under `--fix`.
"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from belt import findings, tracked

GIT = shutil.which("git") or "git"
MODULES = (":!vendor/**", "go.mod", "*/go.mod", "*/*/go.mod")
CONFIG = ".golangci.yml"
DEFAULTS = (
    "without it golangci-lint runs its five default linters, not the org's default: all"
)


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    fix: bool


def cache(directory: str) -> str:
    """Name a module's golangci-lint cache, inside this checkout's git dir.

    Returns:
        The cache directory's path.

    """
    git_dir = subprocess.run(
        [GIT, "rev-parse", "--absolute-git-dir"],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.rstrip("\n")
    return f"{git_dir}/golangci-lint"


def golangci(directory: str, *args: str) -> int:
    """Run golangci-lint in a module's directory with its cache pinned.

    Returns:
        golangci-lint's status.

    """
    env = {**os.environ, "GOLANGCI_LINT_CACHE": cache(directory)}
    linter = shutil.which("golangci-lint") or "golangci-lint"
    done = subprocess.run([linter, *args], cwd=directory, env=env, check=False)
    return done.returncode


def fix(directories: list[str]) -> int:
    """Apply golangci-lint's fixes and format in each module.

    Returns:
        0, or the first failing run's status.

    """
    for directory in directories:
        status = golangci(directory, "run", "--fix") or golangci(directory, "fmt")
        if status:
            return status
    return 0


def lint(directories: list[str]) -> int:
    """Lint and format-check each module.

    Returns:
        0 all clean, 1 with a finding.

    """
    if shutil.which("golangci-lint") is None:
        findings.finding("", "golangci-lint missing from the belt")
        return 1
    if not tracked.has(CONFIG):
        findings.finding(
            "",
            f"Go is tracked but no {CONFIG} is — copy scaffold/{CONFIG} (#392)",
            [DEFAULTS],
        )
        return 1
    for directory in directories:
        if golangci(directory, "run"):
            findings.finding(
                directory,
                "findings above — run fix:go for the fixable ones and the format;"
                " the rest by hand",
            )
            return 1
    print(f"lint:go: {len(directories)} module(s) linted and format-checked")
    return 0


def main(argv: list[str]) -> int:
    """Lint, or with `--fix` fix, every tracked Go module.

    Returns:
        The task's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt go-lint", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--fix", action="store_true")
    args = parser.parse_args(argv, namespace=Args())
    task = "fix:go" if args.fix else "lint:go"
    directories = [str(Path(m).parent) for m in tracked.tracked(*MODULES)]
    if not directories:
        print(f"{task}: no go.mod tracked, skipped")
        return 0
    # A repo with a go.mod has go pinned as a build input; go absent is a
    # broken toolchain, and skipping would be the vacuous-success failure.
    if shutil.which("go") is None:
        findings.finding("", "go.mod present but go missing — pin go in mise.toml")
        return 1
    return fix(directories) if args.fix else lint(directories)
