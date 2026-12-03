"""Split a repository's Python by the interpreter it runs on (#2229).

The belt's Python runs in two environments: a command on the belt's
bare interpreter, which has nothing installed (#1543), and a test or a
property on the pytest tool venv, where pytest and Hypothesis resolve.
A mypy run has one interpreter, so python-types.sh runs mypy once per
environment, and a file's environment is read from its path:

- `venv`: every `test_*.py`, `prop_*.py` and `conftest.py`; every `.py`
  in or under a directory that holds a tracked `conftest.py`; every
  `.py` in or under a package directory (one with a tracked
  `__init__.py`) named `testing`, as `belt/testing/` is;
- `python3`: every other file, `.py` or `.pyi`.

No package is named here: what a file may import is whatever its
interpreter has, and mypy says so by file and line.

    belt python-populations venv|python3 FILE...

Prints that population's files in the order given, each ended by a NUL,
so a name with a newline is one entry. Always exits 0 on a good call.
"""

import argparse
import sys
from pathlib import PurePosixPath

POPULATIONS = ("venv", "python3")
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
    if path.suffix != ".py":
        return False
    if path.name == CONFTEST or path.name.startswith(TEST_PREFIXES):
        return True
    for directory in path.parents:
        if str(directory / CONFTEST) in tracked:
            return True
        if directory.name == TESTING and str(directory / "__init__.py") in tracked:
            return True
    return False


def population(files: list[str], name: str) -> list[str]:
    """Name the files one population holds.

    Returns:
        The files of `name`, in the order given.

    """
    tracked = frozenset(files)
    venv = name == "venv"
    return [f for f in files if on_venv(PurePosixPath(f), tracked) is venv]


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    population: str
    files: list[str]


def main(argv: list[str]) -> int:
    """Print one population's files, each ended by a NUL.

    Returns:
        0; argparse's 2 on bad usage.

    """
    parser = argparse.ArgumentParser(
        prog="belt python-populations",
        description="Print the files one interpreter runs",
    )
    parser.add_argument("population", choices=POPULATIONS)
    parser.add_argument("files", nargs="+", metavar="FILE")
    args = parser.parse_args(argv, namespace=Args())
    sys.stdout.write("".join(f"{f}\0" for f in population(args.files, args.population)))
    return 0
