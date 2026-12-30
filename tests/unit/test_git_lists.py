"""tests/support/git_lists.py answers as git does (#3704).

Each row asks belt/tracked.py one question twice in a planted tree, of the
real git and of the stand-in told what the tree holds, and holds the two
answers alike.
"""

from typing import TYPE_CHECKING

import pytest

from belt import tracked
from tests.support import git_lists, trees
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable

NAMES = ["a.md", "b c.md", "d/[a].md", "é.md"]
QUESTIONS: dict[str, Callable[[], object]] = {
    "names": lambda: tracked.tracked("*.md"),
    "files": lambda: tracked.files("*.md"),
    "modes": lambda: tracked.modes("*.md"),
    "one name": lambda: tracked.has("d/[a].md"),
    "a pattern": lambda: tracked.has("*.md"),
    "no such name": lambda: tracked.has("z.md"),
}


@pytest.mark.parametrize("question", sorted(QUESTIONS))
def test_each_listing_is_gits(question: str) -> None:
    """Every form belt/tracked.py asks for it in."""
    with trees.standing(dict.fromkeys(NAMES, "")):
        real = QUESTIONS[question]()

        def answer(call: Call) -> Answer:
            return git_lists.listed(call, NAMES)

        with answering(answer):
            assert QUESTIONS[question]() == real


@pytest.mark.parametrize("held", [True, False])
def test_a_name_is_held_or_not(*, held: bool) -> None:
    """Whatever the name is."""
    with answering(lambda call: git_lists.holds(call, tracked=held)):
        assert tracked.has("a.md") is held


def test_a_git_that_fails_is_the_one_error() -> None:
    """None is neither yes nor no."""
    with (
        answering(lambda call: git_lists.holds(call, tracked=None)),
        pytest.raises(tracked.GitUnanswerableError, match=r"\(exit 128\): fatal: no$"),
    ):
        tracked.has("a.md")
