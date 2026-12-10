"""The law that typed_std.py alone opens a URL and builds a request (#1682, #2177).

Read from every tracked file's syntax tree: no file but
`belt/typed_std.py` calls `urlopen`, `OpenerDirector.open` or `.open`
on an opener it builds or annotates, and no belt module builds a
`urllib.request.Request` itself. Each spelling of an open and a build
is planted and found; typed_std's own opener and a file's `open` are
not opens. The readers themselves are tests/unit/test_typed_std.py's.
"""

import ast
from typing import TYPE_CHECKING

import pytest

from belt import call_names
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The calls typeshed answers as `Any`, made only in typed_std.py.
OPENS = frozenset({"urllib.request.urlopen", "urllib.request.OpenerDirector.open"})
OPENER = "urllib.request.OpenerDirector"
BUILD = "urllib.request.build_opener"
HOME = "belt/typed_std.py"


def receivers(tree: ast.AST, qualify: Callable[[ast.expr], str | None]) -> set[str]:
    """Spell every expression that holds an opener, as written.

    Returns:
        Each assignment target whose value builds an opener, whose
        annotation is OpenerDirector, or whose value names one of those.

    """
    held: set[str] = set()
    for _ in range(2):
        for node in ast.walk(tree):
            if isinstance(node, ast.AnnAssign) and qualify(node.annotation) == OPENER:
                # A class's field is read as `self.<field>`.
                name = ast.unparse(node.target)
                held.update({name, f"self.{name}"})
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            value = node.value
            builds = any(
                isinstance(n, ast.Call) and qualify(n.func) == BUILD
                for n in ast.walk(value)
            )
            names = any(ast.unparse(n) in held for n in ast.walk(value))
            if builds or names:
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                held.update(ast.unparse(t) for t in targets)
    return held


def opener_held(
    receiver: ast.expr, held: set[str], qualify: Callable[[ast.expr], str | None]
) -> bool:
    """Say whether `.open` is called on an opener.

    Returns:
        True for a receiver the file holds an opener in, or one it builds.

    """
    if ast.unparse(receiver) in held:
        return True
    return isinstance(receiver, ast.Call) and qualify(receiver.func) == BUILD


def opens(text: str) -> list[int]:
    """Find the lines that open a URL themselves.

    Returns:
        The line of each call to urlopen, OpenerDirector.open, or `.open`
        on an opener the file builds or annotates, in order.

    """
    tree = ast.parse(text)
    qualify = call_names.qualifier(tree)
    held = receivers(tree, qualify)
    found: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if qualify(func) in OPENS or (
            isinstance(func, ast.Attribute)
            and func.attr == "open"
            and opener_held(func.value, held, qualify)
        ):
            found.append(node.lineno)
    return sorted(found)


# No tracked file but typed_std.py opens a URL itself (#1682).
def test_the_tree_holds_the_law() -> None:
    """Every tracked Python file opens URLs through typed_std."""
    root = support.CANON
    listed = support.tracked(root, "*.py")
    breaches = [
        f"{path}:{line}: opens a URL outside {HOME}"
        for path in listed
        if path != HOME
        for line in opens((root / path).read_text())
    ]
    none: list[str] = []
    assert none == breaches


@pytest.mark.parametrize(
    "text",
    [
        "import urllib.request\nurllib.request.urlopen(r)\n",
        "import urllib.request as u\nu.urlopen(r)\n",
        "from urllib.request import urlopen as go\ngo(r)\n",
        "import urllib.request\nurllib.request.OpenerDirector.open(o, r)\n",
        "import urllib.request\nurllib.request.build_opener().open(r)\n",
        "import urllib.request\no = urllib.request.build_opener()\no.open(r)\n",
        (
            "import urllib.request\n"
            "class Z:\n"
            "    a: urllib.request.OpenerDirector\n"
            "    def f(self, r):\n"
            "        opener = self.a if r else self.a\n"
            "        opener.open(r)\n"
        ),
    ],
)
def test_each_spelling_is_an_open(text: str) -> None:
    """Planted: every way a file can open a URL itself is found."""
    assert opens(text), text


def test_the_typed_opener_and_a_file_are_not_opens() -> None:
    """Planted: typed_std's urlopen, a path's open, and open() pass."""
    text = (
        "import typed_std\nfrom pathlib import Path\n"
        "typed_std.urlopen(r, timeout=1, opener=o)\n"
        "Path('x').open()\nopen('x')\n"
    )
    none: list[int] = []
    assert none == opens(text)


# The one place a request is built, for http and https only (#2177).
def builds(text: str) -> list[int]:
    """Find the lines that build a urllib request themselves.

    Returns:
        The line of each call to urllib.request.Request, in order.

    """
    tree = ast.parse(text)
    qualify = call_names.qualifier(tree)
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and qualify(node.func) == "urllib.request.Request"
    )


def test_no_belt_module_builds_a_request_itself() -> None:
    """Every belt module builds its requests through typed_std.request."""
    listed = support.tracked(support.CANON, "belt/*.py", "belt/**/*.py")
    breaches = [
        f"{path}:{line}: builds a request outside {HOME}"
        for path in listed
        if path != HOME
        for line in builds((support.CANON / path).read_text())
    ]
    none: list[str] = []
    assert none == breaches


def test_each_spelling_is_a_build() -> None:
    """Planted: the attribute and the imported name are both found."""
    lines: list[int] = [2, 4]
    text = (
        "import urllib.request\nurllib.request.Request(u)\n"
        "from urllib.request import Request as R\nR(u)\n"
    )
    assert builds(text) == lines
