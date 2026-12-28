"""The gate's plan against the canon's own tree (#2160).

The repository rows of tests/unit/test_gate_shard.py: ci.yml runs the
plan, each plan's step is handed the caller's counts, the canon's `test`
takes a count of its own, and Renovate's pattern reads every image out of
the delivered table (#2940).
"""

import pytest

from belt import decoded, gate_shard, gate_table, workflow_yaml
from belt.tracked import tracked
from tests.repo import support as repo_support
from tests.support.gate_shard import legs
from tests.support.renovate_preset import compiled

HERE = repo_support.MISE
WORKFLOWS = HERE.parent / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"
RENOVATE = HERE.parent / "renovate.json"
# The one file pattern of the manager that moves the gate's images.
TABLE_PATTERN = "/^mise/gate-shards\\.toml$/"


def test_the_workflow_runs_the_plan() -> None:
    """ci.yml's gate matrix is the plan job's output, nothing else."""
    text = CI.read_text()
    assert "      matrix: ${{ fromJSON(needs.plan.outputs.legs) }}\n" in text
    assert 'ORG_CANON_DIR:?}" gate-shard plan >> "${GITHUB_OUTPUT}"' in text


def test_a_packed_tasks_jobs_run_the_plans_other_matrices() -> None:
    """The build first, then its shards, by the one archive the row names (#3384)."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(CI))
    builds, shards = jobs["test-builds"], jobs["test-shards"]
    assert [job["strategy"] for job in (builds, shards)] == [
        {
            "fail-fast": False,
            "matrix": f"${{{{ fromJSON(needs.plan.outputs.{name}) }}}}",
        }
        for name in ("builds", "shards")
    ]
    assert (builds["needs"], shards["needs"]) == ("plan", ["plan", "test-builds"])
    named = [
        decoded.as_object(step["with"], "with")["name"]
        for job, action in ((builds, "upload"), (shards, "download"))
        for step in workflow_yaml.steps(job)
        if str(step.get("uses")).startswith(f"actions/{action}-artifact@")
    ]
    assert named[0] == named[1] == "${{ matrix.archive }}"
    # The coverage job holds the shards of every job to the plan.
    gathers = workflow_yaml.steps(jobs["coverage"])
    [handed] = [step["env"] for step in gathers if " union " in str(step.get("run"))]
    rows = decoded.as_object(handed, "env")[gate_shard.ROWS]
    assert rows == "${{ needs.plan.outputs.rows }}"


@pytest.mark.parametrize(
    ("workflow", "plans"),
    [
        ("ci.yml", ["plan", "plan mutants"]),
        ("repo-mutants.yml", ["plan mutants"]),
        ("repo-deep-tests.yml", ["plan deep-tests"]),
    ],
)
def test_every_plan_is_handed_the_callers_counts(
    workflow: str, plans: list[str]
) -> None:
    """Each plan's step has the caller's variable in its environment (#3245)."""
    document = workflow_yaml.document(WORKFLOWS / workflow)
    handed = {
        str(step["run"]).split(" gate-shard ")[1].split(" >> ")[0]: step.get("env")
        for job in workflow_yaml.jobs(document).values()
        for step in workflow_yaml.steps(job)
        if " gate-shard plan" in str(step.get("run"))
    }
    counts = {gate_shard.COUNTS: f"${{{{ vars.{gate_shard.VARIABLE} }}}}"}
    assert handed == dict.fromkeys(plans, counts)


def test_each_row_runs_on_its_image_and_reports_by_platform() -> None:
    """The job runs on the row's image, its reports under its platform (#2940)."""
    gate = CI.read_text().split("\n  gate:\n")[1].split("\n  pgrx:\n")[0]
    assert "\n    runs-on: ${{ matrix.image }}\n" in gate
    reports = "${{ runner.temp }}/shard-reports"
    assert f"ORG_SHARD_REPORTS: {reports}/${{{{ matrix.platform }}}}\n" in gate
    assert f"          path: {reports}\n" in gate


def test_every_rows_steps_run_in_one_shell() -> None:
    """Windows' own is PowerShell, which reads none of them (#3303)."""
    gate = workflow_yaml.jobs(workflow_yaml.document(CI))["gate"]
    assert gate["defaults"] == {"run": {"shell": "bash"}}


def test_the_belts_lock_covers_every_platform() -> None:
    """Each platform a repository may name installs from the belt's lock (#2932)."""
    assert gate_shard.unlocked([*gate_table.images()], gate_shard.BELT) == []


def test_the_canons_tests_take_a_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """`[test] test = 8` handed to the canon's own tree: eight runners (#3245)."""
    monkeypatch.chdir(HERE.parent)
    counts, files = "[test]\ntest = 8\n", tracked(root=HERE.parent)
    rows = legs(gate_shard.plan(gate_shard.load(), counts, files, HERE.parent))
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
        gate_table.TABLE.read_text()
    )
    read = [(m["depName"], m["currentValue"]) for m in found]
    assert read == [
        ("ubuntu", "26.04"),
        ("ubuntu", "26.04-arm"),
        ("macos", "15-intel"),
        ("macos", "26"),
        ("windows", "2025"),
    ]
    assert [f"{name}-{value}" for name, value in read] == [
        *gate_table.images().values()
    ]
