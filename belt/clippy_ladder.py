"""The org's clippy ladder, held once for every task that sets it (#813).

lint:rust, fix:rust (belt/rust_lint.py) and lint:pg-clippy
(belt/pg_clippy.py) lint at exactly this level. A second copy of a
ten-name list is the drift #752 recorded: the list said ten, the prose
above it said nine, and `docs/best-practices.md` answered
`warnings_strict` with nine. One list, every caller, no way for them
to disagree.

THE LADDER IS STATED AS GROUPS MINUS NAMED EXCLUSIONS, never as a list
of lints to enable. Both forms measured identically at standup
(97 findings on release-lab) and they fail in opposite directions: an
enable list is fail-OPEN, so a restriction group that grows leaves
enforcement quietly behind; the exclusion form is fail-CLOSED, so a new
lint arrives already enforced and a renamed exclusion stops applying
and goes red where someone reads it.

A LINT LEAVES BY NAME, ON EVIDENCE (#3215): its own page gives a
purpose the org's code does not have, or its remedy changes nothing or
changes behaviour, and the org's sites show it. A pair of lints that
refuse each other's remedy is one kind of evidence. A category
("style", "opinionated") never is. `docs/tooling-verdicts.md` carries
the evidence for each name.

NURSERY IS ON AS A GROUP, AS A STABLE ONE IS (#2943). It is clippy's
unstable group, and a lint a Rust bump adds to it arrives on, so the
bump's pull request is where it is read: red where the code meets it,
and then the code is fixed or the lint joins `EXCLUSIONS`, on evidence.
A remedy there can change what a program does or costs, so none is
applied unread.

The three allows that are not exclusions are in `GROUPS` with their own
reasons, because they are properties of how the org runs clippy rather
than verdicts on a lint. `allowed` names both kinds, and
belt/rust_suppressions.py refuses an expectation of any of them.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import itertools

# THE LINTS THAT ARE OFF, whichever group holds them. One more is one
# line, and every count a task prints follows it, which is the point of
# the list being here rather than spelled in prose. A lint a bump
# adds joins the day it is decided, whatever Rust each repository is on
# (`unknown_lints` below). `docs/tooling-verdicts.md` gives the evidence
# for each.
EXCLUSIONS = (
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
    "pattern_type_mismatch",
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
    "redundant_pub_crate",
)

# `-D warnings` also denies rustc's own warn-by-default lints, which is
# the point: it is what makes the org answer `warnings_strict`
# truthfully. It rides clippy's `--` rather than RUSTFLAGS, which the
# clippy book's CI page suggests, because `--` args reach only workspace
# members through RUSTC_WORKSPACE_WRAPPER; RUSTFLAGS would apply to
# every dependency and invalidate the whole build cache.
#
# unknown_lints is rustc's own. The ladder is one list for toolchains of
# different ages, and under `-D warnings` a name one of them does not
# know is an error (E0602), so an exclusion could not be named until
# every repository's pin had the lint (#3236). rustc reads the words in
# order, so the allow stands before the first exclusion, and after the
# groups: a group clippy does not have is still an error. A name clippy
# renamed or removed is another lint's, and is still red.
#
# blanket_clippy_restriction_lints fires because we enable the group on
# purpose; allowed with that as its reason. multiple_crate_versions is
# allowed because the duplicate policy is stated once, in
# mise/deny-org.toml at `multiple-versions = "deny"`, with its exceptions
# in the repo's deny.toml: this list is org-wide, so an exception here
# would exempt every repo (docs/dependency-track.md).
GROUPS = (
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
)


def flags() -> list[str]:
    """Spell the ladder as the words that ride clippy's `--`.

    Returns:
        The groups, then an `-A` for each named exclusion.

    """
    excluded = [word for name in EXCLUSIONS for word in ("-A", f"clippy::{name}")]
    return [*GROUPS, *excluded]


def allowed() -> frozenset[str]:
    """Name the lints the ladder does not hold.

    Read from the flags themselves, so no name the command allows is
    missing here.

    Returns:
        The lint after each `-A`, as an attribute spells it.

    """
    return frozenset(lint for flag, lint in itertools.pairwise(flags()) if flag == "-A")


def described() -> str:
    """Say what the ladder holds, for the line a clean task prints.

    Returns:
        The groups, with the count of named exclusions.

    """
    return (
        "every group, restriction and nursery included,"
        f" minus {len(EXCLUSIONS)} named exclusions"
    )
