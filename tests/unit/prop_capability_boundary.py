"""capability_boundary.py, the boundary, on workflows nobody wrote.

The properties of `test_capability_boundary.py`'s fixed rows (#3655), over
generated trees of workflows:

- V: a workflow is named exactly when its `on` names `workflow_call`, a job
  of it holds `id-token: write` and no line of comment opens with the
  marker, however each is written; a called one that does not say what a
  job holds is refused, and so is a signer whose comments yq loses.
- R: a workflow of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import capability_boundary, decoded
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.lost_comments import refusal
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:capability-boundary"
FLOWS = ".github/workflows"
MARKERS = st.sampled_from([
    "capability-boundary: runs no caller code",
    "capability-boundary:",
    "capability-boundary",
    "the capability-boundary: marker",
    "# capability-boundary: x",
])
JOBS = drawn.called() | drawn.built(drawn.steps())
EVENTS = drawn.EVENTS | st.sampled_from([
    "workflow_call",
    ["push", "workflow_call"],
    {"workflow_call": None},
])
# A job that signs, whatever else it is.
SIGNING = st.builds(
    lambda job, grants: {**job, "permissions": grants},
    JOBS,
    st.sampled_from(["write-all", {"id-token": "write"}]),
)
CALLED = st.builds(
    lambda document, on: {**document, "on": on},
    drawn.of_jobs(JOBS) | drawn.of_jobs(SIGNING),
    EVENTS,
)


def judged(workflow: Workflow) -> str:
    """Judge a workflow by what was drawn.

    Returns:
        The words of its refusal, `breach` or `clean`.

    """
    document = workflow.document
    on = document["on"]
    named = on if isinstance(on, dict | list) else [on]
    if "workflow_call" not in named:
        return "clean"
    held = [
        job.get("permissions", document.get("permissions", "unsaid"))
        for job in decoded.as_object(document["jobs"], "jobs").values()
        if decoded.is_object(job)
    ]
    if "unsaid" in held:
        return "jobs."
    signs = any(
        grants == "write-all"
        or (decoded.is_object(grants) and grants.get("id-token") == "write")
        for grants in held
    )
    if not signs:
        return "clean"
    marked = any(
        remark.whole and remark.text.startswith("capability-boundary:")
        for remark in workflow.remarks
    )
    return refusal(workflow) or ("clean" if marked else "breach")


@given(
    st.dictionaries(
        st.sampled_from([f"{FLOWS}/a.yml", f"{FLOWS}/b.yaml"]),
        drawn.workflows(CALLED, MARKERS | drawn.COMMENT),
    )
)
def test_each_unmarked_signer_that_is_called_is_named(
    tree: dict[str, Workflow],
) -> None:
    """Every breach in one refusal; a file that is refused ends the judging."""
    tree = dict(sorted(tree.items()))
    with trees.standing({name: held.source for name, held in tree.items()}):
        said = ended(TASK, lambda: capability_boundary.main([]))
    if not tree:
        assert said == (0, f"{TASK}: no workflows, skipped\n", "")
        return
    verdicts = {name: judged(held) for name, held in tree.items()}
    refused = [name for name in tree if verdicts[name] not in {"breach", "clean"}]
    breaches = [name for name in tree if verdicts[name] == "breach"]
    if refused:
        assert (said.status, said.out) == (2, "")
        why = verdicts[refused[0]]
        assert said.err.startswith(f"{TASK}: {refused[0]}: {why}")
    elif breaches:
        assert said == (
            1,
            "",
            (
                f"{TASK}: workflow_call workflow holds id-token\n"
                "  without a capability-boundary marker:"
                f" {' '.join(breaches)}\n"
            ),
        )
    else:
        assert said == (0, f"{TASK}: ok\n", "")


@given(CALLED.flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and a refusal names the file."""
    with trees.standing({f"{FLOWS}/a.yml": json.dumps(shape)}):
        said = ended(TASK, lambda: capability_boundary.main([]))
    assert said.status == 0 or f"{FLOWS}/a.yml" in said.err
