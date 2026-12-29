"""fix:yaml: move each YAML file's header comment below its document start.

The task's file has the rule; this is its body
(#3464). Reads the files lint:yaml judges (belt/yaml_lint.py) and, in
each that opens with comment or blank lines and then `---`, puts the
`---` first and those lines under it, every byte of them and of the
rest as it was. Any other file is left as it is: what lint:yaml still
finds in one, a missing `---` among them, is a hand edit, and the
status is 0 (#2496). No such YAML tracked is the task's skip.

Usage:
  belt yaml-fix

Exit 0, with a line naming each file rewritten.
"""

import argparse
import re
from pathlib import Path

from belt import findings, workflow_command, yaml_lint
from belt.skipped import skipped
from belt.tracked import tracked

# The comment and blank lines a file opens with, and the document start
# under them.
HEADER = re.compile(rb"\A((?:[ \t]*(?:#.*)?\n)+)(" + yaml_lint.START + rb")")


def main(argv: list[str]) -> int:
    """Open each tracked YAML file with its document start.

    Returns:
        0; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt yaml-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(*yaml_lint.YAML)
    if not files:
        return skipped("no hand-written YAML tracked")
    for path in map(Path, files):
        fixed, moved = HEADER.subn(rb"\2\1", path.read_bytes())
        if moved:
            path.write_bytes(fixed)
            workflow_command.say(
                f"{findings.task_name()}: moved the header below `---` in {path}"
            )
    return 0
