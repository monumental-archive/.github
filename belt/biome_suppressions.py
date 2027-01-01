"""Find the biome ignores biome never re-checks (#2137).

The org's rule is that a suppression must be able to go stale loudly:
for Rust every suppression is an `#[expect]` (#1857,
rust_suppressions.py). biome keeps the rule for its one-line form
only. A `biome-ignore` that suppresses nothing is reported
(`suppressions/unused`); a file-wide `biome-ignore-all` and a range's
`biome-ignore-start` / `biome-ignore-end` are not, so they outlive
their reason silently and widen to hide new findings. Measured with
the belt's biome 2.5.7 on a file with nothing to suppress, and again
on 2.6.9.

`lint:biome` (belt/biome.py) calls `check` in process on the tracked
files it hands to biome: no second tree walk. `belt
biome-suppressions` reads the same list NUL-separated on stdin
(belt/tracked.py, #1986). Each wide ignore is refused as `path:line:
form`, then the remedy, and the command exits 1; it prints nothing
and exits 0 when clean. A tracked path missing from the working tree
is passed over; a file that is not UTF-8 is refused by name.

A line that holds one of the three forms is refused, whatever the
words stand in (#3863). Telling a comment from a string, a template
literal, a regex or JSX text takes the language's parser, which the belt
does not have, and a reader written by hand loses a comment biome
honours. So the words are refused in a literal and in prose too, where
biome passes over them, and such text is written so that the line does
not hold them.
"""

import argparse
import re
from pathlib import Path

from belt import decoded, findings
from belt.tracked import stdin_paths

FORM = re.compile(r"biome-ignore-(?:all|start|end)(?![\w-])")
HEAD = "a biome ignore wider than one line, which biome never re-checks:"
REMEDY = (
    "a file-wide or range ignore suppresses silently once its reason is gone;",
    "biome reports only the one-line form when it suppresses nothing. Instead:",
    "  // biome-ignore <rule>: <why> above the one line the finding lands on,",
    "  or a config change where the rule is wrong for a whole class of file",
    "Where the words are no comment, write the text so that no line holds them.",
)


def wide_ignores(text: str) -> list[tuple[int, str]]:
    """Find every form of a file-wide or range ignore, by the line.

    Returns:
        (line, form) for each, in order.

    """
    return [
        (number, form[0])
        for number, line in enumerate(decoded.lines(text), start=1)
        for form in FORM.finditer(line)
    ]


def check(names: list[str]) -> None:
    """Check the named paths and refuse every wide ignore.

    A file that cannot be read, or is not UTF-8, is refused by name and
    stops only its own scan: every other path is still judged, and every
    refusal is raised together after the last (#2500). One gone from the
    tree is passed over.

    Raises:
        ExceptionGroup: each file that does not read, then the wide
            ignores and their remedy, each a `findings.RefusedError`.

    """
    refused: list[findings.RefusedError] = []
    found: list[str] = []
    for name in names:
        path = Path(name)
        try:
            text = decoded.text_file(path)
        except decoded.AbsentError:
            continue
        except decoded.UndecodableError as err:
            refused.append(findings.RefusedError(str(err), subject=name))
            continue
        found.extend(f"{name}:{line}: {form}" for line, form in wide_ignores(text))
    if found:
        refused.extend((
            findings.RefusedError(HEAD, found),
            findings.RefusedError("suppress one line, or change the config", REMEDY),
        ))
    if refused:
        raise ExceptionGroup("biome suppressions", refused)


def main(argv: list[str]) -> int:
    """Check every path on stdin.

    Every refusal `check` finds is raised, one group.

    Returns:
        0 clean.

    """
    argparse.ArgumentParser(
        prog="belt biome-suppressions", description="Check every path on stdin"
    ).parse_args(argv)
    check(stdin_paths())
    return 0
