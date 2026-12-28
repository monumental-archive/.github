"""build-oci-image.yml starts `belt image-notices` (#3449).

The repository row of the oci-image leg's licence check: where the
shipped step stands, and that it is the launch line on the image the leg
built. The command's own decisions are
tests/unit/release/test_image_notices.py's rows.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-oci-image.yml"
STEP = "Refuse an image that lacks the licence texts it owes"


def test_the_shipped_step_judges_the_image_it_built() -> None:
    """The built image is judged before anything is smoked or pushed."""
    build = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["build"]
    steps = workflow_yaml.steps(build)
    names = [step.get("name") for step in steps]
    at = names.index(STEP)
    assert names[at - 1 : at + 3] == [
        "Build for testing, loaded and unpublished",
        STEP,
        "Smoke the loaded image",
        "Push by digest",
    ]
    step = steps[at]
    assert step["if"] == "${{ !inputs.repro }}"
    assert step["env"] == {
        "IMAGE": "oci-under-test:${{ matrix.arch }}",
        "UNTRUSTED_BINARY_CRATE": "${{ inputs.binary-crate }}",
        "CANON_PATH": "${{ steps.canon.outputs.path }}",
    }
    assert step["run"] == ('python -I "${CANON_PATH:?}" image-notices "${IMAGE}"')
