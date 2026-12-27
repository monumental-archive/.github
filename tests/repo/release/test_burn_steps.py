"""Where the workflows read and complete the burn records (#1948).

The command's own rows are tests/unit/release/test_burn_records.py's.
What is here is read from the tracked workflows: the plan is told of the
burned tags before it is made, by a token GitHub serves drafts to, and
no token reaches the step that makes it; and the job that completes the
records runs only once the release is public, with nothing behind it.
"""

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

WORKFLOWS = repo_support.CANON / ".github" / "workflows"
BELT = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}"'
MINT = "actions/create-github-app-token@"
MINTED = "${{ steps.token.outputs.token }}"


def jobs(workflow: str) -> dict[str, dict[str, object]]:
    """Read a workflow's jobs.

    Returns:
        Each job, by its id.

    """
    return workflow_yaml.jobs(workflow_yaml.document(WORKFLOWS / workflow))


@pytest.mark.parametrize(
    ("workflow", "job"),
    [("release.yml", "release-pr"), ("security-release.yml", "assess")],
)
def test_the_plan_is_told_which_tags_burned(workflow: str, job: str) -> None:
    """The mint, the read, the plan, in that order; the token stops at the read."""
    steps = workflow_yaml.steps(jobs(workflow)[job])
    names = [step.get("name") for step in steps]
    read = names.index("Read which tags burned")
    prepare = names.index("Prepare the release")
    minted = [step.get("id") for step in steps].index("token")
    assert minted < read < prepare
    assert decoded.as_str(steps[minted]["uses"], "uses").startswith(MINT)
    granted = decoded.as_object(steps[minted]["with"], "with")
    assert granted["permission-contents"] == "write"
    assert (steps[read]["id"], steps[read]["env"], steps[read]["run"]) == (
        "burned",
        {"GH_TOKEN": MINTED},
        f"{BELT} burn-records tags",
    )
    assert steps[prepare]["env"] == {"BURNED_TAGS": "${{ steps.burned.outputs.tags }}"}


def test_the_records_are_completed_once_the_release_is_public() -> None:
    """After attach, never on a rehearsal, with the App's token and no other."""
    found = jobs("publish.yml")
    job = found["fix-forward-record"]
    assert (job["needs"], job["if"], job["permissions"]) == (
        ["guard", "attach"],
        "${{ !cancelled() && needs.attach.result == 'success' && !inputs.dry-run }}",
        {},
    )
    *_, mint, complete = workflow_yaml.steps(job)
    granted = decoded.as_object(mint["with"], "with")
    assert decoded.as_str(mint["uses"], "uses").startswith(MINT)
    assert granted["permission-contents"] == "write"
    assert (complete["env"], complete["run"]) == (
        {"GH_TOKEN": MINTED},
        f"{BELT} burn-records fix-forward",
    )


def test_no_job_waits_on_the_burn_records() -> None:
    """A red there is seen, and delays nothing."""
    needs = [job.get("needs") for job in jobs("publish.yml").values()]
    assert not [
        found for found in needs if found and "fix-forward-record" in str(found)
    ]
