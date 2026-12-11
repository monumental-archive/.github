"""build-go-binary.yml starts belt/release/check_go_stamps.py (#1371).

The repository row of the go-binary stamp check: the shipped
workflow's step is the launch line alone, through `.org-canon`. The
command's own decisions are tests/unit/release/test_check_go_stamps.py's
rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-go-binary.yml"


def step(name: str) -> dict[str, object]:
    """Read one step of the shipped workflow by its name.

    Returns:
        The step, as workflow_yaml reads it.

    """
    document = workflow_yaml.document(WORKFLOW)
    (found,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == name
    ]
    return found


# The job runs the helper the unit rows run, through the one link.
def test_the_shipped_step_calls_the_helper() -> None:
    """The run: is the call alone, through `.org-canon`."""
    body = step("Refuse a binary whose stamp is not the released commit")["run"]
    assert body == '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" check-go-stamps\n'
