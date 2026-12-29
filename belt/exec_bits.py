"""lint:exec-bits: every tracked file with a shebang is executable.

A file that opens with a shebang is meant to be run by path, in any
language and under any name, and a lost mode stops it. A workflow that
execs it is exit 126 at run time: the v1.5.0 publish died that way
after its immutable tag, and the version was burned. A task file is no
task to mise, so a wildcard runs green without it (#3103). The task's
file has the history; this is its logic (#2191).

The files are the index's regular files outside `vendor/`, one listing
giving their names and their modes. A link or a submodule holds no
shebang, and a link's target is judged where it is tracked. The shebang
is read from the working tree: `#!`, any spaces or tabs, then `/`,
which a Rust source file's `#![...]` is not. A file with none is not
judged: a `*.sh` library is sourced, never run. The mode is the
index's, so a file whose working-tree mode is right but whose index
mode is not is still red: the index is what the tag carries.

No file with a shebang tracked is a skip, said by name.

Usage:
  belt exec-bits                      (in the repository, from its root)

Exit 0 with one line, 1 with the finding naming each script and its
mode.
"""

import argparse
from pathlib import Path

from belt import findings, tracked, workflow_command
from belt.skipped import skipped

NAME = "lint:exec-bits"
EXECUTABLE = "100755"
REGULAR = frozenset({"100644", EXECUTABLE})


def has_shebang(path: Path) -> bool:
    """Say whether a file opens with a shebang, reading one line at most.

    Returns:
        True when its first bytes are `#!`, any spaces or tabs, then
        `/`. A file deleted from the working tree has none.

    """
    if not path.is_file():
        return False
    with path.open("rb") as file:
        return file.read(2) == b"#!" and file.readline().lstrip(b" \t").startswith(b"/")


def scripts() -> dict[str, str]:
    """List the tracked files that open with a shebang, and their modes.

    Returns:
        Each path's mode in the index, in git's order.

    """
    command = ["ls-files", "-s", "-z", "--", ":!vendor/**"]
    listing = tracked.answer("list the tracked files' modes", command)
    found: dict[str, str] = {}
    for record in tracked.split(listing):
        meta, _, path = record.partition("\t")
        mode = meta.partition(" ")[0]
        if mode in REGULAR and has_shebang(Path(path)):
            found[path] = mode
    return found


def main(argv: list[str]) -> int:
    """Judge every tracked script's mode.

    Returns:
        0: every one is executable, or skipped. 1: one or more are not.

    """
    argparse.ArgumentParser(
        prog="belt exec-bits", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    found = scripts()
    if not found:
        return skipped("no file with a shebang tracked")
    bad = [f"{name}({mode})" for name, mode in found.items() if mode != EXECUTABLE]
    if bad:
        findings.finding(
            "",
            f"tracked scripts missing the executable bit: {' '.join(bad)}",
            [
                "workflows exec these by path; a lost mode is exit 126 after the tag",
                "fix with: chmod +x <file> && git add <file>",
            ],
        )
        return 1
    workflow_command.say(f"{NAME}: {len(found)} scripts executable")
    return 0
