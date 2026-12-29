"""input_forwarding.py, what a local call forwards, on workflows nobody wrote.

The properties of `test_input_forwarding.py`'s fixed rows (#3655), over
generated trees of workflows that call each other:

- V: each input and secret of a called workflow with no marker is named, but
  in a file that declares a default, and each universal one a call does not
  pass is, at that call; nothing else is.
- R: a file yq cannot parse, or loses a comment of, is refused by its name
  beside every finding of the others, and a workflow of any shape is judged
  or refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING, NamedTuple

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, input_forwarding, workflow_yaml
from belt.publish_stub import inner
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.lost_comments import refusal
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:input-forwarding"
FLOWS = ".github/workflows"
MARKERS = st.sampled_from([
    "forwarding: universal",
    "forwarding: universal",
    "forwarding: discretionary, why",
    "forwarding: x",
    "why",
])
DEFAULTED = MARKERS | st.just("forwarding-default: discretionary")
DECLARED: st.SearchStrategy[object] = drawn.DECLARED.map(dict[str, object])
ON: st.SearchStrategy[object] = st.one_of(
    drawn.EVENTS,
    *[
        st
        .fixed_dictionaries({}, optional={"inputs": DECLARED, "secrets": DECLARED})
        .map(dict[str, object])
        .map(lambda call: {"workflow_call": call})
    ]
    * 3,
)
PASSED: st.SearchStrategy[object] = st.dictionaries(
    st.sampled_from(["a", "b-c", "dry-run"]), drawn.TEXT
).map(dict[str, object])
CALL: st.SearchStrategy[dict[str, object]] = drawn.shuffled(
    st.fixed_dictionaries(
        {
            "uses": st.sampled_from([
                "$/.github/workflows/a.yml",
                "$/.github/workflows/b.yml",
                "$/.github/workflows/none.yml",
                "o/r/.github/workflows/a.yml@v1",
            ])
        },
        optional={"with": PASSED, "secrets": PASSED | st.just("inherit")},
    )
)
DOCUMENTS = st.builds(
    lambda document, on: {**document, "on": on}, drawn.of_jobs(CALL), ON
)


class Declared(NamedTuple):
    """One declaration of a workflow, and its marker's word."""

    kind: str
    name: str
    word: str


def word_of(workflow: Workflow, section: str, name: str) -> str:
    """Read the marker that stands in a declaration.

    It stands from the key's line to the line before the next key that is
    not the declaration's own; below a section's last, a line of comment is
    in it only right of the section's key.

    Returns:
        Its word, the last where there are several; empty for none.

    """
    keys = [node for node in workflow.nodes if node.key]
    top = f"on/workflow_call/{section}"
    own = [node for node in keys if node.path == f"{top}/{name}"]
    if not own:
        return ""
    start = own[0]
    below = [
        node
        for node in keys[keys.index(start) + 1 :]
        if not node.path.startswith(f"{start.path}/")
    ]
    end = below[0].line if below else len(workflow.lines) + 2
    last = not below or not below[0].path.startswith(f"{top}/")
    (edge,) = [node.column for node in keys if node.path == top]
    words = [
        word
        for remark in workflow.remarks
        if start.line <= remark.line < end
        if not (last and remark.whole and remark.column <= edge)
        for word in ("universal", "discretionary")
        if remark.text.startswith(f"forwarding: {word}")
    ]
    return words[-1] if words else ""


def declared(workflow: Workflow) -> list[Declared]:
    """List what a workflow declares.

    Returns:
        Each input and secret, in the order written.

    """
    call = inner(inner(workflow.document, "on"), "workflow_call")
    return [
        Declared(kind, name, word_of(workflow, section, name))
        for section, held in call.items()
        for kind in ["input" if section == "inputs" else "secret"]
        for name in decoded.as_object(held, section)
    ]


def passes(job: dict[str, object], one: Declared) -> bool:
    """Say whether a job passes an input or a secret.

    Returns:
        True when it does, by its name or with every secret.

    """
    if one.kind == "input":
        return one.name in inner(job, "with")
    return job.get("secrets") == "inherit" or one.name in inner(job, "secrets")


