"""Write a step's outputs for a workflow's own shell (#3735).

    belt step-output text [--variable] NAME
    belt step-output lines NAME...

A step whose shell has a value it did not write itself (a program's
answer, a file's text or name, an input) hands it here on stdin: written
by the shell as `name=value`, a line end in it began an output of the
text's author's choosing. workflow_command.py's `assign` is the writer.

- `text`: stdin is the value of the output NAME, whole, its last line end
  dropped, as the shell's `$(...)` and `<<<` leave one. `--variable` sets
  a variable of the job, in GITHUB_ENV, in place of an output.
- `lines`: stdin is what a program prints, `name=value` lines among it.
  The value of each NAME is that output's, a NAME with no line has none,
  and every other line is printed for the log. A NAME given twice is
  refused: the runner would keep the last, and nothing says which the
  program meant.

Exit status: 0 written, else the refusal's.
"""

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings, inputs, typed_std, workflow_command

if TYPE_CHECKING:
    from collections.abc import Collection


def named(text: str, names: Collection[str]) -> dict[str, str]:
    """Take the named outputs out of what a program printed.

    Every other line is said in the log.

    Returns:
        Each name that has a line, and its value.

    Raises:
        findings.RefusedError: a name has two lines.

    """
    outputs: dict[str, str] = {}
    for line in text.removesuffix("\n").split("\n") if text else ():
        name, given, value = line.partition("=")
        if not given or name not in names:
            workflow_command.say(line)
        elif name in outputs:
            msg = f"the program gave the output {name} twice"
            raise findings.RefusedError(msg, annotate=True)
        else:
            outputs[name] = value
    return outputs


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    form: str
    variable: bool
    name: str
    names: list[str]


def main(argv: list[str]) -> int:
    """Write what stdin holds as the outputs named.

    Returns:
        0; a file the runner does not name, and a name given twice, end
        the command at the launcher.

    """
    parser = argparse.ArgumentParser(
        prog="belt step-output", description="Write a step's outputs from stdin"
    )
    forms = parser.add_subparsers(dest="form", required=True)
    text = forms.add_parser("text", help="stdin is one output's value")
    text.add_argument(
        "--variable", action="store_true", help="set a variable of the job instead"
    )
    text.add_argument("name", metavar="NAME")
    lines = forms.add_parser("lines", help="stdin holds name=value lines")
    lines.add_argument("names", metavar="NAME", nargs="+")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    given = os.fsdecode(typed_std.stdin_bytes())
    if args.form == "lines":
        file = Path(inputs.required("GITHUB_OUTPUT"))
        workflow_command.assign(file, named(given, args.names))
        return 0
    file = Path(inputs.required("GITHUB_ENV" if args.variable else "GITHUB_OUTPUT"))
    workflow_command.assign(file, {args.name: given.removesuffix("\n")})
    return 0
