"""build-go-binary.yml starts belt/release/build_go_commands.py (#1384).

The repository row of the go-binary build: the shipped workflow's step
is the launch line alone, through `.org-canon`. The command's own
decisions are tests/unit/release/test_build_go_commands.py's rows.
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
    shipped = step("Build every command")
    assert shipped["env"] == {"TARGET": "${{ matrix.target }}"}
    assert shipped["run"] == (
        '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" build-go-commands "${TARGET}"\n'
    )
