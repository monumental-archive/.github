"""tests/support/outcome.py: a call that answers, refuses or raises (#3718)."""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from tests.support.outcome import outcome, words

if TYPE_CHECKING:
    from collections.abc import Callable


def raising(error: Exception) -> Callable[[], int]:
    """Make a call that ends in this error.

    Returns:
        The call.

    """

    def call() -> int:
        raise error

    return call


@pytest.mark.parametrize("answer", ["x", None, 0])
def test_an_answer_is_given_as_it_is(answer: object) -> None:
    """One that is false too; and a call that answers has no words."""
    assert outcome(lambda: answer) is answer
    assert words(lambda: answer) == []


@pytest.mark.parametrize("kind", [findings.RefusedError, decoded.UndecodableError])
def test_a_refusal_is_given_as_the_value(kind: type[findings.RefusedError]) -> None:
    """The very one raised, whichever kind of one it is."""
    refusal = kind("one", subject="a.md")
    assert outcome(raising(refusal)) is refusal
    assert words(raising(refusal)) == ["one"]


def test_each_refusal_of_a_group_has_its_words() -> None:
    """In the order raised, a nested group's in its place."""
    inner = ExceptionGroup("inner", [findings.RefusedError("two")])
    several = ExceptionGroup("red", [findings.RefusedError("one"), inner])
    assert words(raising(several)) == ["one", "two"]


def test_a_group_is_no_one_refusal() -> None:
    """`outcome` gives one refusal, so a group leaves it."""
    with pytest.RaisesGroup(findings.RefusedError):
        outcome(raising(ExceptionGroup("red", [findings.RefusedError("one")])))


@pytest.mark.parametrize("ask", [outcome, words])
def test_any_other_error_leaves_the_call(ask: Callable[[object], object]) -> None:
    """A traceback in the property, and never an answer."""
    with pytest.raises(KeyError):
        ask(raising(KeyError("x")))


def test_an_error_beside_a_refusal_leaves_the_call() -> None:
    """The refusals of a mixed group hide nothing."""
    mixed = ExceptionGroup("mixed", [findings.RefusedError("one"), KeyError("x")])
    with pytest.RaisesGroup(KeyError):
        words(raising(mixed))
