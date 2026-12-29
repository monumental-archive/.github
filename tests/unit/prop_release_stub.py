"""release_stub.py, a versioned repository's stubs, on trees nobody wrote.

The properties of `test_release_stub.py`'s fixed rows (#3655), over
generated stubs:

- V: each stub is named when it is not tracked, or is no reusable workflow
  and none of its jobs calls the canon's workflow of its own name at a full
  commit, whatever the other stub is; the changelog is named when git does
  not track it.
- R: a stub of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import identity, release_stub, workflow_yaml
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.prop_workflow_shapes import SHAPE, placed, written

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:release-stub"
RELEASE = ".github/workflows/release.yml"
PUBLISH = ".github/workflows/publish.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"


def references() -> st.SearchStrategy[str]:
    """Draw what a job calls: the canon's workflow, or nearly.

    Returns:
        The strategy.

    """
    whole = [f"{identity.repository()}/{stub}@{SHA}" for stub in (RELEASE, PUBLISH)]
    return st.sampled_from([
        *(whole * 3),
        whole[0][:-1],
        f"{identity.repository()}/{RELEASE}@main",
        f"o/r/{RELEASE}@{SHA}",
    ])


JOBS = drawn.called(references()) | drawn.built(drawn.steps(references()))


def broken(name: str, workflow: Workflow) -> bool:
    """Say whether a stub calls nothing it should.

    Returns:
        True for one that is no reusable workflow and has no job at the
        canon's workflow of its name.

    """
    on = workflow.document.get("on")
    if "workflow_call" in (on if isinstance(on, dict | list) else [on]):
        return False
    calls = [job.get("uses") for job in workflow_yaml.jobs(workflow.document).values()]
    return f"{identity.repository()}/{name}@{SHA}" not in calls


@given(
    placed(drawn.workflows(drawn.of_jobs(JOBS)), RELEASE, PUBLISH),
    st.sampled_from(["tracked", "untracked", "absent"]),
)
def test_each_stub_and_the_changelog_is_judged(
    tree: dict[str, Workflow], changelog: str
) -> None:
    """One finding for the stubs, one for the changelog."""
    log = {"CHANGELOG.md": "x\n"}
    with trees.standing(
        {name: held.source for name, held in tree.items()}
        | (dict[str, str | bytes](log) if changelog == "tracked" else {}),
        untracked=log if changelog == "untracked" else {},
    ):
        said = ended(TASK, lambda: release_stub.main([]))
    if RELEASE not in tree:
        skip = f"{TASK}: no release.yml, not a versioned repo, skipped\n"
        assert said == (0, skip, "")
        return
    bad = [
        f"{name}(missing)" if name not in tree else f"{name}(no pinned org uses)"
        for name in (RELEASE, PUBLISH)
        if name not in tree or broken(name, tree[name])
    ]
    want = [f"versioned repo with broken release stubs: {' '.join(bad)}"] if bad else []
    if changelog != "tracked":
        want.append("versioned repo with no tracked root CHANGELOG.md")
    found = said.err.split(f"{TASK}: ")[1:]
    assert [each.split("\n")[0] for each in found] == want
    assert (said.status, said.out) == ((1, "") if want else (0, f"{TASK}: ok\n"))


@given(st.sampled_from([RELEASE, PUBLISH]), SHAPE)
def test_any_shape_is_judged_or_refused(name: str, shape: object) -> None:
    """Never a traceback, and what is said of the stub names it."""
    stubs = {
        stub: written({"on": "workflow_call", "jobs": {}})
        for stub in (RELEASE, PUBLISH)
    }
    with trees.standing({**stubs, "CHANGELOG.md": "", name: written(shape)}):
        said = ended(TASK, lambda: release_stub.main([]))
    assert said.status == 0 or name in said.err
