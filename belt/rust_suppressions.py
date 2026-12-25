"""Find the Rust suppressions clippy cannot see (#1857).

The org's rule is that every suppression is an `#[expect]`: an expect
errors once the lint it excuses stops firing, and an allow never does.
clippy's `allow_attributes` enforces the rule for OUTER attributes
only. Three forms compile past it, measured under the belt's own clippy
command:

- an inner attribute that allows, plain or under `cfg_attr`
  (`#![allow(…)]`, `#![cfg_attr(test, allow(…))]`), for any lint;
- an `allow` level in a manifest's `[lints.*]` or
  `[workspace.lints.*]` tables, string or table form. A `[lints.rust]`
  allow silences rustc's lint today, because `-D warnings` raises
  warn-level lints and leaves an allowed one alone; a `[lints.clippy]`
  allow loses to the belt's later `-D` flags today and would win the
  day the flag order changed. One rule for every tool's table;
- an expectation, inner or outer, plain or under `cfg_attr`, of a lint
  the org's ladder allows (#3215). An `#[expect]` sets the lint's level
  where it stands, whatever the command line says, so it stays
  fulfilled and silent when the ladder lets the lint go. The names are
  belt/clippy_ladder.py's own, `allowed`. This is a guard: no clippy
  setting reports an expectation of an allowed lint.

`check` reads the tracked paths belt/rust_lint.py names (#1911): each
`Cargo.toml` is decoded with `tomllib` (through `decoded`, never
grepped), every other path is read as Rust source. It writes what it
finds, then the remedy, as findings, which the launcher reds (#2280),
and nothing when clean.
A tracked path missing from the working tree is not a build input and
is passed over, as the task's other per-file checks pass it over.

A crate-level allow or expect of a whole clippy GROUP is refused
alongside all of that, line by line, with its own message: the grep
`lint:rust` ran in its body until the body's line debt asked for it
here (#1857). Every path meets every check and every finding is said
(#2500).

`attributes` is the one reader of a source's attributes, inner and
outer. It reads the code and not the lines: rustfmt breaks a long
`#![cfg_attr(…)]` across lines, and a doc comment, a string or a block
comment can hold the text `#![allow(` without being an attribute. An
`#[expect(…)]` of a lint the ladder holds, inner or outer, is legal.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from belt import clippy_ladder, findings
from belt.decoded import UndecodableError, is_object, text_file, toml_file

ALLOW = re.compile(r"\ballow\s*\(")
# An `expect(` and the list it opens: lint paths and a reason, so no
# bracket of its own.
EXPECT = re.compile(r"\bexpect\s*\((?P<listed>[^()]*)")
# What is not code: a block comment's opener (the comment is nested, so
# `_nest_end` finds its close), a line comment, or a string or char. A
# string that is not closed runs to the end of the text, as an unclosed
# comment does; a quote that opens no char literal is a lifetime's. A
# raw string's prefix opens no literal inside a word, and Rust's
# identifiers are Unicode (`let é = 1;` compiles), so a word is what
# `\w` matches.
NOT_CODE = re.compile(
    r"""
      (?P<block>/\*)
    | //[^\n]*                                              # a line comment
    | (?<!\w)[bc]?r(?P<hashes>\#*)".*?(?:"(?P=hashes)|\Z)  # a raw string
    | "(?:[^"\\]|\\.)*"?                                   # a string, escapes honoured
    | '(?:\\.[^']*'|[^\\]')                                # a char literal
    """,
    re.VERBOSE | re.DOTALL,
)
# The marks of the two things that nest: a block comment, once open, and
# an attribute's brackets.
COMMENT_MARK = re.compile(r"(?P<opens>/\*)|\*/")
BRACKET = re.compile(r"(?P<opens>\[)|\]")
ATTRIBUTE = re.compile(r"#\s*!?\s*\[")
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
UNHELD = "expectation of a lint the org's clippy ladder does not hold:"
UNHELD_REMEDY = (
    "the ladder allows the lint, so the expectation excuses nothing: delete it"
)


@dataclass(frozen=True)
class Attribute:
    """One attribute of a Rust source, `#![…]` where `inner`, else `#[…]`.

    `line` is where it opens. `code` is its text with every comment and
    literal blank, so `allow(` inside a reason or a doc string is never
    read as the attribute's own; `said` is its text as written, on one
    line.
    """

    line: int
    inner: bool
    code: str
    said: str


def _nest_end(text: str, start: int, marks: re.Pattern[str]) -> int:
    """Find where a nest whose opener ends at `start` is closed.

    The opener is depth one, and each of the `marks` after it raises or
    lowers it.

    Returns:
        The index after its close, or the end of the text.

    """
    depth = 1
    for mark in marks.finditer(text, start):
        depth += 1 if mark.lastgroup == "opens" else -1
        if depth == 0:
            return mark.end()
    return len(text)


def _code(text: str) -> str:
    """Blank every comment and literal of a source.

    Returns:
        The text with each of them as many spaces, so an index into one
        is an index into the other.

    """
    kept: list[str] = []
    end = 0
    while (found := NOT_CODE.search(text, end)) is not None:
        start = found.start()
        kept.append(text[end:start])
        end = found.end()
        if found.lastgroup == "block":
            end = _nest_end(text, end, COMMENT_MARK)
        kept.append(" " * (end - start))
    return "".join([*kept, text[end:]])


def attributes(text: str) -> list[Attribute]:
    """Read every attribute of a source, inner and outer, in its order.

    Returns:
        Each one whole: an attribute ends at the `]` that closes its
        own `[`, and what is written inside it is its own.

    """
    code = _code(text)
    found: list[Attribute] = []
    end = 0
    while (opener := ATTRIBUTE.search(code, end)) is not None:
        start = opener.start()
        end = _nest_end(code, opener.end(), BRACKET)
        found.append(
            Attribute(
                line=text[:start].count("\n") + 1,
                inner="!" in opener.group(),
                code=code[start:end],
                said=" ".join(text[start:end].split()),
            )
        )
    return found


def inner_allows(read: list[Attribute]) -> list[Attribute]:
    """Pick out every inner attribute that allows.

    Returns:
        Each `#![…]` whose attribute tree holds `allow(`.

    """
    return [each for each in read if each.inner and ALLOW.search(each.code)]


def unheld_expectations(read: list[Attribute]) -> list[tuple[int, str]]:
    """Find every expectation of a lint the ladder allows.

    Returns:
        (line of the attribute, lint) for each one named.

    """
    allowed = clippy_ladder.allowed()
    found: list[tuple[int, str]] = []
    for each in read:
        for expect in EXPECT.finditer(each.code):
            listed: str = expect["listed"]
            lints = "".join(listed.split()).split(",")
            found += [(each.line, lint) for lint in lints if lint in allowed]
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


def check(names: list[str]) -> None:
    """Check the named paths and report what clippy cannot see.

    Every path is judged by every check, and every finding is said
    (#2500): a group suppression, or a file that cannot be decoded,
    hides nothing found in the others.
    """
    blanket = [name for name in names if group_suppressed(Path(name))]
    if blanket:
        findings.finding(
            "",
            " ".join(["crate-level suppression of a whole clippy group:", *blanket]),
            GROUP_MESSAGE,
        )
    allows: list[str] = []
    unheld: list[str] = []
    for name in names:
        path = Path(name)
        try:
            if path.name == MANIFEST:
                allows += [f"{name}: {key}" for key in manifest_allows(toml_file(path))]
                continue
            read = attributes(text_file(path))
        except FileNotFoundError:
            continue
        except UndecodableError as error:
            findings.finding(name, str(error))
            continue
        allows += [f"{name}:{each.line}: {each.said}" for each in inner_allows(read)]
        unheld += [f"{name}:{line}: {lint}" for line, lint in unheld_expectations(read)]
    if allows:
        findings.finding(
            "", "suppression clippy's allow_attributes cannot see:", allows
        )
        findings.finding("", REMEDY, REMEDY_DETAIL)
    if unheld:
        findings.finding("", UNHELD, [*unheld, UNHELD_REMEDY])
