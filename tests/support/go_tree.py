"""A repository of Go modules a row stands in, its tools the row's own.

The rows of `lint:go`, `lint:go-tidy` and `audit:go-vulns` each plant one,
then put their stand-ins beside git, and nothing else is on PATH:

    tree = Tree(tmp_path, env=env, monkeypatch=monkeypatch)
    store.toolchain(tree.bin / "go", GO)
    tree.track("go.mod", "tools/go.mod")

A stand-in appends a line to `log` for each run, and reads the tree's top
from TOP. One that is handed a config appends it to `handed`, a line each.
`write` plants files that hold something, and `real` names the tools of the
suite's own that stand beside git.
"""

import subprocess
from typing import TYPE_CHECKING

from belt import decoded
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    import pytest


class Tree:
    """A planted repository, git and the row's tools alone on its PATH."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        real: Iterable[str] = (),
    ) -> None:
        """Plant an empty repository and its tool directory, and stand in it."""
        # Resolved, since a stand-in logs the directory the system names.
        base = tmp_path.resolve()
        self.dir = base / "repo"
        self.dir.mkdir()
        self.bin = base / "bin"
        self.log = self.bin / "log"
        self.handed = self.bin / "handed"
        self.env = env(base / "home")
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        path = support.git_only(self.bin)
        for name in real:
            (self.bin / name).symlink_to(support.tool(name))
        monkeypatch.setenv("PATH", path)
        monkeypatch.setenv("TOP", str(self.dir))
        monkeypatch.chdir(self.dir)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.dir, env=self.env, check=True)

    def track(self, *names: str) -> None:
        """Write each file empty and stage it."""
        self.write(dict.fromkeys(names, ""))

    def write(self, files: dict[str, str]) -> None:
        """Write each file's text and stage it."""
        for name, text in files.items():
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "--", *files)

    def configs(self) -> list[dict[str, object]]:
        """Read the config each run was handed.

        Returns:
            The documents, in the order of the runs.

        """
        return [
            decoded.as_object(decoded.load_json(line), "a config")
            for line in decoded.lines(self.handed.read_bytes())
        ]

    def runs(self) -> list[str]:
        """Read the stand-ins' log, the tree's top written as `.`.

        Returns:
            One line per run, in order.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().replace(str(self.dir), ".").splitlines()
