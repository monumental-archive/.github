"""Hold every mutation pragma to the line form and its reason (#1354, #2177).

audit:mutants' Python leg holds each `# pragma: no mutate` to a reason
written at its site, on the line it excludes:

    x = 3  # pragma: no mutate -- the fixture's width, no caller

Only that line form exists. mutmut also reads a region: `# pragma:
no mutate block` (the statement it trails, with its body), and the
context opened by `start` and closed by `end`
(mutmut/mutation/pragma_handling.py). Each of those is red by name. A
region excludes whole AST nodes, so a line added inside one later is
never mutated and never gets a reason; a line pragma covers its line
and nothing else. Whether it hides a mutant at all is the leg's to ask
of mutmut (belt/mutants_python.py, #3177), which reads each pragma's
line here and takes it off with `without`.
The word after `no mutate` is read as mutmut reads it (the first word,
before any comma, after a `:`).

The pragma is a comment, never string text: belt/python_source.py's
comments are read and nothing else, so a test file's fixtures, which
plant pragmas in strings to test this rule, are not sites. (The leg
first found them with `git grep`, and went red on its own fixtures.)

Usage: belt mutation-pragmas FILE... Names every refused pragma and
exits 1; a file the tokenizer cannot read is named and the exit status
is 1, since an unreadable file is a site nobody checked, never a skip. One
that is not UTF-8, or cannot be opened, is refused as every file the belt
reads is (belt/decoded.py).
"""

from __future__ import annotations

import argparse
import tokenize
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, python_source

if TYPE_CHECKING:
    from collections.abc import Iterable

# What mutmut reads as a region rather than one line: a region excludes
# whole AST nodes, so a line added inside one later is never mutated.
REGIONS = ("block", "start", "end")
REASON = " -- "


def pragmas(path: Path) -> list[python_source.Comment]:
    """Find the mutation pragma comments in one file.

    Returns:
        Every comment naming the pragma, in the file's order.

    """
    return [
        comment
        for comment in python_source.comments(decoded.text_file(path))
        if "pragma:" in comment.words and "no mutate" in comment.words
    ]


def without(source: str, dropped: Iterable[python_source.Comment]) -> str:
    """Take comments out of a source, and leave every line in place.

    The last goes first, so each is where it was read when its turn comes.

    Returns:
        The source without them.

    """
    for comment in sorted(dropped, reverse=True):
        end = comment.offset + len(comment.words)
        source = source[: comment.offset] + source[end:]
    return source


def word(comment: str) -> str:
    """Read the word mutmut reads after `no mutate`.

    Returns:
        The first word before any comma, `--` for a reason, or "".

    """
    rest = comment.partition("no mutate")[2].strip()
    words = rest.lstrip(": ").partition(",")[0].split()
    return words[0] if words else ""


def refusal(comment: str) -> str | None:
    """Judge one pragma comment.

    Returns:
        Why it is refused, or None for the line form with its reason.

    """
    said = word(comment)
    if said in REGIONS:
        return (
            f"# pragma: no mutate {said} — only the line form exists;"
            " mark each line, with its reason"
        )
    reason = comment.partition("no mutate")[2].partition(REASON)[2]
    if not reason.strip():
        return "# pragma: no mutate with no reason — write it after ' -- '"
    return None


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    files: list[str]


def main(argv: list[str]) -> int:
    """Judge every pragma comment in the named files.

    Returns:
        0 when every pragma is the line form with its reason, 1 otherwise.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutation-pragmas",
        description="Judge every pragma comment in the named files",
    )
    parser.add_argument("files", nargs="*", metavar="FILE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    status = 0
    for name in args.files:
        try:
            found = pragmas(Path(name))
        except (SyntaxError, tokenize.TokenError) as bad:
            findings.finding(name, f"could not tokenize: {bad}")
            status = 1
            continue
        for comment in found:
            why = refusal(comment.words)
            if why is not None:
                findings.finding(
                    f"{name}:{comment.line}",
                    why,
                    [
                        (
                            "an exclusion records a mutant the suite cannot kill;"
                            " say why at the site"
                        )
                    ],
                )
                status = 1
    return status
