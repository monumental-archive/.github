"""build-source-archive.yml starts belt/release/source_archive.py (#1384).

The repository row of the source-archive build: the canon tree is
linked first, and the step is the launch line alone. The command's
own decisions are tests/unit/release/test_source_archive.py's rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-source-archive.yml"
# The job runs the command from its `.org-canon` link to this tree.
STEP = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" source-archive'


# The job runs the helper the unit rows run.
def test_the_shipped_step_calls_the_helper() -> None:
    """The canon tree is linked first, and the run: is the call alone."""
    document = workflow_yaml.document(WORKFLOW)
    ((before, step),) = [
        (job[:i], s)
        for job in map(workflow_yaml.steps, workflow_yaml.jobs(document).values())
        for i, s in enumerate(job)
        if s.get("name") == "Build the archive twice and prove determinism"
    ]
    # Under the belt's Python (#1543), on one line.
    assert step["run"] == STEP
    assert "$/.github/actions/canon" in [s.get("uses") for s in before]
