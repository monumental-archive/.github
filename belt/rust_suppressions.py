"""Find the Rust suppressions clippy cannot see (#1857).

The org's rule is that every suppression is an `#[expect]`: an expect
errors once the lint it excuses stops firing, and an allow never does.
clippy's `allow_attributes` enforces the rule for OUTER attributes
only. Two forms compile past it, measured under the belt's own clippy
command:

- an inner attribute that allows, plain or under `cfg_attr`
  (`#![allow(…)]`, `#![cfg_attr(test, allow(…))]`), for any lint;
- an `allow` level in a manifest's `[lints.*]` or
  `[workspace.lints.*]` tables, string or table form. A `[lints.rust]`
  allow silences rustc's lint today, because `-D warnings` raises
  warn-level lints and leaves an allowed one alone; a `[lints.clippy]`
  allow loses to the belt's later `-D` flags today and would win the
  day the flag order changed. One rule for every tool's table.

Reads tracked paths, NUL-separated on stdin (`org_tracked`, #1986), or
as a list from `check`, which belt/rust_lint.py calls (#1911): each
`Cargo.toml` is decoded with `tomllib` (through `decoded`, never
grepped), every other path is read as Rust source. Prints one finding
per line to stderr, then the remedy, and exits 1; prints nothing and
exits 0 when clean.
A tracked path missing from the working tree is not a build input and
is passed over, as the task's other per-file checks pass it over.

A crate-level allow or expect of a whole clippy GROUP is refused
alongside all of that, line by line, with its own message: the grep
`lint:rust` ran in its body until the body's line debt asked for it
here (#1857). Every path meets both checks and every finding is said
before the one red (#2500).

The source scan is a small lexer, not a line grep: rustfmt breaks a
long `#![cfg_attr(…)]` across lines, and a doc comment, a string or a
block comment can hold the text `#![allow(` without being an
attribute. An inner `#![expect(…)]` stays legal everywhere.
"""

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings as writer
from belt.decoded import UndecodableError, is_object, load_text, load_toml
from belt.tracked import stdin_paths

if TYPE_CHECKING:
    from collections.abc import Iterator

ALLOW = re.compile(r"\ballow\s*\(")
COMMENT_MARK = re.compile(r"/\*|\*/")
# One token of Rust source, named by its group: a block comment's
# opener (the comment itself is nested, so `_skip_block_comment` finds
# its close), a literal, an inner attribute's opener, a bracket, a word,
# or one character of punctuation (no group). A literal is what is not
# code: a line comment, or a string or char. A string that is not closed
# runs to the end of the text, as an unclosed comment does; a quote that
# opens no char literal is a lifetime's, its name a word. Rust's
# identifiers are Unicode (`let é = 1;` compiles), so a word is what
# `\w` matches: a character str.isalnum() accepts, or `_`.
TOKEN = re.compile(
    r"""
      (?P<comment>/\*)
    | (?P<literal>
        //[^\n]*                                       # a line comment
      | [bc]?r(?P<hashes>\#*)".*?(?:"(?P=hashes)|\Z)  # a raw string
      | "(?:[^"\\]|\\.)*"?                             # a string, escapes honoured
      | '(?:\\.[^']*'|[^\\]')                           # a char literal
      )
    | (?P<inner>\#\s*!\s*\[)
    | (?P<open>\[)
    | (?P<close>\])
    | (?P<word>\w+)
    | .
    """,
    re.VERBOSE | re.DOTALL,
)
MANIFEST = "Cargo.toml"
# A crate-level allow or expect of a whole clippy group: line by line,
# the grep this replaced, and refused with its own message.
GROUPS = (
    "all|pedantic|nursery|cargo|restriction|style|complexity|perf"
    "|correctness|suspicious"
)
GROUP = re.compile(
    rf"^[^\S\n]*#!\[(allow|expect)\([^]\n]*clippy::({GROUPS})\b", re.MULTILINE
)
GROUP_MESSAGE = (
    "a group allow silences every level this task sets and the gate still goes green",
    "suppress one lint at the narrowest scope instead, with a reason:",
    '  #[expect(clippy::the_lint, reason = "why this code is right as written")]',
    "an expect fails once it stops being needed; an allow rots silently",
)
REMEDY = "a suppression clippy cannot see is not the org's exception mechanism"
REMEDY_DETAIL = (
    "suppress one lint at the narrowest scope instead, with a reason:",
    '  #[expect(the_lint, reason = "why this code is right as written")]',
    '  #![expect(the_lint, reason = "…")] where a whole module needs it',
    "an expect fails once it stops being needed; an allow rots silently",
)


def _skip_block_comment(text: str, i: int) -> int:
    """Skip a block comment, nested ones included, opening at `i`.

    The comment its `/*` opens is depth one, and the marks after the
    opener raise or lower it.

    Returns:
        The index after its close, or the end of the text.

    """
    depth = 1
    for mark in COMMENT_MARK.finditer(text, i + 2):
        depth += 1 if mark.group() == "/*" else -1
        if depth == 0:
            return mark.end()
    return len(text)


