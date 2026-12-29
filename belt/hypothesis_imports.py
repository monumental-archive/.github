"""Name the Python files that import Hypothesis (#1332).

`test:python-properties` holds the design condition that a repository's
ordinary tests never import Hypothesis: property tests live in
`prop_*.py`, so the `test` task runs on an interpreter with nothing
installed. This reads each file's syntax tree, so a test that carries
Hypothesis source as a string (a planted fixture) is not an importer,
and an import inside a function or a `try` is.

Stdlib only: belt/python_properties.py calls it on the belt's Python,
before the Hypothesis venv is looked for. `importers(names)` names each
importing file; a file that does not parse, or nests deeper than Python's
parser holds (python_runs.UNPARSED), is named with the reason: it cannot be
cleared.
"""

import ast
from pathlib import Path

from belt import decoded, python_runs


def imports_hypothesis(tree: ast.AST) -> bool:
    """Say whether a module imports Hypothesis anywhere.

    Returns:
        True for `import hypothesis…` or `from hypothesis… import`.

    """
    for node in ast.walk(tree):
        match node:
            case ast.Import(names=aliases):
                names = [alias.name for alias in aliases]
            case ast.ImportFrom(module=str(module), level=0):
                names = [module]
            case _:
                continue
        if any(name.partition(".")[0] == "hypothesis" for name in names):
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
            tree = ast.parse(decoded.text_file(Path(name)), filename=name)
        except (OSError, *python_runs.UNPARSED, decoded.UndecodableError) as err:
            named.append(f"{name} (could not be read: {err})")
            continue
        if imports_hypothesis(tree):
            named.append(name)
    return named
