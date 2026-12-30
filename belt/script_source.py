"""The comments of a JavaScript or TypeScript source (#3838).

`script_comments` is the belt's one reader of them. The text inside a
string, a template literal or a regex is not a comment, so the source is
read by a small lexer and not by the line: `//` and `/* */` comments;
quoted strings, which end at a newline the way the language ends them;
template literals, whose `${…}` holds code again; regex literals, told
from division by the token before them.

What the lexer shares with a language of fewer tokens (JSON, CSS), its
comments and quoted strings, is public: belt/biome_suppressions.py
builds those languages' scanners of it.
"""

import re

# The files that hold one of the two languages.
SUFFIXES = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"})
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

# The tokens that matter here. A comment's text is its named group. A
# string, or a regex literal, ends at a newline when it is not closed,
# and an escape takes the character after it, a newline included; in a
# regex a `/` inside a `[…]` class does not close it.
LINE = r"//(?P<line>[^\n]*)"
BLOCK = r"/\*(?P<block>[\s\S]*?)(?:\*/|\Z)"
DOUBLE = r'"(?:\\[\s\S]?|[^"\\\n])*"?'
SINGLE = r"'(?:\\[\s\S]?|[^'\\\n])*'?"
_REGEX = r"/(?:\\[\s\S]?|\[(?:\\[\s\S]?|[^\]\\\n])*\]?|[^/\\\[\n])*/?"
# JavaScript is read one token at a time, by the scanner of the state
# the lexer is in: a template literal's text, or code, where a `/`
# opens a regex after an operator and divides after an operand (a
# word that is not a keyword, a literal, `)`, `]` or `}`).
_CODE_HEAD = rf"{LINE}|{BLOCK}|(?P<space>\s+)|(?P<string>{SINGLE}|{DOUBLE})|(?P<tick>`)"
_CODE_TAIL = r"(?P<word>[\w$]+)|(?P<brace>[{}])|(?P<closer>[)\]])|[\s\S]"
AFTER_OPERATOR = re.compile(f"{_CODE_HEAD}|(?P<regex>{_REGEX})|{_CODE_TAIL}")
AFTER_OPERAND = re.compile(f"{_CODE_HEAD}|{_CODE_TAIL}")
TEMPLATE_TEXT = re.compile(
    r"(?P<close>`)|(?P<open>\$\{)|(?P<text>(?:\\[\s\S]?|\$(?!\{)|[^`\\$])+)"
)

Comment = tuple[int, str]


def line_at(text: str, i: int) -> int:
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
                found.append((line_at(text, token.start()), token[body]))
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
