"""Refuse a repository's task that takes a belt task's name (#3546).

    belt task-names

A repository's tasks and the belt's share one namespace, written in the
repository's own mise configs, and of two tasks of one name mise runs the
repository's: a do-nothing `mise-tasks/lint/dco` would be the `lint:dco` its
gate ran. The gate's plan job runs this from the canon tree the run resolved,
beside `include-pin`, before any job runs the caller's tasks.

What takes a belt task's name, each measured on mise:

- a file in `mise-tasks`, the one task directory `include-pin` lets a
  repository name beside the belt's. It is asked for by path, on disk, since
  mise follows a link: under a tracked `mise-tasks/lint` that links to another
  directory, git lists no file of that name;
- a `[tasks."<name>"]` table that sets any key but `mise_env`. One that sets
  that alone leaves the belt's file to run, and is how a repository gives a
  belt task one more environment (`scaffold/mise.toml`).

A table that sets `mise_env` is refused too on a task whose file does not say
that it runs the repository's toolchain (mise_config.TOOLCHAIN, #3550): the
gate starts that task under a config of its own, so the table would hold in a
clone and not there.

The belt's names are the files of this tree's `mise/tasks`. The configs are
every one mise reads at the root, tracked (gate_cache_key.MISE_TOML), read as
data: mise is not started in the caller's tree. The canon itself, by the repository
the run is of, has the belt's tasks as its own.

Exit 0 with one line; 1 with every name that is taken; 2 on a usage error.
"""

import argparse
from pathlib import Path

from belt import (
    findings,
    gate_cache_key,
    identity,
    include_pin,
    inputs,
    mise_config,
    workflow_command,
)
from belt.tracked import tracked

# The one key a repository may set on a belt task.
ENVIRONMENT = "mise_env"


def main(argv: list[str]) -> int:
    """Look for each of the belt's task names among the repository's.

    Returns:
        0 when none is taken.

    Raises:
        findings.RefusedError: one is, each named with the belt's file.

    """
    argparse.ArgumentParser(
        prog="belt task-names", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if inputs.required("GITHUB_REPOSITORY") == identity.repository():
        workflow_command.say("task-names: the canon's tasks are the belt's own")
        return 0
    belt = {name: task["file"] for name, task in mise_config.belt_tasks().items()}
    toolchain = mise_config.toolchain_tasks()
    taken: list[str] = []
    for name, file in belt.items():
        own = Path(include_pin.OWN_TASKS, *name.split(":"))
        taken += [
            f"{path}: takes the name of {file}, {name}"
            for path in (own, own / mise_config.DEFAULT)
            if path.is_file()
        ]
    for config in tracked(*gate_cache_key.MISE_TOML):
        for name, task in mise_config.read(Path(config)).tasks.items():
            keys = sorted(key for key in task if key != ENVIRONMENT)
            if name in belt and keys:
                taken.append(
                    f'{config}: [tasks."{name}"] sets {", ".join(keys)}'
                    f" on the task of {belt[name]}"
                )
            elif name in belt and name not in toolchain:
                taken.append(
                    f'{config}: [tasks."{name}"] gives {ENVIRONMENT} to'
                    f" {belt[name]}, which runs none of this repository's tools"
                )
    if taken:
        raise findings.RefusedError(
            "a task of this repository takes a belt task's name:",
            [
                *taken,
                (
                    f"rename the task; a table may set `{ENVIRONMENT}` alone, on a"
                    f" task whose file says `{mise_config.TOOLCHAIN}`"
                ),
            ],
            annotate=True,
        )
    workflow_command.say(
        f"task-names: none of the belt's {len(belt)} task names is taken"
    )
    return 0
