"""A tree's `.miserc.toml` is its own mise ceiling (#2439).

mise reads `.miserc.toml` before it looks for config, and the line it
carries makes the tree's parent the ceiling: nothing above the tree is
loaded, however mise is started. A worktree nested inside its main
checkout is the case it is for, so each row nests a tree two levels
inside a scratch directory whose `mise.toml` defines a task the tree
does not, and asks the real mise which tasks it sees in the tree.

The canon's own file and the scaffold's stub are both rows: every
repository copies the stub, and the canon is a repository. Neither the
environment nor a hook supplies a ceiling here: `MISE_CEILING_PATHS`
is not on the suite's allow-list (support.INHERITED), so the row's mise
has none but the file's.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

CANON = support.CANON
MISERC = ".miserc.toml"


def config(task: str) -> str:
    """Render a `mise.toml` defining one task, `task`, by file.

    Returns:
        A TOML document.

    """
    return f'[tasks.{task}]\nfile = "{task}"\n'


def listed(where: Path, tmp_path: Path, env: support.Env) -> set[str]:
    """Ask the real mise which tasks it sees in `where`.

    Every mise directory is the row's own, and the scratch directory is
    trusted, so the answer depends on the planted files alone.

    Returns:
        The task names.

    """
    environ = env(
        tmp_path / "home",
        MISE_CONFIG_DIR=str(tmp_path / "mise-config"),
        MISE_DATA_DIR=str(tmp_path / "mise-data"),
        MISE_CACHE_DIR=str(tmp_path / "mise-cache"),
        MISE_STATE_DIR=str(tmp_path / "mise-state"),
        MISE_TRUSTED_CONFIG_PATHS=str(tmp_path),
        MISE_OFFLINE="1",
        MISE_YES="1",
    )
    assert "MISE_CEILING_PATHS" not in environ
    done = subprocess.run(
        [support.tool("mise"), "tasks", "ls", "--json"],
        cwd=where,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    tasks = decoded.as_array(decoded.load_json(done.stdout), "mise tasks ls")
    return {decoded.as_str(decoded.as_object(t, "task")["name"], "name") for t in tasks}


def nested(tmp_path: Path, miserc: Path | None) -> Path:
    """Plant a scratch directory defining `stale`, and a tree inside it.

    The tree sits two levels down and defines `own`; `miserc`, when
    given, is copied to the tree's top.

    Returns:
        The tree.

    """
    scratch = tmp_path / "scratch"
    tree = scratch / "parent" / "tree"
    tree.mkdir(parents=True)
    (tmp_path / "home").mkdir()
    (scratch / "mise.toml").write_text(config("stale"), encoding="utf-8")
    (tree / "mise.toml").write_text(config("own"), encoding="utf-8")
    if miserc is not None:
        shutil.copyfile(miserc, tree / MISERC)
    return tree


@pytest.mark.parametrize(
    "miserc", [CANON / MISERC, CANON / "scaffold" / MISERC], ids=["canon", "scaffold"]
)
def test_a_nested_tree_loads_nothing_above_it(
    miserc: Path, tmp_path: Path, env: support.Env
) -> None:
    """With the file, the tree lists its own task and not the parent's."""
    tree = nested(tmp_path, miserc)
    assert listed(tree, tmp_path, env) == {"own"}


def test_without_the_file_the_parent_leaks_in(tmp_path: Path, env: support.Env) -> None:
    """The defect the file fixes: with none, the parent's task is listed."""
    tree = nested(tmp_path, None)
    assert listed(tree, tmp_path, env) == {"own", "stale"}
