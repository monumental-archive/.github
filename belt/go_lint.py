"""lint:go and fix:go: golangci-lint over every tracked Go module.

The task's comment in mise/config.toml has the reasons (#392, #445,
#572); this is the two bodies' logic (#2191). The modules are
belt/go_modules.py's, each linted in its own directory, because
golangci-lint resolves one module context per invocation. Each run's
cache is pinned inside the invoking checkout's own git dir (`git
rev-parse --absolute-git-dir`), so no run reads analysis state another
checkout produced (#572).

In order, for the lint:

  the task file's skip, no go.mod tracked; belt/go_modules.py's red,
  no go;
  golangci-lint missing is red: the belt pins it;
  no tracked .golangci.yml is red: without it golangci-lint runs its
  five default linters, not the org's `default: all`; both are said
  before red, and either keeps every module from running, since a run
  needs the linter and the org's config to judge by;
  each module's `golangci-lint run`, every red module named, then red
  once;
  green counts the modules.

`--fix` runs `golangci-lint run --fix --issues-exit-code 0` then
`golangci-lint fmt` in each module instead, on the fixer contract
(#2496): a finding left is lint:go's to report and is status 0, so
`fmt` still formats after it, code that does not compile included; a
failure (a missing config, a broken toolchain) ends the run with its
status. It says nothing on success.

Usage:
  belt go-lint [--fix]                (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding; under `--fix`, 0 whatever
findings remain, else the failing run's status.
"""

import argparse
import os
import shutil
import subprocess

from belt import findings, go_modules, tracked

CONFIG = ".golangci.yml"
DEFAULTS = (
    "without it golangci-lint runs its five default linters, not the org's default: all"
)


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    fix: bool


def cache() -> str:
    """Name the golangci-lint cache, inside this checkout's git dir.

    Returns:
        The cache directory's path.

    """
    git_dir = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.removesuffix("\n")
    return f"{git_dir}/golangci-lint"


def golangci(directory: str, env: dict[str, str], *args: str) -> int:
    """Run golangci-lint in a module's directory, in `env`.

    Returns:
        golangci-lint's status.

    """
    return subprocess.run(["golangci-lint", *args], cwd=directory, env=env).returncode


def fix(directories: list[str], env: dict[str, str]) -> int:
    """Apply golangci-lint's fixes and format in each module.

    Returns:
        0, or the first failing run's status.

    """
    for directory in directories:
        status = golangci(
            directory, env, "run", "--fix", "--issues-exit-code", "0"
        ) or golangci(directory, env, "fmt")
        if status:
            return status
    return 0


def lint(directories: list[str], env: dict[str, str]) -> int:
    """Lint and format-check each module.

    Returns:
        0 all clean, 1 with a finding.

    """
    red = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    if shutil.which("golangci-lint") is None:
        findings.finding("", "golangci-lint missing from the belt")
        red = True
    if not tracked.has(CONFIG):
        findings.finding(
            "",
            f"Go is tracked but no {CONFIG} is — copy scaffold/{CONFIG} (#392)",
            [DEFAULTS],
        )
        red = True
    if red:
        return 1
    for directory in directories:
        if golangci(directory, env, "run"):
            findings.finding(
                directory,
                "findings above — run fix:go for the fixable ones and the format;"
                " the rest by hand",
            )
            red = True
    if red:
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
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    status, directories = go_modules.found()
    if status:
        return status
    env = {**os.environ, "GOLANGCI_LINT_CACHE": cache()}
    return fix(directories, env) if args.fix else lint(directories, env)
