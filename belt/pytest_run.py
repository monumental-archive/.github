"""Run pytest as every pytest run of the belt's is run (#2401, #3926).

    belt pytest-run [<argument>…]

becomes pytest on the belt's environment (pytest_env.py) with the
arguments given and the belt's own after their options, and measures
nothing: a repository's `test` goes through `measured`, which under a
`mise run` measures wherever there is a floor. `command` is the one copy of that
line, which `measured` and a shard's listing take too. As `measured` does,
it gives pytest git's variables naming no repository
(belt/no_repository.py, #3943).

The belt's own arguments are one list, taken by each of the belt's
pytest runs: a repository's `test` through `measured` (after the
command's own options, belt/own_words.py, so the belt's `-c` is the one
pytest reads whatever the command names; pytest reads the last), a
shard's collection listing (shard_runner.py) and the properties
(belt/testing/property_runner.py).

- `-c`: the belt's one pytest configuration, `mise/pytest.toml`,
  delivered (#2177), so pytest reads no other config file;
- `--rootdir`: the working directory, the repository's top, so every
  test is named from there.

Nothing of the belt's tree goes on pytest's path: a repository's tests
import pytest, Hypothesis and functools as those document, never the
belt (#2706). The property runner alone names the tree, for its own
plugin (belt/testing/property_runner.py).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from belt import own_words, pytest_env, tool_run
from belt.no_repository import NO_REPOSITORY
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import NoReturn

# The belt's one pytest configuration, delivered (#2177).
CONFIG = MISE / "pytest.toml"


def arguments() -> list[str]:
    """Name the configuration and the root, as pytest's options.

    Returns:
        `-c <config> --rootdir <working directory>`.

    """
    return [*("-c", str(CONFIG)), *("--rootdir", str(Path.cwd()))]


def command(given: Sequence[str], *under: str) -> list[str]:
    """Put a `pytest …` command on the belt's pytest environment (#2498).

    The arguments every belt pytest run carries (#2401) go after the
    command's own options, so the belt's `-c` is the one pytest reads (the
    last) whatever the command names. No argument of the command's but a
    `--` is read, and none is refused. `under` is the interpreter's own
    arguments before the module, coverage's run of it.

    Returns:
        The environment's interpreter running the command as a module.

    An environment that cannot be built refuses through pytest_env.py.

    """
    python = [pytest_env.python(), *under]
    return [*python, "-m", *own_words.with_words(given, arguments())]


def main(argv: list[str]) -> NoReturn:
    """Become pytest with the arguments given, measured by nothing.

    It does not return: this process becomes pytest, or ends in the refusal
    of an environment that cannot be built.
    """
    _, given = argparse.ArgumentParser(
        prog="belt pytest-run",
        description="Run pytest on the belt's environment, measuring nothing",
    ).parse_known_args(argv)
    tool_run.become(command(["pytest", *given]), os.environ | NO_REPOSITORY)
