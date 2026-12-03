"""Where the package's tree is: belt/tree.py (#2199).

`ROOT` is `ORG_CANON_DIR` when the environment states it and it is not
empty, and otherwise the tree the package sits in. It is read once, at
import, so each row reloads the module under the environment it
plants, and monkeypatch puts back the names the module held before the
row once it is done.
"""

import importlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import tree
from belt.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable

SOURCE = Path(tree.__file__).resolve()


@fixture
def reload(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Reload belt/tree.py under the row's environment.

    Each name the module derives is set to its own value first, so
    monkeypatch restores what the module held before the row, never
    what a reload under the suite's environment would give.

    Returns:
        The reloader.

    """
    monkeypatch.setattr(tree, "ROOT", tree.ROOT)
    monkeypatch.setattr(tree, "MISE", tree.MISE)
    monkeypatch.setattr(tree, "RELEASE", tree.RELEASE)

    def reloading() -> None:
        importlib.reload(tree)

    return reloading


def test_a_stated_canon_dir_is_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reload: Callable[[], None]
) -> None:
    """ORG_CANON_DIR names another directory: ROOT, MISE and RELEASE are its."""
    monkeypatch.setenv("ORG_CANON_DIR", str(tmp_path))
    reload()
    assert (
        tmp_path,
        tmp_path / "mise",
        tmp_path / "release",
    ) == (tree.ROOT, tree.MISE, tree.RELEASE)


@pytest.mark.parametrize("stated", [None, ""], ids=["unset", "empty"])
def test_no_canon_dir_is_the_tree_the_package_sits_in(
    stated: str | None, monkeypatch: pytest.MonkeyPatch, reload: Callable[[], None]
) -> None:
    """Unset or empty: the tree the package sits in, as before."""
    if stated is None:
        monkeypatch.delenv("ORG_CANON_DIR", raising=False)
    else:
        monkeypatch.setenv("ORG_CANON_DIR", stated)
    reload()
    assert SOURCE.parent.parent == tree.ROOT
    assert tree.MISE == tree.ROOT / "mise"
