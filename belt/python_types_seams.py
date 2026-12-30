"""Name every place a Python file lowers mypy's level for itself (#1604).

The belt delivers mypy's config (mise/mypy.ini) and a repository cannot
outrank it from a config file of its own. Three things in a SOURCE file
still lower it, measured on mypy 2.4.1, and mypy reports none of them:

- an inline `# mypy:` comment sets options for its file, so
  `# mypy: ignore-errors`, `allow-any-expr` or `disable-error-code`
  turns the org's checks off one file at a time;
- a `# type: ignore` hides a finding: a bare one before the first
  statement ignores the whole module, and `ignore-without-code` does
  not fire on it; a coded `# type: ignore[<code>]` hides its one
  finding, and mypy reds it only once it suppresses nothing;
- `typing.no_type_check` skips the body it decorates, silently, even
  under `disallow_any_decorated`.

No suppression is left (owner, #1604): every `# type: ignore`, coded or
bare, is a finding here, and the code is typed instead.

Comments are read with `tokenize` and names with `ast`, so a marker
inside a string is not a finding. A file that is not UTF-8 is named
with decoded.py's reason; one that cannot be read, tokenized or parsed,
or that nests deeper than Python's parser holds (python_runs.UNPARSED), is
named as unreadable, and mypy names its syntax.
belt python-types names each as `path:line: reason`, the line git's
(belt/decoded.py), in one finding.
"""

import ast
import io
import re
import tokenize
from typing import TYPE_CHECKING

from belt import decoded, python_runs

if TYPE_CHECKING:
    from pathlib import Path

INLINE = re.compile(r"#\s*mypy\s*:")
IGNORE = re.compile(r"#\s*type\s*:\s*ignore\b")
IGNORED = "`# type: ignore` hides a finding; type the code instead"
SKIPPERS = frozenset({"no_type_check", "no_type_check_decorator"})


def comment_findings(text: str) -> list[tuple[int, str]]:
    """Name the inline configs and the type ignores among a file's comments.

    Returns:
        (line, reason) pairs, in file order.

    """
    out: list[tuple[int, str]] = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.COMMENT:
            continue
        line = tok.start[0]
        if INLINE.match(tok.string):
            out.append((line, "an inline `# mypy:` comment sets options for its file"))
        elif IGNORE.search(tok.string):
            out.append((line, IGNORED))
    return out


def git_line(text: str, parsed: int) -> int:
    """Give git's number for the line Python's parser puts a node on (#3698).

    The parser ends a line at a lone carriage return too, and git at a
    newline alone, so git has counted the newlines above the parser's line.

    Returns:
        The line, from 1.

    """
    above = io.StringIO(text, newline="").readlines()[: parsed - 1]
    return 1 + sum(line.endswith("\n") for line in above)


def name_findings(text: str) -> list[tuple[int, str]]:
    """Name every use of `no_type_check`, bare or as an attribute.

    Returns:
        (line, reason) pairs, in file order.

    """
    out: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.alias):
            name = node.name
        else:
            continue
        if name in SKIPPERS:
            out.append((git_line(text, node.lineno), f"`{name}` skips type checking"))
    return sorted(out)


def findings(path: Path) -> list[tuple[int, str]]:
    """Read one file and name its seams.

    Returns:
        (line, reason) pairs; line 0 for a file that cannot be read,
        its reason the reader's own words when it is not UTF-8.

    """
    try:
        text = decoded.text_file(path)
        return sorted(comment_findings(text) + name_findings(text))
    except decoded.UnreadableError as e:
        return [(0, f"cannot be read: {type(e.why).__name__}")]
    except decoded.UndecodableError as e:
        return [(0, str(e))]
    except (*python_runs.UNPARSED, tokenize.TokenError) as e:
        return [(0, f"cannot be read: {type(e).__name__}")]
