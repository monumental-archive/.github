"""The law: no tracked Python file loads another by path (#1634).

A helper loaded through `importlib` or `runpy` arrives as an untyped
module, so neither its caller nor mypy can check one use of it: 2,439
of mypy's findings on #1604 were that one pattern. Every helper is a
module of the belt package now (#2177), imported by name.

A load is a call that loads a file by path: `spec_from_file_location`,
`run_path`, `run_module` or a `SourceFileLoader`. Calls are read from
the syntax tree, so a fixture's text naming one is not a load. The law
over every tracked `.py`, which excepts nothing, is
tests/repo/test_helper_imports.py's.
"""

from tests.support.helper_imports import loads


def test_each_loader_is_found() -> None:
    """Every spelling of a load by path is read as one."""
    text = (
        "import importlib.util, runpy\n"
        "from importlib.machinery import SourceFileLoader\n"
        "a = importlib.util.spec_from_file_location('a', 'a.py')\n"
        "b = runpy.run_path('b.py')\n"
        "c = runpy.run_module('c')\n"
        "d = SourceFileLoader('d', 'd.py')\n"
    )
    assert loads(text) == [3, 4, 5, 6]


def test_a_name_in_a_string_is_not_a_load() -> None:
    """A fixture naming a loader in its text loads nothing."""
    assert loads("X = 'runpy.run_path(\"a.py\")'\nimport b\n") == []
