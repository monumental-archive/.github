"""The gate step that runs break:check, read from ci.yml (#1906).

The command's own rows are in tests/unit/test_break_check.py; this
holds the workflow that starts it, a law read from a tracked file's
text, so it is a repository row (#2706).
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

CI = repo_support.CANON / ".github" / "workflows" / "ci.yml"


# ci.yml runs the task once on every pull request, in the lint leg: the
# test leg has a row per task and platform, and stele ships for no
# Windows one (#3303).
def test_the_step() -> None:
    """In the gate job, before "Run the gate", with no author condition."""
    gate = workflow_yaml.steps(workflow_yaml.jobs(workflow_yaml.document(CI))["gate"])
    names = [step.get("name") for step in gate]
    at = names.index("The title declares what the change breaks")
    step = gate[at]
    assert at < names.index("Run the gate")
    restore = names.index("Restore the cargo caches (unsigned gate only)")
    assert restore < at
    assert step.get("if") == (
        "${{ matrix.task == 'ci:lint' && matrix.shard == 1"
        " && github.event_name == 'pull_request' }}"
    )
    assert step.get("run") == ("mise run belt -- own-config mise run break:check")
    assert step.get("env") == {
        "PR_TITLE": "${{ github.event.pull_request.title }}",
        "PR_BODY": "${{ github.event.pull_request.body }}",
    }
