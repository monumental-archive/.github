"""policy_load's helpers, shared by both suites (#2706).

tests/unit/test_policy_load.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


TASK = "lint:policy-load"
ASSERT = "slsa/assert-policy.json"
# The stub answers STUB_<document's stem> as its status, 0 when unset.
STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
print("stub stele: loading " + sys.argv[-1], file=sys.stderr)
stem = os.path.basename(sys.argv[-1]).split(".")[0].replace("-", "_").upper()
sys.exit(int(os.environ.get("STUB_" + stem, "0")))
"""


class Planted:
    """A planted git tree, the stub stele on PATH, the row standing in it."""

    def __init__(self, tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Plant an empty repository and the stub, which loads everything."""
        self.tree = tree / "tree"
        self.bin = tree / "bin"
        self.tree.mkdir()
        self.bin.mkdir()
        stele = self.bin / "stele"
        stele.write_text(f"#!{sys.executable}\n{STUB}")
        stele.chmod(0o755)
        self.log = self.bin / "log"
        self.monkeypatch = monkeypatch
        self.env = support.environment(STUB_LOG=str(self.log))
        self.env["PATH"] = f"{self.bin}:{self.env.get('PATH', '')}"
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            check=True,
        )

    def plant(self, rel: str, *, track: bool = True) -> None:
        """Write one policy document, tracked unless asked otherwise."""
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n")
        if track:
            self.git("add", "--", rel)

    def answer(self, stem: str, status: int) -> None:
        """Make the stub exit with `status` on the document named `stem`."""
        self.env[f"STUB_{stem}"] = str(status)
        self.monkeypatch.setenv(f"STUB_{stem}", str(status))

    def logged(self) -> list[str]:
        """Read the stub's argument log.

        Returns:
            One line per call, its arguments space-joined.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()
