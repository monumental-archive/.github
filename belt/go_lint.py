"""lint:go and fix:go: golangci-lint over every tracked Go module.

The task's file has the reasons (#392, #445,
#572); this is the two bodies' logic (#2191). The modules are
belt/go_modules.py's, each linted in its own directory, because
golangci-lint resolves one module context per invocation. Each run's
cache is pinned inside the invoking checkout's own git dir (`git
rev-parse --absolute-git-dir`), so no run reads analysis state another
checkout produced (#572). golangci-lint loads a module through go, which
makes no request where the run is offline (belt/offline.py).

In order, for the lint:

  no go.mod tracked is the skip; belt/go_modules.py's red, no go;
  golangci-lint missing is refused: the belt pins it;
  no tracked .golangci.yml is refused: without it golangci-lint runs
  its five default linters, not the org's `default: all`; both are
  refused together, and either keeps every module from running, since
  a run needs the linter and the org's config to judge by;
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

from belt import findings, go_modules, mise_config, offline, tracked, workflow_command
from belt.skipped import Skip, skipped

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
    command = ["rev-parse", "--absolute-git-dir"]
    named = os.fsdecode(tracked.answer("name its directory", command))
    return f"{named.removesuffix('\n')}/golangci-lint"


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


def lint(directories: list[str], env: dict[str, str]) -> None:
    """Lint and format-check each module, past a red one.

    A red module is a finding, which the launcher reds (#2280); the
    modules are counted when none is.

    Raises:
        ExceptionGroup: the linter or its config is missing, one
            `findings.RefusedError` for each, before any module runs.

    """
    missing: list[findings.RefusedError] = []
    if shutil.which("golangci-lint") is None:
        missing.append(
            findings.RefusedError(
                "golangci-lint missing from the belt", mise_config.untracked("go")
            )
        )
    if not tracked.has(CONFIG):
        missing.append(
            findings.RefusedError(
                f"Go is tracked but no {CONFIG} is — copy scaffold/{CONFIG} (#392)",
                [DEFAULTS],
            )
        )
    if missing:
        raise ExceptionGroup("lint:go cannot run", missing)
    before = findings.written()
    for directory in directories:
        if golangci(directory, env, "run"):
            findings.finding(
                directory,
                "findings above — run fix:go for the fixable ones and the format;"
                " the rest by hand",
            )
    if findings.written() == before:
        workflow_command.say(
            f"lint:go: {len(directories)} module(s) linted and format-checked"
        )


def main(argv: list[str]) -> int:
    """Lint, or with `--fix` fix, every tracked Go module.

    Returns:
        The fix's status; 0 for the lint, whose red is its findings.

    """
    parser = argparse.ArgumentParser(
        prog="belt go-lint", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--fix", action="store_true")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)
    env = {
        **os.environ,
        **offline.given(offline.GO),
        "GOLANGCI_LINT_CACHE": cache(),
    }
    if args.fix:
        return fix(directories, env)
    lint(directories, env)
    return 0
