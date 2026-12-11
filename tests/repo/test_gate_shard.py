"""The gate's plan against the canon's own tree (#2160).

The repository rows of tests/unit/test_gate_shard.py: ci.yml runs the
plan, the canon's own file shards its `test`, and each property task's
APPLIES pattern is in its task's guard, read as the gate's install
table reads it.
"""

from belt import gate_shard
from belt.tracked import tracked
from tests import support
from tests.repo import test_gate_tools as reading
from tests.unit.test_gate_shard import legs

HERE = support.MISE
CI = HERE.parent / ".github" / "workflows" / "ci.yml"


def test_the_workflow_runs_the_plan() -> None:
    """ci.yml's gate matrix is the plan job's output, nothing else."""
    text = CI.read_text()
    assert "      matrix: ${{ fromJSON(needs.plan.outputs.legs) }}\n" in text
    assert 'ORG_CANON_DIR:?}" gate-shard plan >> "${GITHUB_OUTPUT}"' in text


def test_the_applies_table_is_each_tasks_guard() -> None:
    """Each pattern is in the task's own guard, which lists that population.

    The guard is read as the gate's install table reads it, in the
    task's shell or in its command (tests/repo/test_gate_tools.py `guard`,
    #2706). The TypeScript leg's population is its module's own
    PROPERTY_FILES, which APPLIES names rather than restates.
    """
    guarded = ["test:python-properties"]
    names: list[str] = sorted([*guarded, "test:typescript-properties"])
    applied: list[str] = sorted(gate_shard.APPLIES)
    assert names == applied
    tasks = reading.belt_tasks(reading.REAL)
    for task in guarded:
        shell = reading.body(reading.REAL, tasks[task])
        lines = reading.expand(reading.REAL, shell, set())
        paths = reading.guard(reading.REAL, shell, lines).paths
        for pattern in gate_shard.APPLIES[task]:
            assert f"*{pattern.lstrip('*')}" in paths


def test_the_canon_shards_its_tests() -> None:
    """The canon's own file shards its `test` on eight runners."""
    rows = legs(
        gate_shard.plan(gate_shard.load(), tracked(root=HERE.parent), HERE.parent)
    )
    want: list[tuple[object, ...]] = [("test", "test", k, 8) for k in range(1, 9)]
    got: list[tuple[object, ...]] = [r for r in rows if r[0] == "test"]
    assert want == got
