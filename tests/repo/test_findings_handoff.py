"""The canon's own workflows hand their findings on (#1933).

The checker and its planted rows are
tests/unit/test_findings_handoff.py's; these read the canon's tree.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from belt import decoded, finding_records, findings, workflow_yaml
from tests.repo import support as repo_support
from tests.support.findings_handoff import (
    ACTION,
    action_problems,
    population,
    problems,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

CANON = repo_support.CANON


def test_every_job_hands_its_findings_on() -> None:
    """Every job hands on as its last step; every report reads them."""
    assert problems(CANON) == []


def test_the_set_is_the_reporting_workflows() -> None:
    """The computation reaches a direct workflow, a callee and a stub."""
    names = {p.name for p in population(CANON)}
    assert "slsa.yml" in names
    assert "repo-mutants.yml" in names
    assert "self-records.yml" in names
    assert "gate.yml" not in names


def test_every_step_of_the_action_runs_whatever_the_job_did() -> None:
    """A failed or cut-off job still hands on what it recorded (#3161)."""
    assert action_problems(workflow_yaml.document(CANON / ACTION)) == []


def test_the_action_lays_the_records_out_by_job(
    tmp_path: Path, env: support.Env
) -> None:
    """Its own staging body, run for a job: the report reads the job's id."""
    runs = decoded.as_object(workflow_yaml.document(CANON / ACTION)["runs"], "runs")
    stage, upload = workflow_yaml.steps(runs)
    assert stage["env"] == {
        "JOB_ID": "${{ job.check_run_id }}",
        "STAGE": "${{ runner.temp }}/findings-by-job",
    }
    assert upload["with"] == {
        "name": "findings-${{ job.check_run_id }}",
        "path": "${{ runner.temp }}/findings-by-job/",
        "if-no-files-found": "ignore",
        "retention-days": 1,
    }
    staged = tmp_path / "findings-by-job"
    job = env(RUNNER_TEMP=str(tmp_path), JOB_ID="11", STAGE=str(staged))
    argv = ["bash", "-e", "-o", "pipefail", "-c", decoded.as_str(stage["run"], "run")]
    subprocess.run(argv, env=job, check=True)
    assert not staged.exists()
    written = tmp_path / "findings"
    written.mkdir()
    (written / "a.jsonl").write_text(findings.record("lint:a", "x", "m", ()) + "\n")
    subprocess.run(argv, env=job, check=True)
    assert finding_records.read_findings(staged) == finding_records.Findings(
        (finding_records.Finding(11, "lint:a", "x", "m"),), ()
    )
