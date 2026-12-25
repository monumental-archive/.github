"""The org's one clippy ladder, read in process (#813, #1995).

The rows read belt/clippy_ladder.py's real list, so a name dropped
from it, or a pgrx-only list reintroduced beside it, goes red here.
"""

import itertools

import pytest

from belt import clippy_ladder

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
    "-D",
    "clippy::nursery",
    "-A",
    "unknown_lints",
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
    """Warnings and the five groups denied, then the three other allows."""
    assert clippy_ladder.flags()[: len(HEAD)] == HEAD


def test_nursery_is_denied_whole_and_no_lint_by_name() -> None:
    """`clippy::nursery` is denied as a group, and only groups are (#2943)."""
    assert after("-D") == [
        "warnings",
        "clippy::all",
        "clippy::pedantic",
        "clippy::cargo",
        "clippy::restriction",
        "clippy::nursery",
    ]


# rustc reads the words in order: an allow of `unknown_lints` after a
# name the toolchain does not know leaves that name an error (#3236). So
# it follows every group, and precedes every exclusion.
def test_an_unknown_name_is_allowed_for_the_exclusions_alone() -> None:
    """`-A unknown_lints` after the last `-D`, before any other `-A`."""
    words = clippy_ladder.flags()
    after_the_groups = words.index(after("-D")[-1]) + 1
    assert words[after_the_groups:][:2] == ["-A", "unknown_lints"]
    assert allowed()[0] == "unknown_lints"


def test_the_ladder_says_what_it_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The clean line's words, the count the exclusion list's."""
    monkeypatch.setattr(clippy_ladder, "EXCLUSIONS", ("a", "b"))
    assert clippy_ladder.described() == (
        "every group, restriction and nursery included, minus 2 named exclusions"
    )


def test_each_exclusion_is_allowed_in_order() -> None:
    """After the three allows, one `-A clippy::<name>` per exclusion."""
    named = [f"clippy::{name}" for name in clippy_ladder.EXCLUSIONS]
    assert allowed()[3:] == named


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


# clippy's lint refuses `pub(crate)` in a private module and rustc's
# refuses `pub` there, so with both on an item a sibling module uses has
# no accepted form (#3253).
def test_an_item_of_a_private_module_has_an_accepted_form() -> None:
    """`redundant_pub_crate` is off and `unreachable_pub` is left alone."""
    assert "clippy::redundant_pub_crate" in allowed()
    assert "unreachable_pub" not in allowed()


# Each is for a kind of program the org does not write, or asks for a
# spelling that changes nothing or changes the result (#3215).
@pytest.mark.parametrize(
    "lint",
    [
        "integer_division_remainder_used",
        "float_arithmetic",
        "missing_trait_methods",
        "missing_inline_in_public_items",
        "modulo_arithmetic",
        "integer_division",
        "non_ascii_literal",
        "else_if_without_else",
        "min_ident_chars",
        "cognitive_complexity",
        "pub_use",
    ],
)
def test_a_lint_for_other_code_is_allowed_by_name(lint: str) -> None:
    """The ladder carries an `-A` for each of the eleven."""
    assert f"clippy::{lint}" in allowed()


def test_the_count_is_twenty_six() -> None:
    """Twenty-six named exclusions, the count every task prints."""
    assert len(clippy_ladder.EXCLUSIONS) == 26


def test_allowed_is_every_name_the_command_allows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The names after each `-A`, a group's allow included, and no denied one."""
    monkeypatch.setattr(
        clippy_ladder, "GROUPS", ("-D", "clippy::all", "-A", "clippy::a")
    )
    monkeypatch.setattr(clippy_ladder, "EXCLUSIONS", ("c", "d"))
    assert clippy_ladder.allowed() == {"clippy::a", "clippy::c", "clippy::d"}
