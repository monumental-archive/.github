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

Only a comment counts, and the form must open the comment's text (or
one of its lines, past a JSDoc `*`), which is where biome reads it:
measured, `/** biome-ignore-all … */` and a block comment's second
line are honoured, and the form mid-sentence is not. The text inside a
string, a template literal or a regex is not a suppression, so each
language biome parses is read by a small lexer rather than a line grep:

- JavaScript and TypeScript: belt/script_source.py's.
- JSON and JSONC: `//` and `/* */`, and double-quoted strings.
- CSS: `/* */` only, and quoted strings.
- GraphQL: `#` comments, and quoted and block strings.
"""

import argparse
import re
from pathlib import Path

from belt import decoded, findings
from belt.script_source import (
    BLOCK,
    DOUBLE,
    LINE,
    SINGLE,
    SUFFIXES,
    Comment,
    line_at,
    script_comments,
)
from belt.tracked import stdin_paths

FORM = re.compile(r"biome-ignore-(?:all|start|end)(?![\w-])")
JSON = frozenset({".json", ".jsonc"})
CSS = frozenset({".css"})
GRAPHQL = frozenset({".graphql", ".gql"})
HEAD = "a biome ignore wider than one line, which biome never re-checks:"
REMEDY = (
    "a file-wide or range ignore suppresses silently once its reason is gone;",
    "biome reports only the one-line form when it suppresses nothing. Instead:",
    "  // biome-ignore <rule>: <why> above the one line the finding lands on,",
    "  or a config change where the rule is wrong for a whole class of file",
)

# JSON, CSS and GraphQL hold no state, so each is one scan, left to
# right; a GraphQL block string is passed over whole.
_HASH = r"#(?P<line>[^\n]*)"
_TRIPLE = r'"""[\s\S]*?(?:"""|\Z)'
JSON_TOKENS = re.compile(f"{LINE}|{BLOCK}|{DOUBLE}")
CSS_TOKENS = re.compile(f"{BLOCK}|{SINGLE}|{DOUBLE}")
GRAPHQL_TOKENS = re.compile(f"{_HASH}|{_TRIPLE}|{DOUBLE}")


def plain_comments(text: str, tokens: re.Pattern[str]) -> list[Comment]:
    """Find every comment in JSON, CSS or GraphQL.

    `tokens` is the language's: a GraphQL block string (`\"\"\"`) is
    one string, passed over whole.

    Returns:
        (line, text) for each comment, markers removed, in order.

    """
    return [
        (line_at(text, token.start()), token[token.lastgroup])
        for token in tokens.finditer(text)
        if token.lastgroup is not None
    ]


def comments(path: Path, text: str) -> list[Comment]:
    """Find every comment in a file biome parses, by its extension.

    Returns:
        (line, text) for each comment; none for an extension biome
        is not handed.

    """
    suffix = path.suffix.lower()
    if suffix in SUFFIXES:
        return script_comments(text)
    if suffix in JSON:
        return plain_comments(text, JSON_TOKENS)
    if suffix in CSS:
        return plain_comments(text, CSS_TOKENS)
    if suffix in GRAPHQL:
        return plain_comments(text, GRAPHQL_TOKENS)
    return []


def wide_ignores(path: Path, text: str) -> list[tuple[int, str]]:
    """Find every file-wide or range ignore biome would honour.

    A comment's text, or any line of it past leading space and `*`,
    must open with the form, as biome reads one.

    Returns:
        (line, form) for each, in order.

    """
    found: list[tuple[int, str]] = []
    for first, body in comments(path, text):
        for offset, line in enumerate(body.split("\n")):
            opened = FORM.match(line.lstrip().lstrip("*").lstrip())
            if opened:
                found.append((first + offset, opened.group(0)))
    return found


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
        ignores = wide_ignores(path, text)
        found.extend(f"{name}:{line}: {form}" for line, form in ignores)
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
