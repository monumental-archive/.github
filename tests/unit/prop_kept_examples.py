"""belt/kept_examples.py, on listings nobody wrote down (#3808).

What comes from outside is GitHub's answer: gh's status, the pages and
each artifact in them, and the default branch's name.

- The run named is the newest of those an unexpired artifact of the
  branch's own runs names, however the listing is cut and ordered; none
  only where there is none.
- Any answer of gh's ends the command in a run, in none, said, or in a
  refusal that writes no output.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import kept_examples
from tests.support import prop_gh
from tests.support.answering import Answer, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

BRANCH = st.sampled_from(["main", "trunk", "a/lane"])
OURS, FORK = 1, 2


class Kept(NamedTuple):
    """One artifact: what decides whether it may be read, and by which run."""

    expired: bool
    made: str
    run: int
    # The branch the run was on, None for one GitHub names none for.
    branch: str | None
    # The repository that branch is in.
    head: int

    def listed(self) -> dict[str, object]:
        """Lay it out as GitHub lists it.

        Returns:
            The entry.

        """
        return {
            "expired": self.expired,
            "created_at": self.made,
            "workflow_run": {
                "id": self.run,
                "head_branch": self.branch,
                "repository_id": OURS,
                "head_repository_id": self.head,
            },
        }


KEPT = st.builds(
    Kept,
    st.booleans(),
    st.datetimes().map(lambda at: f"{at.replace(microsecond=0).isoformat()}Z"),
    st.integers(1, 9),
    BRANCH | st.none(),
    st.sampled_from([OURS, OURS, FORK]),
)


@given(st.lists(st.lists(KEPT, max_size=4), max_size=3), BRANCH)
def test_the_run_named_is_the_newest_that_may_be_read(
    cut: list[list[Kept]], branch: str
) -> None:
    """No artifact left out is newer than it, and none is left out for none."""
    may = [
        one
        for page in cut
        for one in page
        if (one.expired, one.branch, one.head) == (False, branch, OURS)
    ]
    pages = [{"artifacts": [one.listed() for one in page]} for page in cut]
    named = kept_examples.newest(pages, branch)
    newest = {one.run for one in may if all(one.made >= other.made for other in may)}
    assert named in newest if may else named is None


PAGE: st.SearchStrategy[object] = st.fixed_dictionaries({
    "artifacts": st.lists(KEPT.map(Kept.listed) | JSON, max_size=3) | JSON
})


@given(prop_gh.answers(prop_gh.single(st.lists(PAGE, max_size=2) | JSON)), BRANCH)
@example(Answer(out=b"[]"), "main")
def test_any_answer_is_a_run_none_or_a_refusal(answer: Answer, branch: str) -> None:
    """The output is written once the listing was read, and only then."""
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch, "output")
        output.write_text("")
        stated = {
            "DEFAULT_BRANCH": branch,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": "acme/repo",
        }
        with answering(lambda _: answer, **stated):
            done = ended("kept-examples", lambda: kept_examples.main([]))
        written = read_back(output.read_text())
    if done.status:
        assert (done.out, written) == ("", [])
        assert "kept-examples: " in done.err
        return
    assert not answer.status
    [(name, run)] = written
    assert name == "run"
    assert ("starts from nothing" in done.out) is (not run)
