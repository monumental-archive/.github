"""vex_one_per_merge.py's count, over changes nobody wrote (#3653).

Each example is a real history, `origin/main` moved on since the branch left
it, so the count is of what git answers:

- V: `changed` names each decision a range adds or edits exactly once, spelled
  as the file is, whatever its name holds: a decision moved is its new name,
  one removed is none, and a file that is no decision is none.
- V: the lint is red, naming each, exactly when more than one is changed ahead
  of where the branch left `origin/main`: on a pull request's run the merge's
  second parent is the branch.
- R: no decision tracked, a merge group, no `origin/main` and nothing ahead of
  it each skip, in that order.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import vex_one_per_merge, workflow_command
from tests.support import histories
from tests.support.ended import ended
from tests.support.prop_decisions import FOLDER, SUFFIX, Change, change

TASK = "lint:vex-one-per-merge"
ONE = Change({}, {f"{FOLDER}a b{SUFFIX}": "one\n"})


def planted(
    history: histories.History, drawn: Change, event: str | None, main: str
) -> str:
    """Make the branch, and the default branch it left, moved on since.

    Returns:
        The range the branch adds.

    """
    # What the default branch gained: a decision that is not the change's.
    later = drawn.base | {f"{FOLDER}later{SUFFIX}": "main's\n"}
    base, head, moved, merge = history.commit(
        histories.Commit(files=drawn.base),
        histories.Commit(files=drawn.head, parents=(0,)),
        histories.Commit(files=later, parents=(0,)),
        histories.Commit(b"Merge", files=drawn.head | later, parents=(2, 1)),
    )
    stood = merge if event == "pull_request" else head
    history.refs({"HEAD": stood})
    if main != "absent":
        at = moved if main == "left" else stood
        history.refs({"refs/remotes/origin/main": at})
    history.track(head)
    return f"{base}..{head}"


@given(
    change(),
    st.sampled_from([None, "pull_request", "push", "merge_group"]),
    st.sampled_from(["left", "left", "left", "absent", "head"]),
)
@example(ONE, None, "left")
@example(ONE, "pull_request", "left")
def test_more_than_one_decision_is_red(
    drawn: Change, event: str | None, main: str
) -> None:
    """Counted by the file, each named as it is spelled."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        revisions = planted(history, drawn, event, main)
        environ = {} if event is None else {"GITHUB_EVENT_NAME": event}
        with histories.standing(history.root, environ):
            names = vex_one_per_merge.changed(revisions)
            got = ended(TASK, lambda: vex_one_per_merge.main([]))
    assert names == drawn.changed
    skips = [
        (not drawn.decisions, "no VEX decisions tracked"),
        (event == "merge_group", "judged on the pull request: a merge group's"),
        (main == "absent", "no origin/main"),
        (main == "head", "nothing ahead of origin/main"),
    ]
    why = next((said for holds, said in skips if holds), None)
    if why is not None:
        assert (got.status, got.err) == (0, "")
        assert got.out.startswith(f"{TASK}: {why}")
        assert got.out.endswith(", skipped\n")
    elif len(names) > 1:
        listed = "".join(f"  {workflow_command.encodable(name)}\n" for name in names)
        head = f"{TASK}: {vex_one_per_merge.SENTENCE}:\n"
        assert got == (1, "", f"{head}{listed}")
    else:
        said = f"{len(names)} VEX decision(s) changed ahead of origin/main"
        assert got == (0, f"{TASK}: {said}\n", "")
