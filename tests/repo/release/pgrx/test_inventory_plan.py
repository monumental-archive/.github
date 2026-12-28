"""build-pgrx-extension.yml starts `belt inventory-plan` (#1371).

The repository rows of the pgrx-extension plan step: the shipped step
is the launch line from the canon tree, and it states the prefix the
producer join reads. The command's own decisions are
tests/unit/release/pgrx/test_inventory_plan.py's rows.
"""

from belt import decoded, plan_producers, workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-pgrx-extension.yml"
STEP = "Emit the inventory plan (what this cell built, from its own inputs)"


def step() -> dict[str, object]:
    """Read the plan step of the shipped workflow.

    Returns:
        The step, as workflow_yaml reads it.

    """
    document = workflow_yaml.document(WORKFLOW)
    (found,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == STEP
    ]
    return found


# The cell runs the helper the unit rows run, and the join can see it.
def test_the_shipped_step_calls_the_helper() -> None:
    """The run: is the call alone, from the canon tree."""
    assert step()["run"] == (
        '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" inventory-plan'
        ' -- "${UNTRUSTED_CRATE_DIR}" "${PG}"\n'
    )


def test_the_step_states_its_prefix_and_its_marker() -> None:
    """belt/plan_producers.py joins the marker to PLAN_DOC_PREFIX."""
    declared, _ = plan_producers.markers(plan_producers.leg(WORKFLOW))
    assert ("pgrx-extension", "sbom-pgrx-") in declared
    env = decoded.as_object(step()["env"], "env")
    assert env["PLAN_DOC_PREFIX"] == "sbom-pgrx-"
