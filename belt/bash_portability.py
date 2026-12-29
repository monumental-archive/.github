r"""lint:bash-portability: no bash 4+ syntax, and every EXIT trap guarded.

macOS ships bash 3.2.57 and always will; runners ship bash 5, so a
bash-4-ism passes CI and fails on the machine the code is written on.
The task's file has the history; this is its
logic (#1911). Two halves:

  bash 4+ syntax in a shell file, or in a `run` value of a workflow or
  an action: `${v,,}` `${v^^}` `${v,}` `${v^}` (case modification),
  `declare -A` / `typeset -A` (associative arrays), `mapfile` /
  `readarray`, and `&>>`. Comment lines are passed over, so
  documenting a forbidden form is not a violation; each hit's number is
  its line's in the file (#3488). A `run` value is one belt/run_values.py
  calls shell: bash or sh, a script an alias reuses read once under
  each. Nothing else of a workflow or an action is read. One that is
  not a regular file is counted and not read.
  EXIT traps in the shell files, task files among them (#2189): belt/exit_trap.py,
  its findings its own; a regular file it cannot decode as UTF-8 is
  exit 2, by name.

The bash 4+ finding names every hit, each file's first as
`  <file>: <n>:<line>` and the rest as `<n>:<line>`; the text went
through bash's `printf %b` and a newline-split read, so it is expanded
and split here the same way (bash 5's escapes, a NUL ending the text,
empty lines dropped). Either half red is exit 1; else one line with
the number of workflows, actions and shell files.

Usage:
  belt bash-portability

reads the tracked workflows and action definitions (belt/selections.py's
`actions`: an action's steps run in its caller's job) and the tracked
shell files, as `shfmt --find` names them among every tracked regular
file outside vendor/ (a list is handed to it, as `xargs` hands one: given
none it walks the directory). A tracked file gone from the working tree
is no regular file, so it is passed over, and is in no count: only
shfmt can say a file is shell. A shfmt that ends with a
status that is not 0 is refused in its own words and with that status,
and one that cannot be started by name (belt/tool_run.py). With no
workflow, action or shell file it says it skipped.

A shell file is read as bytes, as grep reads it. Exit 0 when clean, 1 on
a finding, 2 on a usage error or a file that cannot be read or parsed,
the refusal naming the file. Stdlib only, and yq and shfmt.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from belt import (
    decoded,
    exit_trap,
    findings,
    run_values,
    selections,
    tool_run,
    workflow_command,
)
from belt.skipped import skipped
from belt.tracked import tracked

EXIT_RED = 1
EXIT_ERROR = 2
# What names the shell files among a list of files.
FIND = ["shfmt", "--find"]
# POSIX [[:space:]] within one line.
SPACE = r"[ \t\r\f\v]"
COMMENT = re.compile(rf"{SPACE}*#")
BAD4 = re.compile(
    r"\$\{[A-Za-z_][A-Za-z0-9_]*(\[[^]\n]*\])?(,,|\^\^|,|\^)\}"
    rf"|(declare|typeset){SPACE}+-[A-Za-z]*A"
    rf"|(^|[^A-Za-z_])(mapfile|readarray){SPACE}"
    r"|&>>"
)
TAIL = [
    "these pass in CI and fail locally, which is how a script reaches",
    "a release untested. Use tr, case, or an explicit loop instead.",
]
SIMPLE = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
}
# One escape bash 5's `printf %b` knows, past its backslash: `\c` ends
# the text; an octal escape is \0 and up to three digits, or \1 to \7
# and up to two more; \x takes up to two hex digits, \u four, \U
# eight. Any other backslash is written as it stands.
ESCAPE = re.compile(
    r"\\(?:(?P<stop>c)"
    rf"|(?P<simple>[{re.escape(''.join(SIMPLE))}])"
    r"|(?P<octal>0[0-7]{0,3}|[1-7][0-7]{0,2})"
    r"|x(?P<byte>[0-9A-Fa-f]{1,2})"
    r"|u(?P<short>[0-9A-Fa-f]{1,4})"
    r"|U(?P<long>[0-9A-Fa-f]{1,8}))"
)
BYTE = 0xFF
ASCII = 0x80


def read(path: Path) -> str:
    """Read a file's bytes as grep does, a byte that is not UTF-8 kept as is.

    Returns:
        Its text, each undecodable byte a lone surrogate.

    Raises:
        findings.RefusedError: the file cannot be read.

    """
    try:
        return path.read_bytes().decode(errors="surrogateescape")
    except OSError as err:
        raise findings.RefusedError(
            f"cannot be read: {err}", subject=str(path), status=EXIT_ERROR
        ) from err


def byte(value: int) -> str:
    """Spell one byte as text: ASCII as itself, any other as its surrogate.

    Returns:
        The character.

    """
    value &= BYTE
    return chr(value) if value < ASCII else chr(0xDC00 + value)


def spell(escape: re.Match[str]) -> str:
    """Spell one escape as `printf %b` does.

    Returns:
        Its expansion; a code point past Unicode's last as written.

    """
    match escape.lastgroup:
        case "simple":
            return SIMPLE[escape["simple"]]
        case "octal":
            return byte(int(escape["octal"], 8))
        case "byte":
            return byte(int(escape["byte"], 16))
        case _:
            value = int(escape["short"] or escape["long"], 16)
            return chr(value) if value <= sys.maxunicode else escape[0]


def expand(text: str) -> str:
    r"""Expand backslash escapes as bash 5's `printf %b` does.

    Returns:
        The text expanded, ending where a `\c` stops the output.

    """
    stop = next(
        (escape.start() for escape in ESCAPE.finditer(text) if escape["stop"]), None
    )
    return ESCAPE.sub(spell, text[:stop])


def detail(found: str) -> list[str]:
    r"""Split the hits as `printf "%b\n" | IFS=$'\n' read -d '' -a` did.

    Returns:
        The non-empty lines of the expanded text before any NUL.

    """
    shown = expand(found).partition("\0")[0]
    return [line for line in decoded.lines(shown) if line]


def shown(name: str, numbered: list[tuple[int, str]]) -> str:
    r"""Write one file's hits, each a line's number in the file and the line.

    Returns:
        `\n  <file>: ` and the numbered hits, newline-joined; "" for none.

    """
    if not numbered:
        return ""
    return f"\n  {name}: " + "\n".join(f"{at}:{line}" for at, line in numbered)


def syntax(text: str) -> list[tuple[int, str]]:
    """Find a script's bash 4+ syntax outside comment lines.

    Returns:
        Each line that holds some, with its number in the script.

    """
    return [
        (number, line)
        for number, line in enumerate(decoded.lines(text), start=1)
        if not COMMENT.match(line) and BAD4.search(line)
    ]


def hits(name: str) -> str:
    """Find the bash 4+ syntax of a shell file.

    Returns:
        Its hits as `shown` writes them.

    """
    return shown(name, syntax(read(Path(name))))


def run_hits(name: str) -> str:
    """Find the bash 4+ syntax of a workflow's or an action's `run` values.

    Returns:
        Its hits as `shown` writes them, each line the value's own.

    Raises:
        findings.RefusedError: the file cannot be read or parsed.

    """
    try:
        return shown(
            name,
            [
                (run_values.place(run, number - 1), line)
                for run in run_values.linted(Path(name))
                for number, line in syntax(run.text)
            ],
        )
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=name, status=EXIT_ERROR) from err


def traps(names: list[str]) -> int:
    """Hold the EXIT traps to the guard, through belt/exit_trap.py.

    exit_trap.py reads each file as UTF-8, strictly. A file it could not
    read is refused here first, with this command's status.

    Returns:
        exit_trap.py's status, after its report.

    Raises:
        findings.RefusedError: a file it cannot read, by name.

    """
    for name in names:
        try:
            decoded.text_file(Path(name))
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
    return exit_trap.main(names)


def shell_files(files: list[str]) -> list[str]:
    """Name the shell files among some files, as `shfmt --find` names them.

    The files are handed to shfmt as `xargs` hands them, in as many
    invocations as the argument limit needs; none is no invocation.

    Returns:
        The names it printed, in its order.

    Raises:
        findings.RefusedError: shfmt could not name them, in its own
            words and with its status.

    """
    names: list[str] = []
    for batch in tool_run.batches(FIND, files, tool_run.capacity()):
        try:
            done = subprocess.run([*FIND, *batch], capture_output=True)
        except OSError as err:
            tool_run.unstarted(err, FIND[0])
        if done.returncode != 0:
            raise findings.RefusedError(
                "could not name the shell files:",
                decoded.lines(os.fsdecode(done.stderr)),
                subject=FIND[0],
                status=tool_run.status(done.returncode),
            )
        names += [os.fsdecode(line) for line in done.stdout.split(b"\n") if line]
    return names


def main(argv: list[str]) -> int:
    """Check the tracked workflows, actions and shell files, then their EXIT traps.

    Returns:
        0 when clean, or there is nothing to check; EXIT_RED on a
        finding.

    """
    parser = argparse.ArgumentParser(
        prog="belt bash-portability",
        description=(
            "Check the tracked workflows, actions and shell files,"
            " then their EXIT traps"
        ),
    )
    parser.parse_args(argv)
    scripts = shell_files([n for n in tracked(":!vendor/**") if Path(n).is_file()])
    actions = selections.selected("actions")
    if not actions and not scripts:
        return skipped("nothing to check")
    found = "".join([
        *(run_hits(name) for name in actions if Path(name).is_file()),
        *(hits(name) for name in scripts),
    ])
    trapped = traps(scripts)
    if found:
        findings.finding(
            "", "bash 4+ syntax found (macOS ships 3.2):", [*detail(found), *TAIL]
        )
        return EXIT_RED
    if trapped:
        return EXIT_RED
    workflow_command.say(
        f"lint:bash-portability: {len(actions) + len(scripts)} files clean"
    )
    return 0
