"""The org's one clippy ladder, read in process (#813, #1995).

The rows read belt/clippy_ladder.py's real list, so a name dropped
from it, or a pgrx-only list reintroduced beside it, goes red here.
"""

import itertools
from typing import TYPE_CHECKING

from belt import clippy_ladder

if TYPE_CHECKING:
    import pytest

HEAD = [
    "-D",
    "warnings",
    "-D",
    "clippy::all",
    "-D",
    "clippy::pedantic",
    "-D",
    "clippy::cargo",
    "-D",
    "clippy::restriction",
    "-A",
    "clippy::blanket_clippy_restriction_lints",
    "-A",
    "clippy::multiple_crate_versions",
]


def after(flag: str) -> list[str]:
    """Read the names the ladder gives one flag.

    Returns:
        The word after each `flag`.

    """
    return [b for a, b in itertools.pairwise(clippy_ladder.flags()) if a == flag]


def allowed() -> list[str]:
    """Read the lints the ladder allows.

    Returns:
        The word after each `-A`.

    """
    return after("-A")


def test_the_ladder_opens_with_every_group_denied() -> None:
    """Warnings and the four stable groups denied, then the two other allows."""
    assert clippy_ladder.flags()[: len(HEAD)] == HEAD


def test_nursery_is_named_lint_by_lint() -> None:
    """No `clippy::nursery` group, and a `-D` for each named lint (#2931)."""
    assert "clippy::nursery" not in clippy_ladder.flags()
    named = [f"clippy::{name}" for name in clippy_ladder.NURSERY]
    assert after("-D")[5:] == named
    assert "clippy::suboptimal_flops" in named


def test_the_ladder_says_what_it_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The clean line's words, each count its own list's."""
    monkeypatch.setattr(clippy_ladder, "CONTRADICTIONS", ("a", "b"))
    monkeypatch.setattr(clippy_ladder, "NURSERY", ("c", "d", "e"))
    assert clippy_ladder.described() == (
        "every stable group (restriction minus 2 named contradictions)"
        " and 3 named nursery lints"
    )


def test_each_contradiction_is_allowed_in_order() -> None:
    """After the two allows, one `-A clippy::<name>` per contradiction."""
    named = [f"clippy::{name}" for name in clippy_ladder.CONTRADICTIONS]
    assert allowed()[2:] == named


# The ladder excludes single_call_fn and tests_outside_test_module
# (#1995). Both were suppressed at every site in every Rust repository:
# the first contradicts `too_many_lines` and cannot see a caller in
# another crate, a wasm host or a macro; the second demands a module
# that gates nothing in the `tests/` targets where it fires.
def test_the_ladder_allows_both_lints() -> None:
    """The ladder carries an `-A` for each of the two."""
    assert "clippy::single_call_fn" in allowed()
    assert "clippy::tests_outside_test_module" in allowed()


# Each of these two lints reports the other's remedy, so with both on a
# `match` that borrows from a reference has no accepted form (#3133).
def test_a_borrowing_match_has_an_accepted_form() -> None:
    """`pattern_type_mismatch` is off and `ref_patterns` stays on."""
    assert "clippy::pattern_type_mismatch" in allowed()
    assert "clippy::ref_patterns" not in allowed()


def test_the_count_is_fourteen() -> None:
    """Fourteen named contradictions, the count every task prints."""
    assert len(clippy_ladder.CONTRADICTIONS) == 14
