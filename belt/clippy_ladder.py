"""The org's clippy ladder, held once for every task that sets it (#813).

lint:rust, fix:rust (belt/rust_lint.py) and lint:pg-clippy
(belt/pg_clippy.py) lint at exactly this level. A second copy of a
ten-name list is the drift #752 recorded: the list said ten, the prose
above it said nine, and `docs/best-practices.md` answered
`warnings_strict` with nine. One list, every caller, no way for them
to disagree.

LEVELS ARE STATED AS GROUPS MINUS NAMED EXCLUSIONS, never as a list of
lints to enable. Both forms measured identically at standup (97
findings on release-lab) and they fail in opposite directions: an
enable list is fail-OPEN, so a restriction group that grows leaves
enforcement quietly behind; the exclusion form is fail-CLOSED, so a new
lint arrives already enforced and a renamed exclusion stops applying
and goes red where someone reads it. `docs/tooling-verdicts.md` carries
the reasoning for each name.

The two allows that are NOT contradictions are in `GROUPS` with their
own reasons, because they are properties of how the org runs clippy
rather than pairs of lints that contradict each other.

Imported, never run; stdlib only.
"""

from __future__ import annotations

# THE NAMED CONTRADICTIONS. One more is one line, and every count a task
# prints follows it, which is the point of the list being here rather
# than spelled in prose. `docs/tooling-verdicts.md` is the counted
# source and says why each one is mechanical rather than taste.
CONTRADICTIONS = (
    "implicit_return",
    "question_mark_used",
    "self_named_module_files",
    "pub_with_shorthand",
    "semicolon_outside_block",
    "separated_literal_suffix",
    "big_endian_bytes",
    "little_endian_bytes",
    "arbitrary_source_item_ordering",
    "inline_asm_x86_intel_syntax",
    "unneeded_field_pattern",
    "single_call_fn",
    "tests_outside_test_module",
)

# `-D warnings` also denies rustc's own warn-by-default lints, which is
# the point: it is what makes the org answer `warnings_strict`
# truthfully. It rides clippy's `--` rather than RUSTFLAGS, which the
# clippy book's CI page suggests, because `--` args reach only workspace
# members through RUSTC_WORKSPACE_WRAPPER; RUSTFLAGS would apply to
# every dependency and invalidate the whole build cache.
#
# blanket_clippy_restriction_lints fires because we enable the group on
# purpose; allowed with that as its reason. multiple_crate_versions is
# allowed because the duplicate policy is stated once, in the repo's
# deny.toml at `multiple-versions = "deny"`: this list is org-wide, so
# an exception here would exempt every repo (docs/dependency-track.md).
GROUPS = (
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
)


def flags() -> list[str]:
    """Spell the ladder as the words that ride clippy's `--`.

    Returns:
        The groups, then an `-A` for each named contradiction.

    """
    allowed = [word for name in CONTRADICTIONS for word in ("-A", f"clippy::{name}")]
    return [*GROUPS, *allowed]
