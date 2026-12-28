"""Start a command where mise reads the repository's own config (#3550).

    belt own-config <command> [<argument>...]

A job of the gate that starts the belt's own checks holds every mise in it to
a config the canon writes (belt/gate_config.py). `held` names the variables
that do, and `own` takes them out again. So in such a job a step that runs the
repository's toolchain or its code is started through this command, and the
mise it starts reads the repository's config, its pins, its `[env]` and its
hooks. A step says so by this name; one that does not is held. In any other
job, and in a clone, it changes nothing.

Exit with the command's status, or 127 where it is not there
(belt/tool_run.py).
"""

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from belt import tool_run

if TYPE_CHECKING:
    from collections.abc import Mapping

# What names the checkout, in a job that is held.
CHECKOUT = "ORG_GATE_CHECKOUT"


def held(directory: Path, checkout: Path) -> dict[str, str]:
    """Name what holds a mise to the gate's config, in `directory`.

    Returns:
        Each variable and its value.

    """
    return {
        "MISE_CONFIG_DIR": str(directory),
        "MISE_IGNORED_CONFIG_PATHS": str(checkout),
        "MISE_TASK_DISABLE_PATHS": str(checkout),
        "MISE_CEILING_PATHS": str(checkout),
        CHECKOUT: str(checkout),
    }


def own(env: Mapping[str, str]) -> dict[str, str]:
    """Give the environment a mise reads the repository's own config in.

    Returns:
        `env`, and in a job that is held without what `held` names.

    """
    names = held(Path(), Path()) if CHECKOUT in env else {}
    return {k: v for k, v in env.items() if k not in names}


def main(argv: list[str]) -> int:
    """Run the command in that environment.

    Returns:
        Its status.

    """
    parser = argparse.ArgumentParser(
        prog="belt own-config", description=__doc__.splitlines()[0]
    )
    parser.add_argument("command", nargs=argparse.REMAINDER, help="what to run")
    command: list[str] = parser.parse_args(argv).command
    if not command:
        parser.error("no command")
    return tool_run.run(command, own(os.environ))
