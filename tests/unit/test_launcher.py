"""The launcher's `ended` on several refusals, and its launch-line reader (#2706).

`ended`: a group of refusals writes each in the order raised and ends
with the highest status, nested or not; a single refusal and a clean
call end as they did. `launched`: the belt commands a text starts, the
tree spelled as a variable, as `.` or as a quoted path with a space,
and nothing for a text that starts none. The launcher's other rows are
tests/test_launcher.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable


def refusals(*statuses: int) -> list[findings.RefusedError]:
    """Make one refusal per status, its words naming it.

    Returns:
        The refusals, in order.

    """
    return [findings.RefusedError(f"refusal {s}", status=s) for s in statuses]


def test_a_group_writes_each_in_order_and_ends_with_the_highest(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Statuses 2 then 1: both written, in the order raised, and 2."""

    def body() -> int:
        raise ExceptionGroup("two", refusals(2, 1))

    as_task("lint:x")
    status = launcher.ended(body)
    assert (status, capfd.readouterr()) == (
        2,
        ("", "lint:x: refusal 2\nlint:x: refusal 1\n"),
    )


def test_a_nested_group_is_written_in_place(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """A group inside a group: every refusal, in the order raised."""
    as_task("lint:x")
    first, second, third = refusals(1, 3, 2)

    def body() -> int:
        raise ExceptionGroup("outer", [first, ExceptionGroup("inner", [second]), third])

    status = launcher.ended(body)
    assert (status, capfd.readouterr()) == (
        3,
        ("", "lint:x: refusal 1\nlint:x: refusal 3\nlint:x: refusal 2\n"),
    )


def test_a_single_refusal_ends_as_before(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Its one finding and its own status."""
    as_task("lint:x")
    [refused] = refusals(3)

    def body() -> int:
        raise refused

    status = launcher.ended(body)
    assert (status, capfd.readouterr()) == (3, ("", "lint:x: refusal 3\n"))


def test_a_clean_call_ends_as_before(capfd: pytest.CaptureFixture[str]) -> None:
    """Nothing written, its own status."""
    assert (launcher.ended(lambda: 0), capfd.readouterr()) == (0, ("", ""))


def test_any_other_error_in_a_group_keeps_its_traceback(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal is written; what is not one is raised on."""
    as_task("lint:x")
    [refused] = refusals(1)
    other = KeyError("k")

    def body() -> int:
        raise ExceptionGroup("mixed", [refused, other])

    with pytest.RaisesGroup(KeyError):
        launcher.ended(body)
    assert capfd.readouterr() == ("", "lint:x: refusal 1\n")


@pytest.mark.parametrize(
    ("text", "commands"),
    [
        pytest.param(
            '"$ORG_PYTHON" -I "${ORG_CANON_DIR:?}" sql-lint lint',
            ["sql-lint"],
            id="the tree a variable",
        ),
        pytest.param(
            '"${ORG_PYTHON}" -I . verdict --report r.json', ["verdict"], id="."
        ),
        pytest.param(
            'python3 -I "/a tree/c" gate-shard plan',
            ["gate-shard"],
            id="a quoted path with a space",
        ),
        pytest.param(
            '-I "$T" selections sql\n-I "$T" sql-lint lint\n',
            ["selections", "sql-lint"],
            id="in text order",
        ),
        pytest.param("mise run lint:sql; python3 -I -c 'print(1)'", [], id="none"),
    ],
)
def test_launched_names_the_commands_a_text_starts(
    text: str, commands: list[str]
) -> None:
    """`-I`, the tree however spelled, the command; an option is no tree."""
    assert launcher.launched(text) == commands
