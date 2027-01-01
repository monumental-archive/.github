"""What the deep tests' workflow hands every search it starts (#3807).

A search is a task that runs until its budget is spent, the budget
belt/fuzz_search.py reads. The Python one also starts from the database
its last run kept, and keeps its own (#3808). The fuzz search and its
build run on the image of each row's platform (#3910). The rows read
repo-deep-tests.yml through belt/workflow_yaml.py. What the fuzz job
hands on is tests/repo/test_fuzz_search.py's.
"""

import pytest

from belt import decoded, kept_examples, workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "repo-deep-tests.yml"


@pytest.mark.parametrize("task", ["audit:fuzz", "audit:go-fuzz", "audit:python-fuzz"])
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


@pytest.mark.parametrize(
    ("name", "output", "said"),
    [
        ("fuzz-build", "fuzz-builds", "${{ matrix.where }}"),
        ("fuzz", "fuzz-targets", "${{ matrix.leg }}"),
    ],
)
def test_each_row_of_the_fuzz_search_runs_on_its_platform_s_image(
    name: str, output: str, said: str
) -> None:
    """The plan names the image, and the row's name ends with its platform."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    job = jobs[name]
    assert job["runs-on"] == "${{ matrix.image }}"
    assert decoded.as_str(job["name"], "name").endswith(said)
    assert job["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": f"${{{{ fromJSON(needs.applies.outputs.{output}) }}}}"},
    }
    outputs = decoded.as_object(jobs["applies"]["outputs"], "outputs")
    for each in (name, output):
        assert outputs[each] == f"${{{{ steps.applies.outputs.{each} }}}}"


def test_the_python_search_starts_from_the_database_its_last_run_kept() -> None:
    """One runner restores the artifact, searches in it, and keeps it."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    job = jobs["python-fuzz"]
    assert "strategy" not in job
    assert job["if"] == "${{ needs.applies.outputs.python-properties != 'false' }}"
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    assert "python-fuzz" in decoded.as_array(jobs["report"]["needs"], "needs")

    storage = "${{ runner.temp }}/hypothesis"
    steps = workflow_yaml.steps(job)
    [named] = [step for step in steps if step.get("id") == "kept"]
    assert named["run"] == "mise run belt -- kept-examples"
    [restored] = [
        step
        for step in steps
        if str(step.get("uses")).startswith("actions/download-artifact@")
    ]
    assert restored["if"] == "${{ steps.kept.outputs.run != '' }}"
    assert restored["with"] == {
        "name": kept_examples.NAME,
        "run-id": "${{ steps.kept.outputs.run }}",
        "github-token": "${{ github.token }}",
        "path": f"{storage}/examples",
    }
    [search] = [step for step in steps if step.get("id") == "search"]
    assert search["run"] == "mise run audit:python-fuzz"
    assert search["env"] == {"HYPOTHESIS_STORAGE_DIRECTORY": storage}
    [kept] = [
        step
        for step in steps
        if str(step.get("uses")).startswith("actions/upload-artifact@")
    ]
    assert kept["if"] == "${{ always() && steps.search.outcome != 'skipped' }}"
    uploaded = decoded.as_object(kept["with"], "with")
    assert (uploaded["name"], uploaded["path"]) == (
        kept_examples.NAME,
        f"{storage}/examples",
    )
    order = [steps.index(step) for step in (named, restored, search, kept)]
    assert order == sorted(order)
