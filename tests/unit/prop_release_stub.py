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

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, release_stub, workflow_yaml
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:release-stub"
RELEASE = ".github/workflows/release.yml"
PUBLISH = ".github/workflows/publish.yml"
CANON = "monumental-archive/.github"
SHA = "0123456789abcdef0123456789abcdef01234567"


REFERENCES = st.sampled_from([
    *[f"{CANON}/{stub}@{SHA}" for stub in (RELEASE, PUBLISH)] * 3,
    f"{CANON}/{RELEASE}@{SHA[1:]}",
    f"{CANON}/{RELEASE}@main",
    f"o/r/{RELEASE}@{SHA}",
])
JOBS = drawn.called(REFERENCES) | drawn.built(drawn.steps(REFERENCES))


def unpinned(name: str, workflow: Workflow) -> bool:
    """Say whether a stub calls nothing it should.

    Returns:
        True for one that is no reusable workflow and has no job at the
        canon's workflow of its name.

    """
    on = workflow.document.get("on")
    if "workflow_call" in (on if isinstance(on, dict | list) else [on]):
        return False
    calls = [job.get("uses") for job in workflow_yaml.jobs(workflow.document).values()]
    return f"{CANON}/{name}@{SHA}" not in calls


@given(
    st.dictionaries(
        st.sampled_from([RELEASE, PUBLISH]), drawn.workflows(drawn.of_jobs(JOBS))
    ),
    st.sampled_from(["tracked", "untracked", "absent"]),
)
def test_each_stub_and_the_changelog_is_judged(
    tree: dict[str, Workflow], changelog: str
) -> None:
    """One finding for the stubs, one for the changelog."""
    tree = dict(sorted(tree.items()))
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
        if name not in tree or unpinned(name, tree[name])
    ]
    want = [f"versioned repo with broken release stubs: {' '.join(bad)}"] if bad else []
    if changelog != "tracked":
        want.append("versioned repo with no tracked root CHANGELOG.md")
    found = said.err.split(f"{TASK}: ")[1:]
    assert [decoded.lines(each)[0] for each in found] == want
    assert (said.status, said.out) == ((1, "") if want else (0, f"{TASK}: ok\n"))


@given(st.sampled_from([RELEASE, PUBLISH]), drawn.of_jobs(JOBS).flatmap(broken))
def test_any_shape_is_judged_or_refused(name: str, shape: object) -> None:
    """Never a traceback, and what is said of the stub names it."""
    stubs = {
        stub: json.dumps({"on": "workflow_call", "jobs": {}})
        for stub in (RELEASE, PUBLISH)
    }
    with trees.standing({**stubs, "CHANGELOG.md": "", name: json.dumps(shape)}):
        said = ended(TASK, lambda: release_stub.main([]))
    assert said.status == 0 or name in said.err
