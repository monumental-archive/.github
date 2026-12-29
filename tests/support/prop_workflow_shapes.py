"""Workflows of any shape, and trees of them, for the laws on workflows (#3655).

tests/support/prop_workflows.py draws the workflows GitHub runs, in every form
YAML gives them. A law is handed whatever a repository tracks, so beside
those it draws from here:

- SHAPE is a workflow or an action with any of its fields, at any depth a
  law reads, a value of another type, or absent;
- `written` is its file;
- `placed` puts drawn workflows at some of the paths named, as a tree.

What SHAPE promises, held by this file's one property: the file is a
document the belt's reader gives back as it was drawn, so what a law refuses
is the shape and never the YAML.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import workflow_yaml
from tests.support import prop_workflows as drawn

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

# A file yq cannot parse.
BROKEN = "on: [push\n"
# A value of each type, at a place that wants another.
ODD: st.SearchStrategy[object] = st.sampled_from([
    None,
    True,
    1,
    1.5,
    "",
    "x",
    [],
    [1],
    ["x"],
    [None],
    {},
    {"x": 1},
    {"x": {"x": []}},
])


def field(wanted: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw a field's value, one in four a value of any type.

    Returns:
        The strategy.

    """
    return st.one_of(wanted, wanted, wanted, ODD)


def fields(**wanted: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw a mapping of some of the fields named, `_` in a name for `-`.

    Returns:
        The strategy.

    """
    named = {name.replace("_", "-"): field(held) for name, held in wanted.items()}
    held: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
        {}, optional=named
    )
    return held.map(dict[str, object])


def some(
    name: st.SearchStrategy[str], held: st.SearchStrategy[object]
) -> st.SearchStrategy[object]:
    """Draw a mapping of drawn names to a field each.

    Returns:
        The strategy.

    """
    named: st.SearchStrategy[dict[str, object]] = st.dictionaries(
        name, field(held), max_size=2
    )
    return named.map(dict[str, object])


STEP = fields(
    uses=drawn.REFERENCE,
    run=drawn.LINE,
    name=drawn.NAME,
    shell=drawn.SHELL,
    env=some(st.just("PLAN_DOC_PREFIX"), drawn.NAME),
    **{"with": some(st.sampled_from(["cache", "version", "name"]), drawn.NAME)},
)
STEPS: st.SearchStrategy[object] = st.lists(field(STEP), max_size=2)
GRANTS = some(drawn.SCOPE, st.just("write")) | st.just("write-all")
ENTRIES = some(st.just("a"), fields(type=st.just("string")))
WORKFLOW_JOB = fields(
    uses=drawn.CALLED,
    steps=STEPS,
    needs=drawn.NEEDS,
    permissions=GRANTS,
    secrets=st.just("inherit"),
    **{"if": drawn.NAME, "with": ENTRIES},
)
EVENTS = some(drawn.EVENT, fields(inputs=ENTRIES, secrets=ENTRIES)) | drawn.EVENTS
SHAPE: st.SearchStrategy[object] = field(
    fields(
        on=EVENTS,
        permissions=GRANTS,
        jobs=some(drawn.JOB, WORKFLOW_JOB),
        runs=fields(steps=STEPS),
    )
)


def written(shape: object) -> str:
    """Write a shape's file, as JSON, which YAML reads.

    Returns:
        Its text.

    """
    return json.dumps(shape) + "\n"


def placed(
    files: st.SearchStrategy[Workflow], *paths: str
) -> st.SearchStrategy[dict[str, Workflow]]:
    """Draw a tree: a workflow at some of the paths, in git's order.

    Returns:
        The strategy.

    """
    optional = dict.fromkeys(sorted(paths), files)
    held: st.SearchStrategy[dict[str, Workflow]] = st.fixed_dictionaries(
        {}, optional=optional
    )
    return held.map(lambda tree: {path: tree[path] for path in sorted(tree)})


@given(SHAPE)
def test_a_shape_is_the_document_its_file_holds(shape: object) -> None:
    """Read back whole through a key: a file that is no mapping is refused."""
    held = workflow_yaml.load_document(written({"held": shape}).encode())
    assert held == {"held": shape}
