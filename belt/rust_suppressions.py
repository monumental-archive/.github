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

from belt import findings as writer
from belt.decoded import UndecodableError, is_object, load_toml
from belt.tracked import stdin_paths

ALLOW = re.compile(r"\ballow\s*\(")
INNER = re.compile(r"#\s*!\s*\[")
# Rust's identifiers are Unicode (`let é = 1;` compiles), so a word is
# what `\w` matches: a character str.isalnum() accepts, or `_`.
IDENT = re.compile(r"\w+")
COMMENT_MARK = re.compile(r"/\*|\*/")
# What else is not code, from its first character. A string that is not
# closed runs to the end of the text, as an unclosed comment does; a
# quote that opens no char literal is a lifetime's, its name a word.
LITERAL = re.compile(
    r"""
      //[^\n]*                                       # a line comment
    | [bc]?r(?P<hashes>\#*)".*?(?:"(?P=hashes)|\Z)  # a raw string
    | "(?:[^"\\]|\\.)*"?                             # a string, escapes honoured
    | '(?:\\.[^']*'|[^\\]')                           # a char literal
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

    Returns:
        The index after its close, or the end of the text.

    """
    depth = 0
    for mark in COMMENT_MARK.finditer(text, i):
        depth += (
            1 if mark.group() == "/*" else -1
        )  # pragma: no mutate -- the first mark is the opener, so swapped signs meet 0 at the same close
        if depth == 0:
            return mark.end()
    return len(text)


def _skip(text: str, i: int) -> tuple[int, str] | None:
    """Skip whatever at `i` is not code punctuation.

    Returns:
        The index after it, and the code it leaves: a word's own text,
        nothing for a comment or a literal; None when `i` starts code
        punctuation.

    """
    if text.startswith("/*", i):
        return _skip_block_comment(text, i), ""
    literal = LITERAL.match(text, i)
    if literal:
        return literal.end(), ""
    word = IDENT.match(text, i)
    return None if word is None else (word.end(), word.group())


def _attribute(text: str, i: int) -> tuple[int, str]:
    """Read the inner attribute whose `[` is just before `i`.

    Returns:
        The index after its closing `]`, and its code with every
        comment and literal removed, so `allow(` inside a reason or a
        doc string is never read as the attribute's own.

    """
    depth = 1
    code: list[str] = []
    while i < len(text) and depth:
        skipped = _skip(text, i)
        if skipped is not None:
            i, kept = skipped
            code.append(f"{kept} ")
            continue
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
        code.append(text[i])
        i += 1
    return i, "".join(code)


def inner_allows(text: str) -> list[tuple[int, str]]:
    """Find every inner attribute that allows, in source order.

    Returns:
        (line, attribute source with whitespace collapsed) for each
        `#![…]` whose attribute tree holds `allow(`.

    """
    found: list[tuple[int, str]] = []
    i = 0
    while i < len(text):
        opened = INNER.match(text, i)
        if opened:
            end, code = _attribute(text, opened.end())
            if ALLOW.search(code):
                line = text[:i].count("\n") + 1
                found.append((line, " ".join(text[i:end].split())))
            i = end
            continue
        skipped = _skip(text, i)
        i = i + 1 if skipped is None else skipped[0]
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

    Returns:
        One `path:where: what` line per suppression clippy cannot see.

    Raises:
        UndecodableError: the file is not UTF-8, or a manifest is not
            TOML.

    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return []
    if path.name == MANIFEST:
        return [f"{path}: {key}" for key in manifest_allows(load_toml(raw))]
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        msg = "not UTF-8"
        raise UndecodableError(msg) from None
    return [f"{path}:{line}: {attr}" for line, attr in inner_allows(text)]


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
    undecodable = False
    found: list[str] = []
    for name in names:
        try:
            found.extend(findings(Path(name)))
        except UndecodableError as error:
            writer.finding(name, str(error))
            undecodable = True
    if found:
        writer.finding("", "suppression clippy's allow_attributes cannot see:", found)
        writer.finding("", REMEDY, REMEDY_DETAIL)
    return 1 if blanket or undecodable or found else 0