@given(
    st.dictionaries(
        st.sampled_from(["a.yml", "b.yml"]),
        drawn.workflows(DOCUMENTS, MARKERS)
        | drawn.workflows(DOCUMENTS, MARKERS)
        | drawn.workflows(DOCUMENTS, DEFAULTED)
        | drawn.workflows(DOCUMENTS, st.just("forwarding: universal")),
    ),
    st.sampled_from([{}, {}, {f"{FLOWS}/c.yml": "on: [push\n"}]),
)
def test_each_universal_key_is_forwarded(
    tree: dict[str, Workflow], broken: dict[str, str]
) -> None:
    """The refused files, then each unmarked declaration, then each call."""
    tree = dict(sorted(tree.items()))
    flows = {f"{FLOWS}/{name}": held.source for name, held in tree.items()}
    with trees.standing({**flows, **broken}):
        said = ended(TASK, lambda: input_forwarding.main([]))
    skipped = "workflows" if not flows and not broken else ""
    lost = {name: why for name, held in tree.items() if (why := refusal(held))}
    tree = {name: held for name, held in tree.items() if name not in lost}
    calls = [
        (name, job, held, str(held["uses"]).removeprefix("$/.github/workflows/"))
        for name, workflow in tree.items()
        for job, held in workflow_yaml.jobs(workflow.document).items()
        if str(held["uses"]).startswith("$/.github/workflows/")
    ]
    called = {callee for *_, callee in calls}
    want = [f"{FLOWS}/{name}: {why}" for name, why in lost.items()]
    refused = len(want)
    want += [
        f"{one.kind} {one.name} in {name} carries no forwarding marker"
        for name, workflow in tree.items()
        if name in called
        and not any(
            remark.text.startswith("forwarding-default: discretionary")
            for remark in workflow.remarks
        )
        for one in declared(workflow)
        if not one.word
    ]
    want += [
        f"{FLOWS}/{name}:{job}: does not forward universal"
        f" {one.kind} {one.name} of {callee}"
        for name, job, held, callee in calls
        if callee in tree
        for one in declared(tree[callee])
        if one.word == "universal" and not passes(held, one)
    ]
    found = said.err.split(f"{TASK}: ")[1:]
    if broken:
        assert found.pop(refused).startswith(f"{FLOWS}/c.yml: ")
    assert [each.removesuffix("\n") for each in found] == want
    if want or broken:
        assert (said.status, said.out) == (1, "")
    elif calls:
        assert said.out.startswith(f"{TASK}: every universal input is forwarded")
    else:
        skipped = skipped or "local reusable-workflow callers"
        assert said == (0, f"{TASK}: no {skipped}, skipped\n", "")


@given(
    st.sampled_from(["input", "secret"]),
    st.sampled_from(["a", "b-c"]),
    st.dictionaries(
        st.sampled_from(["with", "secrets"]), PASSED | st.just("inherit") | JSON
    ),
)
def test_a_job_forwards_what_it_passes(
    kind: str, name: str, job: dict[str, object]
) -> None:
    """Its own key by name, or every secret by `inherit`; nothing else is."""
    call = input_forwarding.Call("j", "a.yml", job)
    held = job.get("with" if kind == "input" else "secrets")
    passed = (isinstance(held, dict) and name in held) or (
        kind == "secret" and held == "inherit"
    )
    assert call.forwards(kind, name) == passed


@given(drawn.workflows(DOCUMENTS, MARKERS))
def test_a_declaration_the_file_has_no_key_for_has_no_marker(
    workflow: Workflow,
) -> None:
    """As one an alias names has none: there is no place for it to stand."""
    path = "on/workflow_call/inputs/none"
    assert input_forwarding.marker(path, workflow.nodes, workflow.remarks) is None


@given(DOCUMENTS.flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and a refusal names the file."""
    with trees.standing({f"{FLOWS}/a.yml": json.dumps(shape)}):
        said = ended(TASK, lambda: input_forwarding.main([]))
    assert said.status == 0 or "a.yml" in said.err
