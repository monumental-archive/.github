"""Hold the belt a repository includes to the canon commit its gate pins (#3459).

    belt include-pin <ref>

The gate's plan job runs this from the canon tree the run resolved, before
any job runs the caller's belt. `ref` is that tree's (the canon action's
output): the commit the gate stub pins. A repository's `mise.toml` names
the belt it runs, so a pull request that moved its include to another
tree would choose the lints that judge it, `lint:canon-pins` among them.
Read here, from a tree no pull request chooses, what a gate run trusts is
the stub's commit alone.

The configs are every one mise reads at the root, tracked
(canon_pins.MISE), read as data: mise is not started in the caller's tree.
Between them they include the belt's tools (`mise/include/base.toml`) and
its tasks (`mise/tasks`), each at `ref`, and nothing from any other remote:
of two includes that define one name the later wins. The canon itself, by the
repository the run is of, includes both from its own tree, which is the
commit under test.

Exit 0 with one line; 1 with every entry that does not hold; 2 on a usage
error.
"""

import argparse
from pathlib import Path

from belt import canon_pins, findings, identity, inputs, mise_config
from belt.tracked import tracked

# What a repository has to include for its gate to be the belt's.
WANTED = ("mise/include/base.toml", "mise/tasks")


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    ref: str


def main(argv: list[str]) -> int:
    """Compare each remote entry with the canon at the commit the gate pins.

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
        print("include-pin: the canon includes the belt from its own tree")
        return 0
    entries = [
        (name, entry)
        for name in tracked(*canon_pins.MISE)
        for entry in mise_config.remote_entries(Path(name), canon)
    ]
    held = {entry.path for _, entry in entries}
    wrong = [f"no mise config includes {path}" for path in WANTED if path not in held]
    for name, entry in entries:
        if not entry.path:
            wrong.append(f"{name}: {entry.written}, which is not the canon's")
        elif entry.ref != ref:
            wrong.append(f"{name}: {entry.path} at {entry.ref or 'no commit'}")
    if wrong:
        raise findings.RefusedError(
            f"the belt this repository includes is not the one its gate pins, {ref}:",
            [*wrong, "set each `?ref=` to the gate stub's commit, then `mise lock`"],
            annotate=True,
        )
    print(f"include-pin: {len(entries)} entries at {ref}, the gate stub's commit")
    return 0
