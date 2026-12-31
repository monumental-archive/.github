"""Hold the belt a repository includes to the canon commit its gate pins (#3459).

    belt include-pin <ref>

The gate's plan job runs this from the canon tree the run resolved, before
any job runs the caller's belt. `ref` is that tree's (the canon action's
output): the commit the gate stub pins. A repository's `mise.toml` names
the belt a clone runs, and in the gate the one its own tasks and the belt's
toolchain checks run (belt/gate_config.py, #3550), so a pull request that
moved its include to another tree would choose those. Read here, from a tree
no pull request chooses, what a gate run trusts is the stub's commit alone.

The configs are every one mise reads at the root, tracked
(mise_config.MISE_TOML), read as data: mise is not started in the caller's tree.
Between them they include the belt's tools (`mise/include/base.toml`) and
its tasks (`mise/tasks`), each at `ref`, and nothing from any other remote:
of two includes that define one name the later wins. So the tasks come from
two places and no third, the belt's and the repository's own `mise-tasks`,
whose names `belt task-names` reads (#3546): any other entry of
`[task_config] includes`, a directory or a TOML file, is refused. The canon
itself, by the repository the run is of, includes both from its own tree,
which is the commit under test.

Exit 0 with one line; 1 with every entry that does not hold; 2 on a usage
error.
"""

import argparse
from pathlib import Path

from belt import (
    findings,
    identity,
    inputs,
    mise_config,
    workflow_command,
)
from belt.tracked import tracked

BELT_TASKS = "mise/tasks"
# The repository's own task directory, the one local entry its includes hold.
OWN_TASKS = "mise-tasks"
# What a repository has to include for its gate to be the belt's, and to run
# the repository's own tests.
WANTED = ("mise/include/base.toml", BELT_TASKS, OWN_TASKS)


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    ref: str


def main(argv: list[str]) -> int:
    """Compare what the configs include with the canon at the gate's commit.

    Returns:
        0 when all hold.

    Raises:
        findings.RefusedError: one does not, or the belt is not included.

    """
    parser = argparse.ArgumentParser(
        prog="belt include-pin", description=__doc__.splitlines()[0]
    )
    parser.add_argument("ref", help="the commit the gate stub pins the canon at")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    ref = args.ref
    canon = identity.repository()
    if inputs.required("GITHUB_REPOSITORY") == canon:
        workflow_command.say(
            "include-pin: the canon includes the belt from its own tree"
        )
        return 0
    configs = tracked(*mise_config.MISE_TOML)
    entries = [
        (name, entry)
        for name in configs
        for entry in mise_config.remote_entries(Path(name), canon)
    ]
    tasks = [
        (name, written)
        for name in configs
        for written in mise_config.read(Path(name)).task_includes
    ]
    held = {entry.path for _, entry in entries} | (
        {OWN_TASKS} & {written for _, written in tasks}
    )
    wrong = [f"no mise config includes {path}" for path in WANTED if path not in held]
    for name, entry in entries:
        if not entry.path:
            wrong.append(f"{name}: {entry.written}, which is not the canon's")
        elif entry.ref != ref:
            wrong.append(f"{name}: {entry.path} at {entry.ref or 'no commit'}")
    # A remote that is not the canon's is named above.
    allowed = {OWN_TASKS} | {
        entry.written for _, entry in entries if entry.path in {"", BELT_TASKS}
    }
    wrong += [
        f"{name}: {written}, which is neither the belt's tasks nor {OWN_TASKS}"
        for name, written in tasks
        if written not in allowed
    ]
    if wrong:
        raise findings.RefusedError(
            f"the belt this repository includes is not the one its gate pins, {ref}:",
            [
                *wrong,
                (
                    f"include the belt's tools and tasks at that commit, and"
                    f" {OWN_TASKS}, and no other tasks; then"
                    f" `{mise_config.WRITE_LOCKS}`"
                ),
            ],
            annotate=True,
        )
    workflow_command.say(
        f"include-pin: {len(entries)} entries at {ref}, the gate stub's commit"
    )
    return 0
