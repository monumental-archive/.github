"""installer_pinned.py, mise's own version, on files nobody wrote.

The properties of `test_installer_pinned.py`'s fixed rows (#3655), over
generated trees of workflows and actions:

- V: a step that runs mise-action is named, by its first line, exactly when
  its own `with.version` is no `YYYY.N.N` string, however it is written;
  every pin is named where they are not all of one version.
- R: a file of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, installer_pinned
from belt.publish_stub import inner
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:installer-pinned"
FLOW = ".github/workflows/a.yml"
ACTION = "x/action.yml"
PINS = ("2026.12.1", "2026.12.14")
REFERENCES = st.sampled_from([
    "jdx/mise-action@v3",
    "jdx/mise-action@0123456789abcdef0123456789abcdef01234567",
    "jdx/mise-action-x@v3",
    "actions/setup-node@v6",
])
VERSIONS: st.SearchStrategy[object] = st.sampled_from([
    *(PINS * 3),
    "latest",
    "v2026.12.1",
    "2026.12",
    2026.12,
    None,
])
INPUTS = st.dictionaries(
    st.sampled_from(["version", "version", "cache"]), VERSIONS, max_size=2
)
PINNED = st.fixed_dictionaries({
    "uses": st.just("jdx/mise-action@v3"),
    "with": st.fixed_dictionaries({"version": st.sampled_from(PINS)}),
}).map(dict[str, object])
STEPS = drawn.steps(REFERENCES, INPUTS) | st.lists(PINNED, max_size=3)
DOCUMENTS = st.one_of(drawn.of_jobs(drawn.built(STEPS)), drawn.action(STEPS))


@given(st.dictionaries(st.sampled_from([FLOW, ACTION]), drawn.workflows(DOCUMENTS)))
def test_each_step_pins_the_one_version(tree: dict[str, Workflow]) -> None:
    """The steps with no pin are one finding, two versions another."""
    tree = dict(sorted(tree.items()))
    with trees.standing({name: held.source for name, held in tree.items()}):
        said = ended(TASK, lambda: installer_pinned.main([]))
    if not tree:
        assert said == (0, f"{TASK}: no workflows or actions, skipped\n", "")
        return
    # A list: two steps can stand on one line, in flow style or as aliases.
    versions = [
        (f"{name}:{used.start}", inner(used.holder, "with").get("version"))
        for name, workflow in tree.items()
        for used in workflow.uses
        if used.reference.startswith("jdx/mise-action@")
    ]
    bad = [place for place, version in versions if version not in PINS]
    pins = [f"{place}: {pin}" for place, pin in versions if pin in PINS]
    findings = said.err.split(f"{TASK}: ")[1:]
    if bad:
        first = decoded.lines(findings.pop(0))[0]
        assert first == f"mise-action without a mise version pin: {' '.join(bad)}"
    if len({pin.partition(": ")[2] for pin in pins}) > 1:
        _, *named = findings.pop(0).rstrip("\n").split("\n  ")
        assert named[:-1] == pins
        bad += pins
    assert not findings
    assert (said.status, said.out) == ((1, "") if bad else (0, f"{TASK}: ok\n"))


@given(st.sampled_from([FLOW, ACTION]), DOCUMENTS.flatmap(broken))
def test_any_shape_is_judged_or_refused(name: str, shape: object) -> None:
    """Never a traceback, and a finding names the file."""
    with trees.standing({name: json.dumps(shape)}):
        said = ended(TASK, lambda: installer_pinned.main([]))
    assert said.status == 0 or name in said.err
