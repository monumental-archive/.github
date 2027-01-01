"""A repository of Go modules a row stands in, its tools the row's own.

The rows of `lint:go`, `lint:go-tidy` and `audit:go-vulns` each plant one,
then put their stand-ins beside git, and nothing else is on PATH:

    tree = Tree(tmp_path, env=env, monkeypatch=monkeypatch)
    store.toolchain(tree.bin / "go", GO)
    tree.track("go.mod", "tools/go.mod")

A stand-in appends a line to `log` for each run, and reads the tree's top
from TOP.
"""

import subprocess
from typing import TYPE_CHECKING

from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class Tree:
    """A planted repository, git and the row's tools alone on its PATH."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Plant an empty repository and its tool directory, and stand in it."""
        # Resolved, since a stand-in logs the directory the system names.
        base = tmp_path.resolve()
        self.dir = base / "repo"
        self.dir.mkdir()
        self.bin = base / "bin"
        self.log = self.bin / "log"
        self.env = env(base / "home")
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", support.git_only(self.bin))
        monkeypatch.setenv("TOP", str(self.dir))
        monkeypatch.chdir(self.dir)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.dir, env=self.env, check=True)

    def track(self, *names: str) -> None:
        """Write each file empty and stage it."""
        for name in names:
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        self.git("add", "--", *names)

    def runs(self) -> list[str]:
        """Read the stand-ins' log, the tree's top written as `.`.

        Returns:
            One line per run, in order.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().replace(str(self.dir), ".").splitlines()
