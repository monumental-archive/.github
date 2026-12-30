"""What the deep tests' workflow hands every search it starts (#3807).

A search is a task that runs until its budget is spent, the budget
belt/fuzz_search.py reads. The rows read repo-deep-tests.yml through
belt/workflow_yaml.py. What the fuzz job hands on is
tests/repo/test_fuzz_search.py's.
"""

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "repo-deep-tests.yml"


@pytest.mark.parametrize(
    "task", ["audit:fuzz", "audit:go-fuzz", "audit:python-properties"]
)
def test_each_search_job_reads_the_repository_budget(task: str) -> None:
    """The repository's Actions variable, in every job that starts the task."""
    budgets = {
        decoded.as_object(job["env"], "env").get("FUZZ_SECONDS")
        for job in workflow_yaml.jobs(workflow_yaml.document(WORKFLOW)).values()
        if any(
            step.get("run") == f"mise run {task}" for step in workflow_yaml.steps(job)
        )
    }
    assert budgets == {"${{ vars.FUZZ_SECONDS }}"}