def _tokens(text: str) -> Iterator[tuple[str | None, int, int]]:
    """Read the text token by token, from its start to its end.

    Yields:
        (kind, start, end) for each token: its group's name in TOKEN,
        None for punctuation.

    """
    i = 0
    while (token := TOKEN.match(text, i)) is not None:
        kind = token.lastgroup
        end = _skip_block_comment(text, i) if kind == "comment" else token.end()
        yield kind, i, end
        i = end


def _attribute(
    text: str, tokens: Iterator[tuple[str | None, int, int]]
) -> tuple[int, str]:
    """Read the inner attribute whose `[` the tokens have just passed.

    Returns:
        The index after its closing `]`, and its code with every
        comment and literal a space, so `allow(` inside a reason or a
        doc string is never read as the attribute's own.

    """
    depth = 1
    code: list[str] = []
    for kind, start, end in tokens:
        if kind in {"open", "inner"}:
            depth += 1
        elif kind == "close":
            depth -= 1
        code.append(" " if kind in {"comment", "literal"} else text[start:end])
        if depth == 0:
            return end, "".join(code)
    return len(text), "".join(code)


def inner_allows(text: str) -> list[tuple[int, str]]:
    """Find every inner attribute that allows, in source order.

    Returns:
        (line, attribute source with whitespace collapsed) for each
        `#![…]` whose attribute tree holds `allow(`.

    """
    found: list[tuple[int, str]] = []
    tokens = _tokens(text)
    for kind, start, _ in tokens:
        if kind != "inner":
            continue
        end, code = _attribute(text, tokens)
        if ALLOW.search(code):
            line = text[:start].count("\n") + 1
            found.append((line, " ".join(text[start:end].split())))
    return found


def manifest_allows(manifest: dict[str, object]) -> list[str]:
    """Find every `allow` level in a manifest's lint tables.

    Returns:
        `[table.tool] lint = "allow"` for each: `[lints.*]` first,
        then `[workspace.lints.*]`, each in document order. A
        tool table's lint is either a level string or a table whose
        `level` is one; `[lints] workspace = true` is no tool table.

    """
    found: list[str] = []
    workspace = manifest.get("workspace")
    tables = (
        ("lints", manifest.get("lints")),
        ("workspace.lints", workspace.get("lints") if is_object(workspace) else None),
    )
    for prefix, lints in tables:
        if not is_object(lints):
            continue
        for tool, entries in lints.items():
            if not is_object(entries):
                continue
            for lint, value in entries.items():
                level = value.get("level") if is_object(value) else value
                if level == "allow":
                    found.append(f'[{prefix}.{tool}] {lint} = "allow"')
    return found


def findings(path: Path) -> list[str]:
    """Check one tracked path.

    A source that is not UTF-8, or a manifest that is not TOML, is
    refused by `decoded`'s readers, their UndecodableError raised on.

    Returns:
        One `path:where: what` line per suppression clippy cannot see.

    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return []
    if path.name == MANIFEST:
        return [f"{path}: {key}" for key in manifest_allows(load_toml(raw))]
    return [f"{path}:{line}: {attr}" for line, attr in inner_allows(load_text(raw))]


def group_suppressed(path: Path) -> bool:
    """Say whether a source suppresses a whole clippy group crate-wide.

    Returns:
        True when a line opens `#![allow(` or `#![expect(` naming a
        group; False for a manifest or a path not in the tree.

    """
    if path.name == MANIFEST:
        return False
    try:
        text = path.read_bytes().decode(errors="replace")
    except FileNotFoundError:
        return False
    return GROUP.search(text) is not None


def main(argv: list[str]) -> int:
    """Check every path on stdin and report what clippy cannot see.

    Returns:
        A process exit status: 0 clean, 1 on any finding or refusal.

    """
    argparse.ArgumentParser(
        prog="belt rust-suppressions",
        description="Check every path on stdin and report what clippy cannot see",
    ).parse_args(argv)
    return check(stdin_paths())


def check(names: list[str]) -> int:
    """Check the named paths and report what clippy cannot see.

    Every path is judged by both checks, and every finding is said
    before the one red (#2500): a group suppression, or a file that
    cannot be decoded, hides nothing found in the others.

    Returns:
        A process exit status: 0 clean, 1 on any finding or refusal.

    """
    blanket = [name for name in names if group_suppressed(Path(name))]
    if blanket:
        writer.finding(
            "",
            " ".join(["crate-level suppression of a whole clippy group:", *blanket]),
            GROUP_MESSAGE,
        )
    refused: list[tuple[str, str]] = []
    found: list[str] = []
    for name in names:
        try:
            found.extend(findings(Path(name)))
        except UndecodableError as error:
            refused.append((name, str(error)))
    for name, why in refused:
        writer.finding(name, why)
    if found:
        writer.finding("", "suppression clippy's allow_attributes cannot see:", found)
        writer.finding("", REMEDY, REMEDY_DETAIL)
    return 1 if blanket or refused or found else 0
