"""A git tree a command has stele judge, and a stub stele first on PATH.

The rows of `belt canon-assert` and `belt caller-permissions` plant the
tracked files their command looks for, say what stele answers, and read
back how it was called.
"""

import json
import os
import subprocess
from typing import TYPE_CHECKING

from tests.support.stub_tool import StubTool

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.support import shared as support
    from tests.support import standins


class SteleTree:
    """A planted git tree, and a stub stele first on PATH."""

    def __init__(
        self, tmp_path: Path, task: str, *, env: support.Env, store: standins.Store
    ) -> None:
        """Plant an empty tree and the stub, for a command run as `task`."""
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.stele = StubTool(tmp_path, "stele", "stub stele: walking", store)
        self.env = env(
            PATH=f"{self.stele.bin}{os.pathsep}{os.environ['PATH']}",
            MISE_TASK_NAME=task,
            ORG_FINDINGS="",
        )
        self.git("init", "-q")

    def answer(self, doc: dict[str, object], status: int) -> None:
        """Set what the stub prints and exits with."""
        self.env |= self.stele.answer(json.dumps(doc), status)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=self.env, capture_output=True, check=True
        )

    def plant(self, *rels: str, track: bool = True) -> None:
        """Write each file, tracked unless asked otherwise."""
        for rel in rels:
            path = self.tree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n")
            if track:
                self.git("add", "--", rel)

    def logged(self) -> list[str]:
        """Read the stub's argument log.

        Returns:
            One line per call, its arguments tab-joined.

        """
        return self.stele.logged()

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the command's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)
