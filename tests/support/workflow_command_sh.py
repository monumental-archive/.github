"""workflow_command_sh's helpers, shared by both suites (#2706).

tests/unit/test_workflow_command_sh.py and its tests/repo twin import
them from here: a helper two suites need lives in tests/support.
"""

import re

# Where a command begins: a quote, `::`, a name, then `::` or a space.
COMMAND = re.compile(r"""(f?)(["'])::[A-Za-z][A-Za-z0-9_-]*(?:::| )""")
# A unit prints a command when it writes one or calls the writer. The
# command's `::` opens the printed text: `clippy::all` is no command.
PRINTS = re.compile(
    r"(?:^|[\"'\s])::[A-Za-z][A-Za-z0-9_-]*(?:::| )"
    r"|\borg_(?:error|warning|notice|mask|group|endgroup)\b"
)
# An echo or printf at a command position, and what follows it.
PRINTER = re.compile(
    r"""(?:^|&&|\|\||;|\bthen\b|\belse\b|\bdo\b|[{(])\s*(echo|printf)\b(.*)$"""
)
# Output that goes to a file, a pipe or a substitution is not the log.
NOT_THE_LOG = re.compile(r""">>?\s*["$/\w]|\|\s*[\w$"]""")
# A format line that is a literal workflow command.
COMMAND_LINE = re.compile(r"::[A-Za-z][A-Za-z0-9_-]*(?:::| )")
# A printf conversion, `%%` aside.
CONVERSION = re.compile(r"%(?!%)[-+ #0-9.*]*[a-zA-Z]")


def quoted(line: str, start: int, quote: str) -> str:
    """Read one quoted string from its opening quote.

    Returns:
        The text between the quotes, to the line's end when unclosed.

    """
    i = start + 1
    while i < len(line):
        if line[i] == "\\" and quote == '"':
            i += 2
            continue
        if line[i] == quote:
            return line[start + 1 : i]
        i += 1
    return line[start + 1 :]


def expands(text: str, quote: str, *, fstring: bool) -> bool:
    """Say whether a quoted command string expands outside text.

    Returns:
        True when the string interpolates anything.

    """
    if quote == '"':
        # `\(` is jq's interpolation, inside the jq program's own quotes.
        return "$" in text or "`" in text or "\\(" in text or (fstring and "{" in text)
    # In single quotes the string is a printf format or a jq program,
    # where `\\n` ends the command's own line: what follows it is the
    # next line, which rule 2 reads (#1660).
    own = text.split("\\n", 1)[0]
    return "\\(" in own or bool(re.search(r"%[sdq]", own))


def rule_one(line: str) -> bool:
    """Say whether a line writes a command that expands outside text.

    Returns:
        True when the line breaks rule 1.

    """
    for found in COMMAND.finditer(line):
        quote = found.group(2)
        start = found.start(2)
        if expands(quoted(line, start, quote), quote, fstring=bool(found.group(1))):
            return True
    return False


def literal_format(rest: str) -> tuple[str, str] | None:
    """Split a printf's arguments into a literal format and the rest.

    Returns:
        The format's text and the arguments after it, or None when the
        format is not one quoted literal.

    """
    rest = rest.lstrip()
    if rest[:1] not in {"'", '"'}:
        return None
    text = quoted(rest, 0, rest[0])
    after = rest[len(text) + 2 :]
    if rest[0] == '"' and ("$" in text or "`" in text):
        return None
    return text, after


def guarded_printf(rest: str) -> bool:
    """Say whether a printf's arguments carry outside text safely.

    The format is read line by line (#1660). Each line begins with a
    literal command whose message is literal (`::error::…`, no
    conversion), or with a literal label (a character that is not
    blank, `%`, `:` or `#`) followed by text whose conversions are all
    `%q`. The runner trims leading whitespace, so a value first on a
    line could open a command.

    Returns:
        True when the format holds no expansion and keeps that shape.

    """
    split = literal_format(rest)
    if split is None:
        return False
    fmt, _ = split
    for line in fmt.split("\\n"):
        head = line.lstrip(" \t")
        conversions = [m.group() for m in CONVERSION.finditer(line)]
        if COMMAND_LINE.match(head):
            if conversions:
                return False
        elif conversions and (
            head[:1] in {"", "%", ":", "#"} or any(c[-1] != "q" for c in conversions)
        ):
            return False
    return True


def rule_two(line: str) -> bool:
    """Say whether a line writes outside text to the log unguarded.

    Returns:
        True when an echo, or a printf with anything but a literal
        all-`%q` format, prints an expansion to the log.

    """
    found = PRINTER.search(line)
    if not found:
        return False
    if "$(" in line[: found.start() + 1]:
        return False
    verb, rest = found.group(1, 2)
    if NOT_THE_LOG.search(rest) or not ("$" in rest or "`" in rest):
        return False
    return verb == "echo" or not guarded_printf(rest)


def grouped(unit: list[tuple[int, str]]) -> set[int]:
    """Find the lines inside `{ … } > file` groups: a file, not the log.

    Returns:
        The line numbers inside each such group.

    """
    inside: set[int] = set()
    opened: list[int] = []
    for n, line in unit:
        text = line.strip()
        if text == "{":
            opened.append(n)
        elif opened and re.match(r"^\}\s*>>?\s*\S", text):
            start = opened.pop()
            inside.update(m for m, _ in unit if start < m < n)
        elif opened and text.startswith("}"):
            opened.pop()
    return inside
