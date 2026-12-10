"""The law that decoded.py alone parses a document (#1676).

No tracked `.py` parses JSON or TOML outside `belt/decoded.py`. It is
read from the syntax tree with import aliases resolved, so `import
json as j`, `from json import loads` and `from tomllib import load as
l` are each the same parse; `json.dumps` writes and is free. A parse
anywhere else is red by file and line. The list of files not yet moved
(#1544's shape) was emptied by #1604's slices and deleted by its last
step, so no file is excused. The loaders themselves are
tests/unit/test_decoded.py's.
"""

import ast
from typing import TYPE_CHECKING

from tests.repo import support as repo

if TYPE_CHECKING:
    from pathlib import Path

# The parses the law refuses outside decoded.py, fully qualified.
PARSES = frozenset({
    "json.load",
    "json.loads",
    "json.JSONDecoder",
    "json.decoder.JSONDecoder",
    "tomllib.load",
    "tomllib.loads",
})
# The one file that parses.
LOADER = "belt/decoded.py"


def dotted(node: ast.expr) -> str | None:
    """Spell an attribute chain rooted at a name.

    Returns:
        `a.b.c`, or None when the chain is not rooted at a name.

    """
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def imported(tree: ast.Module) -> tuple[dict[str, str], list[int]]:
    """Resolve what each imported name stands for.

    Returns:
        Each local name mapped to the qualified name it binds, and the
        line of each import that binds a parse directly.

    """
    names: dict[str, str] = {}
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                names[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                qualified = f"{node.module}.{alias.name}"
                if qualified in PARSES:
                    found.append(node.lineno)
                else:
                    names[alias.asname or alias.name] = qualified
    return names, found


def parses(text: str) -> list[int]:
    """Find the lines that parse a document, aliases resolved.

    Returns:
        The line of each import or use of a parse, in order.

    """
    tree = ast.parse(text)
    names, found = imported(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        chain = dotted(node)
        if chain is None:
            continue
        first, _, rest = chain.partition(".")
        if first in names and f"{names[first]}.{rest}" in PARSES:
            found.append(node.lineno)
    return sorted(found)


def judge(root: Path) -> list[str]:
    """Hold the tracked Python under root to the law.

    Returns:
        One line per parse outside the loader, by file and line.

    """
    out: list[str] = []
    for path in repo.tracked(root, "*.py"):
        if path == LOADER:
            continue
        lines = parses((root / path).read_text())
        out.extend(f"{path}:{line}: parses outside {LOADER}" for line in lines)
    return out


# Only decoded.py parses, and no file is excused.
def test_the_tree_holds_the_law() -> None:
    """No tracked file parses a document outside decoded.py."""
    none: list[str] = []
    assert none == judge(repo.CANON)


def test_each_spelling_is_a_parse() -> None:
    """Every import spelling of a parse is found on its own line."""
    text = (
        "import json\n"
        "import json as j\n"
        "import tomllib as t\n"
        "from json import loads\n"
        "from tomllib import load as l\n"
        "from json import JSONDecoder\n"
        "import json.decoder\n"
        "a = json.loads('1')\n"
        "b = j.load(f)\n"
        "c = t.loads('')\n"
        "d = json.decoder.JSONDecoder()\n"
        "e = json.JSONDecoder\n"
    )
    want: list[int] = [4, 5, 6, 8, 9, 10, 11, 12]
    assert want == parses(text)


def test_writing_is_not_parsing() -> None:
    """json.dumps, and a parse named only in a string, are free."""
    text = "import json\nx = json.dumps({})\ny = 'json.loads(s)'\n"
    none: list[int] = []
    assert none == parses(text)


def test_the_loader_is_the_one_exception() -> None:
    """decoded.py parses, and it is the file the law excepts."""
    assert parses((repo.CANON / LOADER).read_text())
