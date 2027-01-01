"""The gate's plan against the canon's own tree (#2160).

The repository rows of tests/unit/test_gate_shard.py: ci.yml runs the
plan, each plan's step is handed the caller's counts, each row's step its
platform (#3952), the canon's `test` takes a count of its own, and
Renovate's pattern reads every image out of the delivered table (#2940).
"""

import re
from typing import TYPE_CHECKING

import pytest

from belt import (
    coverage_run,
    decoded,
    gate_shard,
    gate_table,
    mise_config,
    shard_runner,
    workflow_yaml,
)
from belt.tracked import tracked
from tests.repo import support as repo_support
from tests.support.gate_shard import legs
from tests.support.renovate_preset import compiled

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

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
    assert 'CANON_PATH:?}" gate-shard plan\n' in text


def test_the_union_is_handed_every_row() -> None:
    """The gate's own and the packed tasks', which another workflow runs (#3384)."""
    coverage = workflow_yaml.jobs(workflow_yaml.document(CI))["coverage"]
    [handed] = [
        decoded.as_object(step["env"], "env")
        for step in workflow_yaml.steps(coverage)
        if " union " in str(step.get("run"))
    ]
    assert handed[gate_shard.ROWS] == "${{ needs.plan.outputs.rows }}"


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
        str(step["run"]).split(" gate-shard ")[1]: step.get("env")
        for job in workflow_yaml.jobs(document).values()
        for step in workflow_yaml.steps(job)
        if " gate-shard plan" in str(step.get("run"))
    }
    counts = {gate_shard.COUNTS: f"${{{{ vars.{gate_shard.VARIABLE} }}}}"}
    assert handed == dict.fromkeys(plans, repo_support.CANON_PATH | counts)


def test_each_row_runs_on_its_image_and_reports_by_platform() -> None:
    """The job runs on the row's image, its reports under its platform (#2940)."""
    gate = CI.read_text().split("\n  gate:\n")[1].split("\n  pgrx:\n")[0]
    assert "\n    runs-on: ${{ matrix.image }}\n" in gate
    reports = "${{ runner.temp }}/shard-reports"
    assert f"ORG_SHARD_REPORTS: {reports}/${{{{ matrix.platform }}}}\n" in gate
    assert f"          path: {reports}\n" in gate


@pytest.mark.parametrize(
    ("workflow", "job", "platform"),
    [
        ("ci.yml", "gate", "matrix.platform"),
        ("test-platform.yml", "build", "inputs.platform"),
        ("test-platform.yml", "shards", "inputs.platform"),
    ],
)
def test_each_row_is_told_its_platform(workflow: str, job: str, platform: str) -> None:
    """A row that is not would measure, whatever it runs on (#3952)."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOWS / workflow))
    [handed] = [
        decoded.as_object(step["env"], "env")
        for step in workflow_yaml.steps(jobs[job])
        if re.search(r" gate-shard (run|build) ", str(step.get("run")))
    ]
    assert handed[coverage_run.PLATFORM] == f"${{{{ {platform} }}}}"


def test_every_rows_steps_run_in_one_shell() -> None:
    """Windows' own is PowerShell, which reads none of them (#3303)."""
    document = workflow_yaml.document(CI)
    assert document["defaults"] == {"run": {"shell": "bash"}}
    assert "defaults" not in workflow_yaml.jobs(document)["gate"]


def test_the_belts_lock_covers_every_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each platform a repository may name installs from the belt's lock (#2932)."""
    monkeypatch.chdir(HERE.parent)
    configs = mise_config.tree_configs()
    assert gate_shard.unlocked([*gate_table.images()], configs) == []


def test_the_canons_tests_take_a_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """`[test] test = 8` handed to the canon's own tree: eight runners (#3245)."""
    monkeypatch.chdir(HERE.parent)
    counts, files = "[test]\ntest = 8\n", tracked()
    rows = legs(gate_shard.plan(gate_shard.load(), counts, files))
    assert [("test", "test", k, 8) for k in range(1, 9)] == [
        r for r in rows if r[0] == "test"
    ]


def test_a_planted_trees_marked_task_is_packed(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read from the tracked file, and the one beside it is as it was (#4014)."""
    shell = "#!/usr/bin/env bash\n{}set -euo pipefail\nmise run belt -- measured x\n"
    files = {
        "mise.toml": '[tasks.test]\ndepends = ["test:doc", "test:suite"]\n',
        "mise.lock": "",
        "Cargo.toml": '[package]\nname = "x"\n',
        "mise-tasks/test/doc": shell.format(""),
        "mise-tasks/test/suite": shell.format("# gate: platform-build\n"),
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    rows = gate_shard.plan(gate_shard.load(), "", tracked())
    assert [(r["job"], r["task"]) for r in rows if r["leg"] == "test"] == [
        ("legs", "test:doc"),
        ("builds", "test:suite"),
        ("shards", "test:suite"),
    ]


def test_a_platforms_build_is_kept_with_what_it_is_a_build_of() -> None:
    """Each shard holds its command to what is beside the archive (#4014)."""
    document = workflow_yaml.document(WORKFLOWS / "test-platform.yml")
    build, shards = (workflow_yaml.jobs(document)[job] for job in ("build", "shards"))
    [archive] = {
        decoded.as_object(step["env"], "env")["ORG_SHARD_ARCHIVE"]
        for job in (build, shards)
        for step in workflow_yaml.steps(job)
        if " gate-shard " in str(step.get("run"))
    }
    [kept] = [
        decoded.as_object(step["with"], "with")["path"]
        for step in workflow_yaml.steps(build)
        if str(step.get("uses")).startswith("actions/upload-artifact@")
    ]
    assert str(kept).split("\n") == [
        f"{archive}",
        str(shard_runner.build_file(str(archive))),
        "",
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
    assert [name for name, _ in read] == [
        "ubuntu",
        "ubuntu",
        "macos",
        "macos",
        "windows",
    ]
    assert [f"{name}-{value}" for name, value in read] == [
        *gate_table.images().values()
    ]
