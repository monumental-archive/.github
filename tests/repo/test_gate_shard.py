"""The gate's plan against the canon's own tree (#2160).

The repository rows of tests/unit/test_gate_shard.py: ci.yml runs the
plan, and the canon's own file shards its `test`.
"""

from typing import TYPE_CHECKING

from belt import gate_shard
from belt.tracked import tracked
from tests.repo import support as repo_support
from tests.support.gate_shard import legs

if TYPE_CHECKING:
    import pytest

HERE = repo_support.MISE
CI = HERE.parent / ".github" / "workflows" / "ci.yml"


def test_the_workflow_runs_the_plan() -> None:
    """ci.yml's gate matrix is the plan job's output, nothing else."""
    text = CI.read_text()
    assert "      matrix: ${{ fromJSON(needs.plan.outputs.legs) }}\n" in text
    assert 'ORG_CANON_DIR:?}" gate-shard plan >> "${GITHUB_OUTPUT}"' in text


def test_the_canon_shards_its_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """The canon's own file shards its `test` on eight runners."""
    monkeypatch.chdir(HERE.parent)
    rows = legs(
        gate_shard.plan(gate_shard.load(), tracked(root=HERE.parent), HERE.parent)
    )
    assert [("test", "test", k, 8) for k in range(1, 9)] == [
        r for r in rows if r[0] == "test"
    ]
