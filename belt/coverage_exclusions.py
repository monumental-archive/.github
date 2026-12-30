"""Refuse coverage-exclusion markers in tracked source (#1522).

The org's testing standard (CONTRIBUTING.md, "No number can be
bought") forbids excluding code from coverage: an excluded line is a
number bought, not earned. This is the rule's enforcement, for the
languages the belt measures. There is no allow-list and no per-site
escape, because the standard has none.

Reads the tracked files of those languages, outside `vendor/` (#1986),
and reports, per finding, the file, the line and the rule. A tree that
tracks none skips clean (#2706). Exits 1 on any finding.

A marker is a token of its language, and is taken from the belt's one
reader of that language, so it is found wherever it stands and however it
is laid out, and one quoted in a string (a test fixture's text) is not a
finding (#3838). A finding's line is where the token opens. By language:

- Python: a comment, read by belt/python_source.py. A file that does not
  tokenize is read by the line, as Go is.
- Rust: an attribute, `#[...]` or `#![...]`, read by belt/rust_source.py,
  without the comments and literals inside it.
- TypeScript and JavaScript: a comment, read by belt/script_source.py.
- Go: a line, with the text quoted on it removed. Both of its markers are
  line comments by Go's own rule.
"""

import argparse
import re
import tokenize
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    decoded,
    findings,
    python_source,
    rust_source,
    script_source,
    tracked,
    workflow_command,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Iterable

PYTHON = frozenset({".py", ".pyi"})
RUST = frozenset({".rs"})
GO = frozenset({".go"})
# The files the lint reads: every language above, vendored code aside.
PATHSPECS = (
    ":!vendor/**",
    "*.py",
    "*.pyi",
    "*.rs",
    "*.go",
    "*.ts",
    "*.tsx",
    "*.mts",
    "*.cts",
    "*.js",
    "*.jsx",
    "*.mjs",
    "*.cjs",
)


class Rule(NamedTuple):
    """One kind of marker: its name and the pattern that finds it."""

    name: str
    pattern: re.Pattern[str]


# coverage.py's own default exclusion patterns, for lines and branches.
PYTHON_RULES = (
    Rule(
        "python: pragma no cover",
        re.compile(r"#\s*pragma[:\s]?\s*no\s*cover", re.IGNORECASE),
    ),
    Rule(
        "python: pragma no branch",
        re.compile(r"#\s*pragma[:\s]?\s*no\s*branch", re.IGNORECASE),
    ),
)
# Matched on an attribute's code, which opens at its `#`. cargo-llvm-cov
# sets `coverage`, and `coverage_nightly` beside it on a nightly.
RUST_RULES = (
    Rule("rust: coverage(off)", re.compile(r"\bcoverage\s*\(\s*off\s*\)")),
    Rule(
        "rust: cfg(coverage)",
        re.compile(
            r"\A#\s*!?\s*\[\s*cfg(?:_attr)?\s*\(.*\bcoverage(?:_nightly)?\b", re.DOTALL
        ),
    ),
)
# Matched on a comment's text.
SCRIPT_RULES = (
    Rule("script: istanbul ignore", re.compile(r"\bistanbul\s+ignore\b")),
    Rule("script: c8 ignore", re.compile(r"\bc8\s+ignore\b")),
    Rule("script: v8 ignore", re.compile(r"\bv8\s+ignore\b")),
    Rule("script: node:coverage ignore", re.compile(r"\bnode:coverage\s+ignore\b")),
)
GO_RULES = (
    Rule(
        "go: build constraint on coverage",
        re.compile(r"^\s*//\s*(?:go:build|\+build)\b.*\bcoverage\b"),
    ),
    Rule("go: coverage:ignore", re.compile(r"//\s*coverage:ignore\b")),
)

# Quoted text on one line: double, single and backtick quotes, with
# backslash escapes. Removed before a line is matched, so a marker in a
# string is not a marker.
QUOTED = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`')


class Finding(NamedTuple):
    """One marker, where it is and what it is."""

    path: str
    line: int
    rule: str


def match(rules: tuple[Rule, ...], text: str) -> str | None:
    """Name the first rule `text` breaks.

    Returns:
        The rule's name, or None.

    """
    for rule in rules:
        if rule.pattern.search(text):
            return rule.name
    return None


def named(
    path: str, rules: tuple[Rule, ...], read: Iterable[tuple[int, str]]
) -> list[Finding]:
    """Match each piece of a file, given with the line it opens on.

    Returns:
        A finding for each piece that breaks a rule, in the pieces' order.

    """
    return [
        Finding(path, line, name)
        for line, text in read
        if (name := match(rules, text)) is not None
    ]


def by_line(path: str, text: str, rules: tuple[Rule, ...]) -> list[Finding]:
    """Match every line, quoted text removed.

    Returns:
        The findings, in line order.

    """
    bare = (QUOTED.sub('""', line) for line in decoded.lines(text))
    return named(path, rules, enumerate(bare, start=1))


def python(path: str, text: str) -> list[Finding]:
    """Match Python comments only.

    Returns:
        The findings, in line order.

    """
    try:
        comments = python_source.comments(text)
    except tokenize.TokenError, SyntaxError:
        return by_line(path, text, PYTHON_RULES)
    return named(path, PYTHON_RULES, ((each.line, each.words) for each in comments))


def rust(path: str, text: str) -> list[Finding]:
    """Match Rust attributes only, by their code.

    Returns:
        The findings, in the attributes' order.

    """
    read = rust_source.attributes(text)
    return named(path, RUST_RULES, ((each.line, each.code) for each in read))


def script(path: str, text: str) -> list[Finding]:
    """Match JavaScript or TypeScript comments only.

    Returns:
        The findings, in the comments' order.

    """
    return named(path, SCRIPT_RULES, script_source.script_comments(text))


def scan(path: str) -> list[Finding]:
    """Read one file by its language.

    Returns:
        The findings, or none for a language this does not read.

    """
    suffix = Path(path).suffix
    text = Path(path).read_bytes().decode(errors="replace")
    if suffix in PYTHON:
        return python(path, text)
    if suffix in RUST:
        return rust(path, text)
    if suffix in script_source.SUFFIXES:
        return script(path, text)
    if suffix in GO:
        return by_line(path, text, GO_RULES)
    return []


def main(argv: list[str]) -> int:
    """Scan the tracked source and report.

    Returns:
        0 when no file holds an exclusion or none is tracked, 1 otherwise.

    """
    argparse.ArgumentParser(
        prog="belt coverage-exclusions",
        description="Scan the tracked source and report",
    ).parse_args(argv)
    paths = tracked.files(*PATHSPECS)
    if not paths:
        return skipped("no Python, Rust, Go, TypeScript or JavaScript tracked")
    found = [f for p in paths for f in scan(p)]
    for each in found:
        findings.finding(f"{each.path}:{each.line}", each.rule)
    if found:
        findings.finding(
            "",
            f"{len(found)} coverage exclusion(s).",
            [
                'The testing standard forbids them (CONTRIBUTING.md, "No number',
                'can be bought"): an excluded line is a bought number. Test the',
                "code, or delete code no test can reach. There is no allow-list.",
            ],
        )
        return 1
    workflow_command.say(
        f"lint:coverage-exclusions: {len(paths)} file(s), no coverage exclusions"
    )
    return 0
