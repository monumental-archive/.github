"""Name the Python files that import Hypothesis (#1332).

`test:python-properties` holds the design condition that a repository's
ordinary tests never import Hypothesis: property tests live in
`prop_*.py`, so the `test` task runs on an interpreter with nothing
installed. This reads each file's syntax tree, so a test that carries
Hypothesis source as a string (a planted fixture) is not an importer,
and an import inside a function or a `try` is.

Stdlib only: belt/python_properties.py calls it on the belt's Python,
before the Hypothesis venv is looked for. `importers(names)` names each
importing file; a file that does not parse is named with the reason: it
cannot be cleared.
"""

import ast
from pathlib import Path


def imports_hypothesis(tree: ast.AST) -> bool:
    """Say whether a module imports Hypothesis anywhere.

    Returns:
        True for `import hypothesis…` or `from hypothesis… import`.

    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        else:
            continue
        if any(
            name == "hypothesis" or name.startswith("hypothesis.") for name in names
        ):
            return True
    return False


def importers(names: list[str]) -> list[str]:
    """Name the files that import Hypothesis.

    Returns:
        Each importing file, in the order given, and each file that
        cannot be read or parsed, with the reason.

    """
    named = []
    for name in names:
        try:
            tree = ast.parse(Path(name).read_text(encoding="utf-8"), filename=name)
        except (OSError, SyntaxError, ValueError) as err:
            named.append(f"{name} (could not be read: {err})")
            continue
        if imports_hypothesis(tree):
            named.append(name)
    return named
