"""miserc's helpers, shared by both suites (#2706).

tests/unit/test_miserc.py and its tests/repo twin import them from here:
a helper two suites need lives in tests/support.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

from belt import decoded

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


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
        ["mise", "tasks", "ls", "--json"],
        cwd=where,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr.decode()
    tasks = decoded.as_array(decoded.load_json(done.stdout), "mise tasks ls")
    return {decoded.as_str(decoded.as_object(t, "task")["name"], "name") for t in tasks}


def nested(tmp_path: Path, miserc: Path | None, parent: str = "parent") -> Path:
    """Plant a scratch directory defining `stale`, and a tree inside it.

    The tree sits two levels down and defines `own`; `miserc`, when
    given, is copied to the tree's top. `parent` names the directory
    the tree sits in, which is the ceiling mise writes into it.

    Returns:
        The tree.

    """
    scratch = tmp_path / "scratch"
    tree = scratch / parent / "tree"
    tree.mkdir(parents=True)
    (tmp_path / "home").mkdir()
    (scratch / "mise.toml").write_text(config("stale"))
    (tree / "mise.toml").write_text(config("own"))
    if miserc is not None:
        shutil.copyfile(miserc, tree / MISERC)
    return tree
