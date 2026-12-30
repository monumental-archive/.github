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
language biome parses gets a small lexer rather than a line grep:

- JavaScript and TypeScript: `//` and `/* */` comments; quoted strings,
  which end at a newline the way the language ends them; template
  literals, whose `${…}` holds code again; regex literals, told from
  division by the token before them.
- JSON and JSONC: `//` and `/* */`, and double-quoted strings.
- CSS: `/* */` only, and quoted strings.
- GraphQL: `#` comments, and quoted and block strings.
"""

import argparse
import re
from pathlib import Path

from belt import decoded, findings
from belt.tracked import stdin_paths

FORM = re.compile(r"biome-ignore-(?:all|start|end)(?![\w-])")
SCRIPT = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"})
JSON = frozenset({".json", ".jsonc"})
CSS = frozenset({".css"})
GRAPHQL = frozenset({".graphql", ".gql"})
# After one of these words a `/` opens a regex; after any other word,
# a number, `)`, `]` or `}` it divides.
OPERAND_BEFORE = frozenset({
    "await",
    "case",
    "delete",
    "do",
    "else",
    "in",
    "instanceof",
    "new",
    "of",
    "return",
    "throw",
    "typeof",
    "void",
    "yield",
})
# The top of a template stack while a template literal's text is read;
# any other entry is the brace depth inside one of its `${…}`.
TEMPLATE = -1
HEAD = "a biome ignore wider than one line, which biome never re-checks:"
REMEDY = (
    "a file-wide or range ignore suppresses silently once its reason is gone;",
    "biome reports only the one-line form when it suppresses nothing. Instead:",
    "  // biome-ignore <rule>: <why> above the one line the finding lands on,",
    "  or a config change where the rule is wrong for a whole class of file",
)

# The tokens that matter here. A comment's text is its named group. A
# string, or a regex literal, ends at a newline when it is not closed,
# and an escape takes the character after it, a newline included; in a
# regex a `/` inside a `[…]` class does not close it.
_LINE = r"//(?P<line>[^\n]*)"
_BLOCK = r"/\*(?P<block>[\s\S]*?)(?:\*/|\Z)"
_DOUBLE = r'"(?:\\[\s\S]?|[^"\\\n])*"?'
_SINGLE = r"'(?:\\[\s\S]?|[^'\\\n])*'?"
_REGEX = r"/(?:\\[\s\S]?|\[(?:\\[\s\S]?|[^\]\\\n])*\]?|[^/\\\[\n])*/?"
# JavaScript is read one token at a time, by the scanner of the state
# the lexer is in: a template literal's text, or code, where a `/`
# opens a regex after an operator and divides after an operand (a
# word that is not a keyword, a literal, `)`, `]` or `}`).
_CODE_HEAD = (
    rf"{_LINE}|{_BLOCK}|(?P<space>\s+)|(?P<string>{_SINGLE}|{_DOUBLE})|(?P<tick>`)"
)
_CODE_TAIL = r"(?P<word>[\w$]+)|(?P<brace>[{}])|(?P<closer>[)\]])|[\s\S]"
AFTER_OPERATOR = re.compile(f"{_CODE_HEAD}|(?P<regex>{_REGEX})|{_CODE_TAIL}")
AFTER_OPERAND = re.compile(f"{_CODE_HEAD}|{_CODE_TAIL}")
TEMPLATE_TEXT = re.compile(
    r"(?P<close>`)|(?P<open>\$\{)|(?P<text>(?:\\[\s\S]?|\$(?!\{)|[^`\\$])+)"
)
# JSON, CSS and GraphQL hold no state, so each is one scan, left to
# right; a GraphQL block string is passed over whole.
_HASH = r"#(?P<line>[^\n]*)"
_TRIPLE = r'"""[\s\S]*?(?:"""|\Z)'
JSON_TOKENS = re.compile(f"{_LINE}|{_BLOCK}|{_DOUBLE}")
CSS_TOKENS = re.compile(f"{_BLOCK}|{_SINGLE}|{_DOUBLE}")
GRAPHQL_TOKENS = re.compile(f"{_HASH}|{_TRIPLE}|{_DOUBLE}")

Comment = tuple[int, str]


def _line_at(text: str, i: int) -> int:
    """Count the lines up to and including the one `i` sits on.

    Returns:
        The line, from 1.

    """
    return text[:i].count("\n") + 1


def _brace(char: str, stack: list[int]) -> None:
    """Count a brace against the innermost `${…}`, if any is open."""
    if not stack:
        return
    if char == "{":
        stack[-1] += 1
    elif stack[-1] == 0:
        stack.pop()
    else:
        stack[-1] -= 1


def _scanner(stack: list[int], *, regex_next: bool) -> re.Pattern[str]:
    """Choose the scanner of the state the lexer is in.

    Returns:
        TEMPLATE_TEXT inside a template literal's text, else the code
        scanner for what a `/` does next.

    """
    if stack and stack[-1] == TEMPLATE:
        return TEMPLATE_TEXT
    return AFTER_OPERATOR if regex_next else AFTER_OPERAND


def script_comments(text: str) -> list[Comment]:
    """Find every comment in JavaScript or TypeScript source.

    Every scanner's tokens are at least one character long, so the
    scan ends where the text does.

    Returns:
        (line, text) for each comment, markers removed, in order.

    """
    found: list[Comment] = []
    stack: list[int] = []
    regex_next = True
    i = 0
    while token := _scanner(stack, regex_next=regex_next).match(text, i):
        i = token.end()
        match token.lastgroup:
            case "line" | "block" as body:
                found.append((_line_at(text, token.start()), token[body]))
            case "close":
                stack.pop()
            case "open":
                stack.append(0)
            case "tick":
                stack.append(TEMPLATE)
                regex_next = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
            case "string" | "regex" | "closer":
                regex_next = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
            case "word":
                regex_next = token[0] in OPERAND_BEFORE
            case "brace":
                _brace(token[0], stack)
                regex_next = token[0] == "{"
            case "space" | "text":
                pass
            case _:
                regex_next = True
    return found


def plain_comments(text: str, tokens: re.Pattern[str]) -> list[Comment]:
    """Find every comment in JSON, CSS or GraphQL.

    `tokens` is the language's: a GraphQL block string (`\"\"\"`) is
    one string, passed over whole.

    Returns:
        (line, text) for each comment, markers removed, in order.

    """
    return [
        (_line_at(text, token.start()), token[token.lastgroup])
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
    if suffix in SCRIPT:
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
