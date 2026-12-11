"""build-wasm-npm.yml starts belt/release/pack_wasm.py (#1384).

The repository row of the wasm-npm pack: the shipped workflow's step
is the launch line alone. The command's own decisions are
tests/unit/release/test_pack_wasm.py's rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-wasm-npm.yml"
COMMAND = "pack-wasm"


# The job runs the helper the unit rows run.
def test_the_shipped_step_calls_the_helper() -> None:
    """The step's run: is the helper call alone."""
    document = workflow_yaml.document(WORKFLOW)
    (step,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == "Pack and hash the exact bytes that will publish"
    ]
    # Under the belt's Python (#1543), on one line.
    assert f'"${{ORG_PYTHON}}" -I "${{ORG_CANON_DIR:?}}" {COMMAND}' == step["run"]
