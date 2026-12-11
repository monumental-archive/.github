"""The Rust-binary workflows start belt/release/rust_build.py.

The repository row of the Rust release compile: each class that ships
a Rust binary starts the one command from the canon tree it linked.
The command's own decisions are tests/unit/release/test_rust_build.py's
rows.
"""

import pytest

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOWS = repo_support.CANON / ".github" / "workflows"
START = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" rust-build'


# Both classes that ship a Rust binary compile through this one command.
@pytest.mark.parametrize("workflow", ["build-rust-binary.yml", "build-oci-image.yml"])
def test_each_caller_starts_the_command(workflow: str) -> None:
    """The step runs the belt's command from the canon tree it linked."""
    document = workflow_yaml.document(WORKFLOWS / workflow)
    runs = [
        str(s.get("run", ""))
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
    ]
    assert any(START in r for r in runs)
