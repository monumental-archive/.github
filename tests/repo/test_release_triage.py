"""The gate's release triage keeps its shape (#2727).

`ci.yml`'s `release-triage` job runs the release's dependency triage
on a release commit in the merge queue: the one place the gate reads
an advisory feed, so it runs nowhere else. It sits in the reusable
gate, which runs caller-supplied code, so it holds no identity and no
write. These rows read the real workflow.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from belt import capability_boundary, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest

WORKFLOW = repo_support.CANON / ".github/workflows/ci.yml"


def test_the_triage_runs_only_on_a_release_commit_in_the_queue() -> None:
    """Its condition is a merge group whose head is a release commit."""
    job = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["release-triage"]
    assert (job["needs"], job["if"]) == (
        "plan",
        (
            "${{ github.event_name == 'merge_group'"
            " && needs.plan.outputs.release == 'true' }}"
        ),
    )


def test_the_triage_holds_only_the_read_token() -> None:
    """No id-token and no write: it reads the tree and the feeds."""
    job = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["release-triage"]
    assert job["permissions"] == {"contents": "read"}


def test_the_gate_stays_inside_the_capability_boundary(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """lint:capability-boundary is green on the gate that carries it."""
    status = capability_boundary.main([])
    assert (status, capfd.readouterr()) == (0, ("lint:capability-boundary: ok\n", ""))
