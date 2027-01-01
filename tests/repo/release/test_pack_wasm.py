"""build-wasm-npm.yml starts the wasm-npm pack and its smoke (#1384, #3962).

The repository rows of the two: each shipped step is the launch line
alone, the crate is held to its smoke file before anything is built, and
the rebuild leg runs no smoke file. The commands' own decisions are
the rows of test_pack_wasm.py and test_wasm_smoke.py in
tests/unit/release/.
"""

from belt import workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-wasm-npm.yml"
PACK = "Pack, smoke and hash the exact bytes that will publish"
SMOKE = "Refuse a crate with no smoke file"


def steps() -> dict[object, dict[str, object]]:
    """Read the steps of the workflow's one job, in order.

    Returns:
        Each step by its name.

    """
    (job,) = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW)).values()
    return {step.get("name"): step for step in workflow_yaml.steps(job)}


# The job runs the helper the unit rows run.
def test_the_shipped_step_calls_the_helper() -> None:
    """The step's run: is the helper call alone, told which leg it is on."""
    step = steps()[PACK]
    # Under the belt's Python (#1543), on one line.
    assert step["run"] == 'python -I "${CANON_PATH:?}" pack-wasm'
    assert step["env"] == repo_support.CANON_PATH | {
        "UNTRUSTED_VERSION": "${{ inputs.version }}",
        "UNTRUSTED_CRATE_DIR": "${{ inputs.crate-dir }}",
        "REPRO": "${{ inputs.repro }}",
    }


def test_the_smoke_file_is_required_before_the_build() -> None:
    """A first build asks for it ahead of every step that runs the crate."""
    step = steps()[SMOKE]
    assert step["run"] == 'python -I "${CANON_PATH:?}" wasm-smoke'
    assert step["if"] == "${{ !inputs.repro }}"
    assert step["env"] == repo_support.CANON_PATH | {
        "UNTRUSTED_CRATE_DIR": "${{ inputs.crate-dir }}",
    }
    order = list(steps())
    assert order.index(SMOKE) < order.index("Test")
    assert order.index("Test") < order.index("Build the package")
