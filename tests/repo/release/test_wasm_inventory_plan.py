"""build-wasm-npm.yml starts `belt wasm-inventory-plan` (#2191).

The repository row of the wasm-npm plan step: the shipped step is the
launch line, and it states the prefix. The command's own decisions are
tests/unit/release/test_wasm_inventory_plan.py's rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-wasm-npm.yml"
COMMAND = "wasm-inventory-plan"
STEP = "Emit the inventory plan (which package this artifact ships)"


def test_the_shipped_step_calls_the_command() -> None:
    """The step's run: is the command, and it states the prefix."""
    document = workflow_yaml.document(WORKFLOW)
    (step,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == STEP
    ]
    assert f'python -I "${{CANON_PATH:?}}" {COMMAND}' == step["run"]
    assert step["env"] == repo_support.CANON_PATH | {
        "UNTRUSTED_CRATE_DIR": "${{ inputs.crate-dir }}",
        "PLAN_DOC_PREFIX": "sbom-npm-",
    }
