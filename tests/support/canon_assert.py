"""canon_assert's helpers, shared by both suites (#2706).

tests/unit/test_canon_assert.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from typing import TYPE_CHECKING

from belt import stele_findings
from tests.support.stele_tree import SteleTree

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


TASK = "audit:attestations"
OWNER = "planted-org"
PASS: dict[str, object] = {
    "target": "assert evidence",
    "subject": OWNER,
    "verdict": "PASS",
    "findings": [],
}
FAIL: dict[str, object] = {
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
# What audit:attestations' file hands stele, after `--json`.
EVIDENCE = [
    "assert",
    "evidence",
    "--json",
    "--org",
    OWNER,
    "--policy",
    stele_findings.POLICY,
    "--depth",
    "full",
]
SKIPPED = [f"{TASK}: no tracked security/identity.toml, not the canon, skipped"]
ONE = "on the canon, and the input this leg reads is missing:"
SEVERAL = "on the canon, and input(s) this leg reads are missing:"
NEVER_SKIPS = "  a canon-only audit reds on a missing input, never skips (#738)."


class Planted(SteleTree):
    """A planted git tree of the org's, and a stub stele that answers PASS."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Plant an empty tree and the stub, under the org's name."""
        super().__init__(tmp_path, TASK, env=env, store=store)
        self.env["GITHUB_REPOSITORY_OWNER"] = OWNER
        self.answer(PASS, 0)
