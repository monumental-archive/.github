"""nested_permissions.py, a calling job's grants, on workflows nobody wrote.

The properties of `test_nested_permissions.py`'s fixed rows (#3655), over
generated trees of workflows:

- V: a job is named exactly when it has a `uses` and no `permissions`,
  whatever its workflow states and however both are written, and the files
  counted are those with such a call.
- R: a workflow of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import nested_permissions, workflow_yaml
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:nested-permissions"
FLOWS = ".github/workflows"
JOBS = drawn.called() | drawn.built(drawn.steps())


@given(
    st.dictionaries(
        st.sampled_from([f"{FLOWS}/a.yml", f"{FLOWS}/b.yaml"]),
        drawn.workflows(drawn.of_jobs(JOBS)),
    )
)
def test_each_call_with_no_permissions_is_named(tree: dict[str, Workflow]) -> None:
    """By its file and its job, in file order."""
    tree = dict(sorted(tree.items()))
    with trees.standing({name: held.source for name, held in tree.items()}):
        said = ended(TASK, lambda: nested_permissions.main([]))
    if not tree:
        assert said == (0, f"{TASK}: no workflows, skipped\n", "")
        return
    calls = {
        f"{name}:{job}": "permissions" in held
        for name, workflow in tree.items()
        for job, held in workflow_yaml.jobs(workflow.document).items()
        if "uses" in held
    }
    bad = [place for place, stated in calls.items() if not stated]
    if bad:
        head, *named = said.err.split("\n  ")
        assert (said.status, said.out) == (1, "")
        assert head == f"{TASK}: nested uses: job with no permissions block:"
        assert named[: len(named) - len(nested_permissions.TAIL)] == bad
    else:
        files = {place.partition(":")[0] for place in calls}
        clean = f"{TASK}: {len(files)} workflow(s) with uses: jobs clean\n"
        assert said == (0, clean, "")


@given(drawn.of_jobs(JOBS).flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and a finding names the file."""
    with trees.standing({f"{FLOWS}/a.yml": json.dumps(shape)}):
        said = ended(TASK, lambda: nested_permissions.main([]))
    assert said.status == 0 or f"{FLOWS}/a.yml" in said.err
