"""The law that keeps one writer of workflow commands (#1660).

Read from each file's syntax tree, no Python file in the canon other
than `belt/workflow_command.py` holds a string that begins any workflow
command: `::`, a command name, then `::` or a space (a plain literal,
or the literal head of an f-string). No list of names: the next one is
refused too. Test and property files are exempt: they hold the commands
they expect to read. The files are the tree's tracked ones, listed
through support.tracked (#1618). The writer's own rows are
tests/unit/test_workflow_command.py's.
"""

import ast
import re
from pathlib import Path

from tests import support

CANON = support.CANON
# Any workflow command: `::` and a command name, then `::` or the space
# before properties. A name not yet used is refused without a list.
COMMAND = re.compile(r"::[A-Za-z][A-Za-z0-9_-]*(::| )")
MODULE = Path("belt/workflow_command.py")
# Directories the walk never enters: tool state, vendored trees, caches.
SKIP = {"vendor", "testdata"}


def command_strings(source: str) -> list[int]:
    """Find the lines holding a string that begins a workflow command.

    Returns:
        The line of each plain literal, or f-string whose literal head,
        that begins a workflow command.

    """
    tree = ast.parse(source)
    # An f-string's literal pieces are read through the f-string: only
    # its head begins the printed text.
    inner = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in node.values
    }
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in inner:
            if isinstance(node.value, str) and COMMAND.match(node.value):
                lines.add(node.lineno)
        elif isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and COMMAND.match(first.value)
            ):
                lines.add(node.lineno)
    return sorted(lines)


def python_files(root: Path) -> list[Path]:
    """List the canon's tracked Python files a helper may live in.

    Returns:
        Every tracked `.py`, as a path relative to the root, less test
        and property files and vendored or test-data trees.

    """
    return [
        Path(name)
        for name in support.tracked(root, "*.py")
        if not Path(name).name.startswith(("test_", "prop_"))
        and not SKIP.intersection(Path(name).parts)
    ]


def findings(root: Path) -> list[str]:
    """Hold every Python file below `root` to the law.

    Returns:
        `file:line` for each workflow command written outside the module.

    """
    out: list[str] = []
    for rel in python_files(root):
        if rel == MODULE:
            continue
        source = support.source(root / rel)
        out += [f"{rel}:{line}" for line in command_strings(source)]
    return out


# No Python file but the module writes a workflow command.
def test_only_the_module_writes_one() -> None:
    """Every finding is a file and line to route through the module."""
    assert findings(CANON) == []


def test_the_law_sees_each_shape() -> None:
    """A literal, an f-string head and a concatenation are each found."""
    source = (
        'print("::error::x")\n'
        'say(f"::warning::{y}")\n'
        'm = ("::notice::a" " b")\n'
        'n = "a ::error:: in the middle"\n'
        'o = f"{z}::error::"\n'
    )
    assert command_strings(source) == [1, 2, 3]


def test_any_command_name_is_refused_by_line() -> None:
    """add-mask, group, debug and set-output, each on its own line."""
    source = (
        'say(f"::add-mask::{token}")\n'
        'say("::group::log")\n'
        'print("::debug::x")\n'
        'print(f"::set-output name=x::{v}")\n'
        'say("::endgroup::")\n'
    )
    assert command_strings(source) == [1, 2, 3, 4, 5]


def test_double_colons_mid_text_are_allowed() -> None:
    """`::` that does not begin a command name is no command."""
    source = (
        'a = "std::vec::Vec"\n'
        'b = "a ::error:: x"\n'
        'c = ":: spaced"\n'
        'd = "::9digit::x"\n'
        'e = f"{x}::group::"\n'
    )
    assert command_strings(source) == []
