"""The law that keeps one writer of workflow commands (#1660).

Read from each file's syntax tree, no Python file in the canon other
than `belt/workflow_command.py` holds a string that begins any workflow
command: `::`, a command name, then `::` or a space (a plain literal,
or the literal head of an f-string). No list of names: the next one is
refused too. Test and property files are exempt: they hold the commands
they expect to read. The files are the tree's tracked ones, listed
through repo_support.tracked (#1618). The law's reader and its rows, and
the writer's, are tests/unit/test_workflow_command.py's.
"""

from pathlib import Path

from tests.repo import support as repo_support
from tests.unit.test_workflow_command import command_strings

CANON = repo_support.CANON
MODULE = Path("belt/workflow_command.py")
# Directories the walk never enters: tool state, vendored trees, caches.
SKIP = {"vendor", "testdata"}


def python_files(root: Path) -> list[Path]:
    """List the canon's tracked Python files a helper may live in.

    Returns:
        Every tracked `.py`, as a path relative to the root, less test
        and property files and vendored or test-data trees.

    """
    return [
        Path(name)
        for name in repo_support.tracked(root, "*.py")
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
        source = (root / rel).read_text()
        out += [f"{rel}:{line}" for line in command_strings(source)]
    return out


# No Python file but the module writes a workflow command.
def test_only_the_module_writes_one() -> None:
    """Every finding is a file and line to route through the module."""
    assert findings(CANON) == []
