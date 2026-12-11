"""continuous.yml starts `belt inventory-digests` (#2191).

The repository row of the inventory step: the shipped step is the
launch line alone, under the belt's Python. The command's own
decisions are tests/unit/release/test_inventory_digests.py's rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "continuous.yml"
COMMAND = "inventory-digests"


def test_the_shipped_step_calls_the_command() -> None:
    """The step's run: is the command alone, under the belt's Python."""
    document = workflow_yaml.document(WORKFLOW)
    (step,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == "Inventory each pushed digest from the registry"
    ]
    assert f'"${{ORG_PYTHON}}" -I "${{ORG_CANON_DIR:?}}" {COMMAND}' == step["run"]
