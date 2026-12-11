"""The law: no tracked Python file loads another by path (#1634).

The row reads every tracked `.py` and refuses, by file and line, a call
that loads a file by path, as tests/unit/test_helper_imports.py's
`loads` reads one. Nothing is excepted.
"""

from typing import TYPE_CHECKING

from tests.repo import support as repo_support
from tests.unit.test_helper_imports import loads

if TYPE_CHECKING:
    from pathlib import Path


def offenders(root: Path) -> list[str]:
    """List every load by path in the tracked Python under root.

    Returns:
        `path:line` for each load.

    """
    return [
        f"{path}:{line}"
        for path in repo_support.tracked(root, "*.py")
        for line in loads((root / path).read_text())
    ]


def test_no_tracked_file_loads_another_by_path() -> None:
    """Every helper is imported by name, in tests and helpers alike."""
    assert offenders(repo_support.CANON) == []
