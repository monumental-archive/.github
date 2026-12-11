"""helper_imports's helpers, shared by both suites (#2706).

tests/unit/test_helper_imports.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import ast

LOADERS = frozenset({
    "spec_from_file_location",
    "run_path",
    "run_module",
    "SourceFileLoader",
})


def loads(text: str) -> list[int]:
    """Find the lines that load a file by path.

    Returns:
        The line of each such call, in order.

    """
    found: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else None
        if isinstance(func, ast.Name):
            name = func.id
        if name in LOADERS:
            found.append(node.lineno)
    return sorted(found)
