r"""lint:bash-portability: no bash 4+ syntax, and every EXIT trap guarded.

macOS ships bash 3.2.57 and always will; runners ship bash 5, so a
bash-4-ism passes CI and fails on the machine the code is written on.
The task's comment in mise/config.toml has the history; this is its
logic (#1911). Two halves:

  bash 4+ syntax in a workflow or a shell file: `${v,,}` `${v^^}`
  `${v,}` `${v^}` (case modification), `declare -A` / `typeset -A`
  (associative arrays), `mapfile` / `readarray`, and `&>>`. Comment
  lines are dropped first, so documenting a forbidden form is not a
  violation, and each hit's number is its line's in what is left, as
  `grep -v | grep -n` numbered it. A named file that is not a regular
  file is counted and not read.
  EXIT traps in the shell files, task files among them (#2189): belt/exit_trap.py,
  its findings its own; a regular file it cannot decode as UTF-8 is
  exit 2, by name.

The bash 4+ finding names every hit, each file's first as
`  <file>: <n>:<line>` and the rest as `<n>:<line>`; the text went
through bash's `printf %b` and a newline-split read, so it is expanded
and split here the same way (bash 5's escapes, a NUL ending the text,
empty lines dropped). Either half red is exit 1; else one line with
the number of workflows and shell files.

Usage:
  belt bash-portability --workflows WORKFLOW... --scripts SCRIPT...

Each file is read as bytes, as grep reads it. Exit 0 when clean, 1 on
a finding, 2 on a usage or read error. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from belt import decoded, exit_trap, findings

EXIT_RED = 1
EXIT_ERROR = 2
# The three lists, split by two separators.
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
        ValueError: the file cannot be read.

    """
    try:
        return path.read_bytes().decode(errors="surrogateescape")
    except OSError as err:
        msg = f"{path}: cannot be read: {err}"
        raise ValueError(msg) from err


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
    return [line for line in shown.split("\n") if line]


def hits(name: str, text: str) -> str:
    r"""Find a file's bash 4+ syntax outside comment lines.

    Returns:
        `\n  <file>: ` and the numbered hits, newline-joined; "" for none.

    """
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    kept = [line for line in lines if not COMMENT.match(line)]
    numbered = [
        f"{number}:{line}"
        for number, line in enumerate(kept, start=1)
        if BAD4.search(line)
    ]
    return f"\n  {name}: " + "\n".join(numbered) if numbered else ""


def traps(names: list[str]) -> int:
    """Hold the EXIT traps to the guard, through belt/exit_trap.py.

    exit_trap.py reads each file as UTF-8, strictly, and its error does
    not name the file, so a regular file it could not decode is named
    here first.

    Returns:
        exit_trap.py's status, after its report; EXIT_ERROR after the
        finding that names a file it cannot read.

    """
    for name in names:
        path = Path(name)
        if not path.is_file():
            continue
        try:
            decoded.load_text(path.read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            findings.finding("", f"{name}: {err}")
            return EXIT_ERROR
    try:
        return exit_trap.main(names)
    except (OSError, decoded.UndecodableError) as err:
        findings.finding("", f"belt/exit_trap.py cannot read a file: {err}")
        return EXIT_ERROR


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    workflows: list[str]
    scripts: list[str]


def main(argv: list[str]) -> int:
    """Check the workflows and shell files, then their EXIT traps.

    Returns:
        0 when clean, EXIT_RED on a finding, EXIT_ERROR on a usage or
        read error.

    """
    parser = argparse.ArgumentParser(
        prog="belt bash-portability",
        description="Check the workflows and shell files, then their EXIT traps",
    )
    parser.add_argument(
        "--workflows", nargs="*", default=list[str](), metavar="WORKFLOW"
    )
    parser.add_argument("--scripts", nargs="*", default=list[str](), metavar="SCRIPT")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    flows, scripts = args.workflows, args.scripts
    files = flows + scripts
    try:
        found = "".join(hits(n, read(Path(n))) for n in files if Path(n).is_file())
    except ValueError as err:
        findings.finding("", str(err))
        return EXIT_ERROR
    trapped = traps(scripts)
    if trapped == EXIT_ERROR:
        return EXIT_ERROR
    if found:
        findings.finding(
            "", "bash 4+ syntax found (macOS ships 3.2):", [*detail(found), *TAIL]
        )
        return EXIT_RED
    if trapped:
        return EXIT_RED
    print(f"lint:bash-portability: {len(files)} files clean")
    return 0
