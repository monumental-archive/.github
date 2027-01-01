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
  the config each module is judged by is composed (#3864): the org's
  policy, mise/golangci-org.yml, and the bans its own .golangci.yml
  states, if it has one (belt/golangci_config.py, which refuses any
  other key);
  every refusal is said together, and one keeps every module from
  running;
  each module's `golangci-lint run`, every module with findings named as
  it ends, then every one golangci-lint did not judge refused together,
  by its directory and golangci-lint's status (#3995);
  green counts the modules.

`--fix` starts the same way, then in each module runs `golangci-lint run
--fix --issues-exit-code 0` and `golangci-lint fmt`, on the fixer contract
(#2496): a finding left is lint:go's to report and is status 0, so
`fmt` still formats after it, code that does not compile included; a
failure (a broken toolchain) ends the run with its
status. It says nothing on success.

Usage:
  belt go-lint [--fix]                (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding or a refusal, or the highest
status of a run that did not judge its module; under `--fix`, 0 whatever
findings remain, else the failing run's status.
"""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import (
    findings,
    go_modules,
    golangci_config,
    launcher,
    mise_config,
    offline,
    tool_run,
    tracked,
    workflow_command,
)
from belt.skipped import Skip, skipped

# golangci-lint's status for findings (`exitcodes.IssuesFound`). Any other but 0
# is a run that did not judge: a failure, a timeout, no Go file.
ISSUES_FOUND = 1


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


def configs(directories: list[str]) -> dict[str, bytes]:
    """Compose the config of each module, once there is a linter to read it.

    Returns:
        Each module's directory, to its config.

    Raises:
        ExceptionGroup: the linter is missing or a module's file is refused,
            a `findings.RefusedError` for each, before any module runs.

    """
    refused: list[findings.RefusedError] = []
    composed: dict[str, bytes] = {}
    if shutil.which("golangci-lint") is None:
        refused.append(
            findings.RefusedError(
                "golangci-lint missing from the belt", mise_config.untracked("go")
            )
        )
    for directory in directories:
        try:
            composed[directory] = golangci_config.module(directory)
        except* findings.RefusedError as group:
            refused += launcher.leaves(group)
    if refused:
        raise ExceptionGroup("golangci-lint cannot run", refused)
    return composed


def golangci(directory: str, config: bytes, env: dict[str, str], *args: str) -> int:
    """Run golangci-lint in a module's directory, on its config, in `env`.

    Returns:
        golangci-lint's status.

    """
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "golangci.json")
        path.write_bytes(config)
        return subprocess.run(
            ["golangci-lint", *args, "--config", str(path)], cwd=directory, env=env
        ).returncode


def fix(modules: dict[str, bytes], env: dict[str, str]) -> int:
    """Apply golangci-lint's fixes and format in each module.

    Returns:
        0, or the first failing run's status.

    """
    for directory, config in modules.items():
        status = golangci(
            directory, config, env, "run", "--fix", "--issues-exit-code", "0"
        ) or golangci(directory, config, env, "fmt")
        if status:
            return status
    return 0


def lint(modules: dict[str, bytes], env: dict[str, str]) -> None:
    """Lint and format-check each module, past a red one.

    A module with findings is a finding, which the launcher reds (#2280);
    the modules are counted when every one passed.

    Raises:
        ExceptionGroup: golangci-lint did not judge a module, a
            `findings.RefusedError` for each, after every module has run.

    """
    before = findings.written()
    refused: list[findings.RefusedError] = []
    for directory, config in modules.items():
        status = tool_run.status(golangci(directory, config, env, "run"))
        refusal = tool_run.unjudged(
            "golangci-lint", status, ISSUES_FOUND, subject=directory
        )
        if refusal:
            refused.append(refusal)
        elif status:
            findings.finding(
                directory,
                "findings above — run fix:go for the fixable ones and the format;"
                " the rest by hand",
            )
    if refused:
        raise ExceptionGroup("golangci-lint did not judge every module", refused)
    if findings.written() == before:
        workflow_command.say(
            f"lint:go: {len(modules)} module(s) linted and format-checked"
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
    modules = configs(directories)
    env = {
        **os.environ,
        **offline.given(offline.GO),
        "GOLANGCI_LINT_CACHE": cache(),
    }
    if args.fix:
        return fix(modules, env)
    lint(modules, env)
    return 0
