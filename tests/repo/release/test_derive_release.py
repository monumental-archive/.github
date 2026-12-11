"""publish.yml's facts and VEX steps call `belt derive-release` (#2191).

Each step's `run:` is read from the canon's workflow; the helper's own
rows are tests/unit/release/test_derive_release.py's.
"""

import pytest

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "publish.yml"


@pytest.mark.parametrize(
    ("job", "mode"), [("facts", "facts"), ("sbom", "vex")], ids=["facts", "vex"]
)
def test_the_shipped_step_calls_the_helper(job: str, mode: str) -> None:
    """Each step's run: is the helper call alone, under the belt's Python."""
    document = workflow_yaml.document(WORKFLOW)
    runs = [
        s.get("run")
        for s in workflow_yaml.steps(workflow_yaml.jobs(document)[job])
        if "derive-release" in str(s.get("run"))
    ]
    assert runs == [
        f'"${{ORG_PYTHON}}" -I "${{ORG_CANON_DIR:?}}" derive-release {mode}'
    ]
