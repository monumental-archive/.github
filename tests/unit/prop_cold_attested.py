"""cold_attested.py, the caches and their markers, on files nobody wrote.

The properties of `test_cold_attested.py`'s fixed rows (#3655), over
generated trees of workflows and actions:

- V: in a workflow a cache with no marker, a marker on a step with no
  cache and one that introduces no step are each a finding on their line,
  and nothing else is; a marker is a run of comment lines that opens with
  it, on the lines above the step's dash and at its column.
- V: in an action every marker is a finding, and every cache.
- R: a file of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import cold_attested, decoded
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.lost_comments import refusal
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from belt import workflow_yaml
    from tests.support.prop_workflows import Workflow

TASK = "lint:cold-attested"
FLOW = ".github/workflows/a.yml"
ACTION = ".github/actions/x/action.yml"
MARKER = "unattested-path:"
MARKERS = st.sampled_from([
    f"{MARKER} a lint's cache",
    f"{MARKER} a lint's cache",
    MARKER,
    f"an {MARKER} x",
    "why",
])
REFERENCES = st.sampled_from([
    "actions/cache@v5",
    "actions/cache/restore@v5",
    "actions/setup-node@v6",
    "jdx/mise-action@v3",
    "actions/checkout@v7",
])
# What caches unless it is told not to, by the name a finding gives it.
BY_DEFAULT = {
    "actions/setup-node@v6": "actions/setup-*",
    "jdx/mise-action@v3": "mise-action",
}
CACHE: st.SearchStrategy[object] = st.sampled_from([False, False, True, "false", None])
STEPS = drawn.steps(REFERENCES, st.dictionaries(st.just("cache"), CACHE))
DOCUMENTS = st.one_of(drawn.of_jobs(drawn.built(STEPS)), drawn.action(STEPS))
FILES = drawn.workflows(DOCUMENTS, MARKERS)


def marked_lines(workflow: Workflow) -> dict[int, tuple[int, int, bool]]:
    """Follow each run of comment lines that opens with the marker.

    Returns:
        By the line below the run: the marker's own line and column, and
        whether the file ends with the run.

    """
    whole = {remark.line: remark for remark in workflow.remarks if remark.whole}
    found: dict[int, tuple[int, int, bool]] = {}
    for line, remark in whole.items():
        if line - 1 in whole or not remark.text.startswith(MARKER):
            continue
        below = line
        while below in whole:
            below += 1
        found[below] = (line, remark.column, whole[below - 1].after == "end")
    return found


def of_step(
    line: int, one: workflow_yaml.Uses | None, *, marked: bool, action: bool
) -> list[tuple[int, str]]:
    """Judge a step on its line by what it uses.

    Returns:
        A line and a message for its finding, if it has one.

    """
    reference = one.reference if one else ""
    held = one.holder.get("with") if one else None
    off = decoded.is_object(held) and held.get("cache") is False
    if one and reference.startswith("actions/cache"):
        if action:
            return [(one.line, cold_attested.CACHE_IN_ACTION)]
        return [] if marked else [(one.line, cold_attested.NO_MARKER)]
    if off or reference not in BY_DEFAULT:
        return [(line, cold_attested.NO_CACHE)] if marked else []
    said = cold_attested.DEFAULT_IN_ACTION if action else cold_attested.DEFAULT
    return [] if marked else [(line, said.format(BY_DEFAULT[reference]))]


def judged(workflow: Workflow, *, action: bool) -> list[tuple[int, str]]:
    """Judge a file by what was drawn.

    Returns:
        A line and a message per finding, by line.

    """
    used = {one.path: one for one in workflow.uses}
    markers = {} if action else marked_lines(workflow)
    found: list[tuple[int, str]] = []
    if action:
        found += [
            (remark.line, cold_attested.MARKER_IN_ACTION)
            for remark in workflow.remarks
            if remark.whole and remark.text.startswith(MARKER)
        ]
    for step in workflow.nodes:
        if not drawn.STEP.fullmatch(step.path):
            continue
        at = markers.get(step.line)
        marked = at is not None and at[1] == step.column
        if marked:
            del markers[step.line]
        one = used.get(step.path)
        found += of_step(step.line, one, marked=marked, action=action)
    found += [
        (line, cold_attested.NO_STEP) for line, _, ends in markers.values() if not ends
    ]
    return sorted(found)


@given(st.dictionaries(st.sampled_from([FLOW, ACTION]), FILES))
def test_each_cache_and_each_marker_is_judged(tree: dict[str, Workflow]) -> None:
    """Every finding on its line, a file's by line, or the first refused."""
    tree = dict(sorted(tree.items()))
    with trees.standing({name: held.source for name, held in tree.items()}):
        said = ended(TASK, lambda: cold_attested.main([]))
    if not tree:
        assert said == (0, f"{TASK}: no workflows or actions, skipped\n", "")
        return
    for name, workflow in tree.items():
        if why := refusal(workflow):
            assert said == (2, "", f"{TASK}: {name}: {why}\n")
            return
    want = [
        f"{TASK}: {name}:{line}: {message}\n"
        for name, workflow in tree.items()
        for line, message in judged(workflow, action=name == ACTION)
    ]
    out = "" if want else f"{cold_attested.CLEAN}\n"
    assert said == (1 if want else 0, out, "".join(want))


@given(st.sampled_from([FLOW, ACTION]), DOCUMENTS.flatmap(broken))
def test_any_shape_is_judged_or_refused(name: str, shape: object) -> None:
    """Never a traceback, and a finding names the file."""
    with trees.standing({name: json.dumps(shape)}):
        said = ended(TASK, lambda: cold_attested.main([]))
    assert said.status == 0 or name in said.err
