"""The org's one clippy ladder, read in process (#813, #1995).

The rows read belt/clippy_ladder.py's real list, so a name dropped
from it, or a pgrx-only list reintroduced beside it, goes red here.
"""

import itertools

from belt import clippy_ladder

# The count docs/tooling-verdicts.md names and every task prints.
THIRTEEN = 13
HEAD = [
    "-D",
    "warnings",
    "-D",
    "clippy::all",
    "-D",
    "clippy::pedantic",
    "-D",
    "clippy::nursery",
    "-D",
    "clippy::cargo",
    "-D",
    "clippy::restriction",
    "-A",
    "clippy::blanket_clippy_restriction_lints",
    "-A",
    "clippy::multiple_crate_versions",
]


def allowed() -> list[str]:
    """Read the lints the ladder allows.

    Returns:
        The word after each `-A`.

    """
    words = clippy_ladder.flags()
    return [b for a, b in itertools.pairwise(words) if a == "-A"]


def test_the_ladder_opens_with_every_group_denied() -> None:
    """Warnings and the six groups denied, then the two non-contradictions."""
    assert clippy_ladder.flags()[: len(HEAD)] == HEAD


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


def test_the_count_is_thirteen() -> None:
    """Thirteen named contradictions, the count every task prints."""
    assert len(clippy_ladder.CONTRADICTIONS) == THIRTEEN
