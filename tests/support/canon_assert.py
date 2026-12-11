"""canon_assert's helpers, shared by both suites (#2706).

tests/unit/test_canon_assert.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

import functools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import stele_findings

if TYPE_CHECKING:
    import pytest

    from tests.support import shared as support


TASK = "audit:attestations"
OWNER = "planted-org"
STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join(sys.argv[1:]) + "\\n")
print("stub stele: walking", file=sys.stderr)
with open(os.environ["STUB_DOC"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""
PASS: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert evidence",
    "subject": OWNER,
    "verdict": "PASS",
    "findings": [],
}
FAIL: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert evidence",
    "subject": OWNER,
    "verdict": "FAIL",
    "findings": [
        {
            "subject": "planted-org/repo@v1.0.0",
            "assertion": "evidence-complete",
            "detail": "no provenance",
        }
    ],
}
ASSERT = "slsa/assert-policy.json"
VERIFY = "slsa/verify-policy.json"
# What audit:attestations' file hands stele, after `--json`.
EVIDENCE = [
    "assert",
    "evidence",
    "--json",
    "--org",
    OWNER,
    "--policy",
    ASSERT,
    "--depth",
    "full",
    "--verify-policy",
    VERIFY,
]
SKIPPED = [f"{TASK}: no tracked security/identity.toml, not the canon, skipped"]
ONE = "on the canon, and the input this leg reads is missing:"
SEVERAL = "on the canon, and input(s) this leg reads are missing:"
NEVER_SKIPS = "  a canon-only audit reds on a missing input, never skips (#738)."


class Planted:
    """A planted git tree, and a stub stele first on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
    ) -> None:
        """Plant an empty tree and the stub, which answers PASS."""
        self.tree = tmp_path
        self.bin = Path(tempfile.mkdtemp())
        request.addfinalizer(functools.partial(shutil.rmtree, self.bin))
        stele = self.bin / "stele"
        stele.write_text(f"#!{sys.executable}\n{STUB}")
        stele.chmod(0o755)
        self.log = self.bin / "log"
        self.doc = self.bin / "doc.json"
        base = env(
            MISE_TASK_NAME=TASK,
            GITHUB_REPOSITORY_OWNER=OWNER,
            STUB_LOG=str(self.log),
            STUB_DOC=str(self.doc),
        )
        self.env = base | {"PATH": f"{self.bin}:{base.get('PATH', '')}"}
        self.answer(PASS, 0)
        self.git("init", "-q")

    def answer(self, doc: dict[str, object], status: int) -> None:
        """Set what the stub prints and exits with."""
        self.doc.write_text(json.dumps(doc))
        self.env["STUB_RC"] = str(status)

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
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the command's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)
