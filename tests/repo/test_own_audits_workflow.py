"""What repo-own-audits.yml hands each of a repository's own audits (#3910).

The plan, `belt own-audits`, names each row's task, its job's name and the
image of its platform; the job takes all three from its matrix. The rows
read the workflow through belt/workflow_yaml.py. What the plan writes is
tests/unit/test_own_audits.py's.
"""

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "repo-own-audits.yml"


def test_each_audit_runs_on_its_platform_s_image() -> None:
    """The job names no image itself, and no other row's red cancels it."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    job = jobs["audit"]
    assert job["runs-on"] == "${{ matrix.image }}"
    assert job["name"] == "${{ matrix.name }}"
    assert job["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.listing.outputs.tasks) }}"},
    }
    [run] = [
        step
        for step in workflow_yaml.steps(job)
        if str(step.get("run")).startswith("mise run ")
    ]
    assert (run["run"], run["env"]) == (
        'mise run "${TASK}"',
        {"TASK": "${{ matrix.task }}"},
    )
    outputs = decoded.as_object(jobs["listing"]["outputs"], "outputs")
    assert outputs["tasks"] == "${{ steps.listing.outputs.tasks }}"
