"""Split a repository's Python by the interpreter it runs on (#2229).

The belt's Python runs in two environments: a command on the belt's
bare interpreter, which has nothing installed (#1543), and a test or a
property on the belt's pytest environment, where pytest and Hypothesis
resolve.
A mypy run has one interpreter, so belt python-types runs mypy once per
environment, and a file's environment is read from its path:

- `venv`: every `test_*.py`, `prop_*.py` and `conftest.py`; every `.py`
  in or under a directory that holds a tracked `conftest.py`; every
  `.py` in or under a package directory (one with a tracked
  `__init__.py`) named `testing`, as `belt/testing/` is;
- `python3`: every other file, `.py` or `.pyi`.

No package is named here: what a file may import is whatever its
interpreter has, and mypy says so by file and line.
"""

from pathlib import PurePosixPath
from typing import NamedTuple

# The names pytest reads as tests, properties and their fixtures.
TEST_PREFIXES = ("test_", "prop_")
CONFTEST = "conftest.py"
# The package name a module that runs on the venv sits under.
TESTING = "testing"


def on_venv(path: PurePosixPath, tracked: frozenset[str]) -> bool:
    """Say whether a file runs on the pytest venv, by its path alone.

    Returns:
        True for a test, a property or a `conftest.py`, and for a `.py`
        under a directory tracking a `conftest.py` or under a `testing`
        package.

    """
    if not path.name.endswith(".py"):
        return False
    if path.name == CONFTEST or path.name.startswith(TEST_PREFIXES):
        return True
    for directory in path.parents:
        if str(directory / CONFTEST) in tracked:
            return True
        if directory.name == TESTING and str(directory / "__init__.py") in tracked:
            return True
    return False


class Populations(NamedTuple):
    """The files on each interpreter, each in the order given."""

    python3: list[str]
    venv: list[str]


def populations(files: list[str]) -> Populations:
    """Split the files between the two interpreters, each file once.

    Returns:
        The files on `python3`, then the venv's.

    """
    tracked = frozenset(files)
    split = Populations([], [])
    for name in files:
        on = split.venv if on_venv(PurePosixPath(name), tracked) else split.python3
        on.append(name)
    return split
