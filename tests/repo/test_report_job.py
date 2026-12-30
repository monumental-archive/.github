"""Every scheduled workflow ends with a `report` job (#1887).

The set is computed from the files, never listed: every workflow in
.github/workflows/ with a `schedule:` trigger, and every reusable
workflow that a scheduled workflow calls, from .github/workflows/
(`$/.github/workflows/<file>`) or from a stub in workflow-templates/
(`<owner>/.github/.github/workflows/<file>@<sha>`). A scheduled
workflow whose every job is such a call is a stub: the job lives in
the workflow it calls. One with a job of its own carries the job
itself, so a stub that also has one (self-records.yml) holds both, and
a self-contained template (scorecard.yml) carries it as the canon's own
copy does.

Each one's last job is `report`, its `needs:` reaches every other job,
named or waited for by one that is, it runs `if: ${{ always() }}` and
holds the three grants. Each scheduled stub grants the same three at its
calling job: in a reusable workflow the caller's grant is the ceiling. A
planted workflow with no `report` job, and one with a job its `needs:`
never reaches, are each red by message.
These rows read the canon's own tree; the planted rows, and the set
and the checks they share, are tests/unit/test_report_job.py's.
"""

from __future__ import annotations

import pytest

from belt import workflow_yaml
from tests.repo import support as repo_support
from tests.support.report_job import (
    GRANTS,
    TEMPLATES,
    WORKFLOWS,
    population,
    problems,
    report_problems,
)

CANON = repo_support.CANON


# The canon's own tree.
def test_every_scheduled_workflow_reports() -> None:
    """Every workflow the set computes ends with `report`; every stub grants."""
    assert problems(CANON) == []


def test_the_set_is_not_empty() -> None:
    """The computation reaches direct workflows and the stubs' callees."""
    targets, stubs = population(CANON)
    names = {p.name for p in targets}
    assert "slsa.yml" in names
    assert "repo-records.yml" in names
    assert "self-records.yml" in names
    assert "self-deep-tests.yml" not in names
    assert (CANON / TEMPLATES / "records.yml", "records") in stubs
    assert CANON / TEMPLATES / "scorecard.yml" in targets


def test_the_reproducibility_audit_reports() -> None:
    """repro-check.yml reports too, and no other job of it files (#3563).

    Its scheduled caller is another repository's, so the computed set does
    not reach it.
    """
    path = CANON / WORKFLOWS / "repro-check.yml"
    assert report_problems(path) == []
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    held = {name: job.get("permissions") for name, job in jobs.items()}
    reads = {"contents": "read"}
    others = ("resolve", "rebuild", "rebuild-go", "rebuild-extension", "compare")
    assert held == {**dict.fromkeys(others, reads), "report": {**reads, **GRANTS}}


def test_the_audit_s_schedule_reports() -> None:
    """repro-latest.yml reports, and one job of it may start a run (#3855).

    Its scheduled caller is another repository's too.
    """
    path = CANON / WORKFLOWS / "repro-latest.yml"
    assert report_problems(path) == []
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    held = {name: job.get("permissions") for name, job in jobs.items()}
    assert held == {
        "rebuild": {"contents": "read", "actions": "write"},
        "report": {"contents": "read", **GRANTS},
    }


@pytest.mark.parametrize("language", ["rust", "go", "python", "typescript"])
def test_a_totals_job_waits_for_shards_that_ended(language: str) -> None:
    """After a cancel there are no counts, so no totals job runs (#3167)."""
    document = workflow_yaml.document(CANON / WORKFLOWS / "repo-mutants.yml")
    totals = workflow_yaml.jobs(document)[f"mutants-{language}-totals"]
    ended = """contains(fromJSON('["success","failure"]'), """
    assert totals["if"] == (
        f"${{{{ always() && {ended}needs.mutants-{language}.result) }}}}"
    )
