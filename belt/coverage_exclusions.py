"""Refuse coverage-exclusion markers in tracked source (#1522).

The org's testing standard (CONTRIBUTING.md, "No number can be
bought") forbids excluding code from coverage: an excluded line is a
number bought, not earned. This is the rule's enforcement, for the
languages the belt measures. There is no allow-list and no per-site
escape, because the standard has none.

Reads the tracked files of those languages, outside `vendor/` (#1986),
and reports, per finding, the file, the line and the rule. A tree that
tracks none skips clean (#2706). Exits 1 on any finding.

How each language is read:

- Python: its comments, by belt/python_source.py, so a marker quoted in a
  string (a test fixture's text) is not a finding. A file that does not
  tokenize is read by the line.
- Rust: its attributes, `#[...]` or `#![...]`, by belt/rust_source.py,
  without the comments and literals inside them, so one is found wherever
  it stands and however it is laid out, on the line it opens (#3838).
- TypeScript and JavaScript: the whole text, as it is, since a hint's words
  may stand on two lines of one comment. A finding is on the line its words
  start on.
- Go: by the line, as it is. Neither of its markers spans two.

The belt has no parser to tell a comment in a script or in Go from a
string, a regex or JSX text, and a reader written by hand loses a marker
the tool obeys (#3863). So a marker's words are a finding there wherever
they stand, and text that is no marker is written so that the file does
not hold them.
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
    tracked,
    workflow_command,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Iterable

PYTHON = frozenset({".py", ".pyi"})
RUST = frozenset({".rs"})
SCRIPT = frozenset({".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"})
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
# A hint, by the tool it names. U+FEFF is white space to JavaScript's `\s`,
# which the tools read it by, and not to Python's.
SCRIPT_HINT = re.compile(r"(?P<tool>istanbul|c8|v8|node:coverage)[\s\ufeff]+ignore\b")
# A build constraint is a line of its own to Go, which opens at its `//`.
GO_RULES = (
    Rule(
        "go: build constraint on coverage",
        re.compile(r"^\s*//\s*(?:go:build|\+build)\b.*\bcoverage\b"),
    ),
    Rule("go: coverage:ignore", re.compile(r"coverage:ignore\b")),
)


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
    """Match every line as it is.

    Returns:
        The findings, in line order.

    """
    return named(path, rules, enumerate(decoded.lines(text), start=1))


def script(path: str, text: str) -> list[Finding]:
    """Match a script's whole text, as it is.

    Returns:
        A finding for each hint, on the line it starts on, in order.

    """
    return [
        Finding(
            path,
            text.count("\n", 0, hint.start()) + 1,
            f"script: {hint['tool']} ignore",
        )
        for hint in SCRIPT_HINT.finditer(text)
    ]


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
    if suffix in SCRIPT:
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
                "Where the words in a script or in Go are no marker, write the",
                "text so that the file does not hold them.",
            ],
        )
        return 1
    workflow_command.say(
        f"lint:coverage-exclusions: {len(paths)} file(s), no coverage exclusions"
    )
    return 0
