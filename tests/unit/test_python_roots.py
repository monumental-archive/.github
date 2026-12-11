"""Rows for belt/python_roots.py, the import roots mypy reads (#1634).

`tests/repo/test_python_types.py` runs the roots through `belt
python-types`; these call the derivation in process for each rule the
module docstring states.
"""

from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pytest

from belt import python_roots

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("path", "tracked", "root"),
    [
        pytest.param("a/b/c.py", [], "a/b", id="no package"),
        pytest.param("a/b/c.py", ["a/b/__init__.py"], "a", id="one package"),
        pytest.param(
            "a/b/c.py", ["a/__init__.py", "a/b/__init__.py"], ".", id="nested"
        ),
        pytest.param(
            "a/b/c.py", ["a/__init__.py"], "a/b", id="a package above a plain one"
        ),
        pytest.param(
            "a/c.py", ["__init__.py", "a/__init__.py"], ".", id="the top a package"
        ),
    ],
)
def test_a_file_is_imported_from_above_its_topmost_package(
    path: str, tracked: list[str], root: str
) -> None:
    """The nearest directory above the file that is no package."""
    found = python_roots.root_of(PurePosixPath(path), frozenset([path, *tracked]))
    assert found == PurePosixPath(root)


@pytest.mark.parametrize(
    ("path", "root", "module"),
    [
        pytest.param("a/b/c.py", ".", "a.b.c", id="dotted"),
        pytest.param("a/b/__init__.py", "a", "b", id="a package"),
        pytest.param("__init__.py", ".", "__init__", id="the top's own"),
        pytest.param("a/c.pyi", "a", "c", id="a stub"),
    ],
)
def test_a_file_is_named_as_a_module_under_its_root(
    path: str, root: str, module: str
) -> None:
    """The dotted name; a package's `__init__` is the package."""
    assert module == python_roots.module_of(PurePosixPath(path), PurePosixPath(root))


def test_each_root_is_listed_once_in_first_seen_order() -> None:
    """Two files of one root give it once; the belt comes last."""
    found, clashes = python_roots.roots(
        ["b/one.py", "a/two.py", "b/three.py", "top.py"], "belt-tree"
    )
    assert (found, clashes) == (["b", "a", "belt-tree"], [])


def test_the_belt_is_not_added_where_it_is_the_top(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the canon the belt's tree is mypy's base already."""
    monkeypatch.chdir(tmp_path)
    assert python_roots.roots(["a/one.py"], str(tmp_path)) == (["a"], [])


def test_the_belt_is_not_added_where_it_is_a_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A belt that is one of the roots is that root, not a second one."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a").mkdir()
    assert python_roots.roots(["a/one.py"], str(tmp_path / "a")) == (["a"], [])


def test_a_stub_beside_its_module_is_no_clash() -> None:
    """`a/m.py` and `a/m.pyi` are one module's source and stub."""
    assert python_roots.roots(["a/m.py", "a/m.pyi"], "belt-tree")[1] == []
