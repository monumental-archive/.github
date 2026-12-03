"""Where the package's tree is: belt/tree.py (#2199).

`ROOT` is `ORG_CANON_DIR` when the environment states it and it is not
empty, and otherwise the tree the package sits in. It is read once, at
import, so each row reloads the module under the environment it
plants, and the module is reloaded again under the suite's own once the
row is done.
"""

import importlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import tree
from belt.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

SOURCE = Path(tree.__file__).resolve()


@fixture
def reload(monkeypatch: pytest.MonkeyPatch) -> Generator[Callable[[], None]]:
    """Reload belt/tree.py under the row's environment.

    Yields:
        The reloader; the module is reloaded again, under the suite's
        environment, once the row is done.

    """

    def reloading() -> None:
        importlib.reload(tree)

    yield reloading
    monkeypatch.undo()
    importlib.reload(tree)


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
    assert tree.ROOT == SOURCE.parent.parent == support.CANON
    assert tree.MISE == tree.ROOT / "mise"
