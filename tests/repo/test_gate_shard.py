"""The gate's plan against the canon's own tree (#2160).

The repository rows of tests/unit/test_gate_shard.py: ci.yml runs the
plan, the canon's own file shards its `test`, and Renovate's pattern
reads every image out of the delivered table (#2940).
"""

from typing import TYPE_CHECKING

from belt import decoded, gate_shard
from belt.tracked import tracked
from tests.repo import support as repo_support
from tests.support.gate_shard import legs
from tests.support.renovate_preset import compiled

if TYPE_CHECKING:
    import pytest

HERE = repo_support.MISE
CI = HERE.parent / ".github" / "workflows" / "ci.yml"
RENOVATE = HERE.parent / "renovate.json"
# The one file pattern of the manager that moves the gate's images.
TABLE_PATTERN = "/^mise/gate-shards\\.toml$/"


def test_the_workflow_runs_the_plan() -> None:
    """ci.yml's gate matrix is the plan job's output, nothing else."""
    text = CI.read_text()
    assert "      matrix: ${{ fromJSON(needs.plan.outputs.legs) }}\n" in text
    assert 'ORG_CANON_DIR:?}" gate-shard plan >> "${GITHUB_OUTPUT}"' in text


def test_each_row_runs_on_its_image_and_reports_by_platform() -> None:
    """The job runs on the row's image, its reports under its platform (#2940)."""
    gate = CI.read_text().split("\n  gate:\n")[1].split("\n  pgrx:\n")[0]
    assert "\n    runs-on: ${{ matrix.image }}\n" in gate
    reports = "${{ runner.temp }}/shard-reports"
    assert f"ORG_SHARD_REPORTS: {reports}/${{{{ matrix.platform }}}}\n" in gate
    assert f"          path: {reports}\n" in gate


def test_the_belts_lock_covers_every_platform() -> None:
    """Each platform a repository may name installs from the belt's lock (#2932)."""
    assert gate_shard.unlocked([*gate_shard.load().images], gate_shard.BELT) == []


def test_the_canon_shards_its_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """The canon's own file shards its `test` on eight runners."""
    monkeypatch.chdir(HERE.parent)
    rows = legs(
        gate_shard.plan(gate_shard.load(), tracked(root=HERE.parent), HERE.parent)
    )
    assert [("test", "test", k, 8) for k in range(1, 9)] == [
        r for r in rows if r[0] == "test"
    ]


def image_managers() -> list[dict[str, object]]:
    """Read renovate.json's managers over the delivered table.

    Returns:
        Each one whose only file pattern is the table's, as written.

    """
    config = decoded.as_object(
        decoded.load_json(RENOVATE.read_bytes()), "renovate.json"
    )
    listed = decoded.as_array(config["customManagers"], "customManagers")
    managers = [decoded.as_object(m, "customManagers[]") for m in listed]
    return [m for m in managers if m["managerFilePatterns"] == [TABLE_PATTERN]]


def test_renovate_reads_every_image_of_the_delivered_table() -> None:
    """One dependency per entry, named as the github-actions manager names it.

    The pattern is renovate.json's own, never a copy (#2940).
    """
    [manager] = image_managers()
    assert manager["datasourceTemplate"] == "github-runners"
    assert compiled(TABLE_PATTERN[1:-1]).search("mise/gate-shards.toml")
    [pattern] = decoded.as_array(manager["matchStrings"], "matchStrings")
    found = compiled(decoded.as_str(pattern, "matchStrings[]")).finditer(
        gate_shard.TABLE.read_text()
    )
    read = [(m["depName"], m["currentValue"]) for m in found]
    assert read == [("ubuntu", "26.04"), ("ubuntu", "26.04-arm"), ("macos", "26")]
    assert [f"{name}-{value}" for name, value in read] == [
        *gate_shard.load().images.values()
    ]
