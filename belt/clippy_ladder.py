"""The org's clippy ladder, held once for every task that sets it (#813).

lint:rust, fix:rust (belt/rust_lint.py) and lint:pg-clippy
(belt/pg_clippy.py) lint at exactly this level. A second copy of a
ten-name list is the drift #752 recorded: the list said ten, the prose
above it said nine, and `docs/best-practices.md` answered
`warnings_strict` with nine. One list, every caller, no way for them
to disagree.

THE STABLE GROUPS ARE STATED AS GROUPS MINUS NAMED EXCLUSIONS, never as
a list of lints to enable. Both forms measured identically at standup
(97 findings on release-lab) and they fail in opposite directions: an
enable list is fail-OPEN, so a restriction group that grows leaves
enforcement quietly behind; the exclusion form is fail-CLOSED, so a new
lint arrives already enforced and a renamed exclusion stops applying
and goes red where someone reads it.

A RESTRICTION LINT LEAVES BY NAME, ON EVIDENCE (#3215): its own page
gives a purpose the org's code does not have, or its remedy changes
nothing or changes behaviour, and the org's sites show it. A pair of
lints that refuse each other's remedy is one kind of evidence. A
category ("style", "opinionated") never is. `docs/tooling-verdicts.md`
carries the evidence for each name.

NURSERY IS NAMED LINT BY LINT (#2931). It is clippy's unstable group,
and a remedy there can change what a program does or costs, so a lint a
Rust bump adds is off until its page is read and its remedy probed, as
a biome nursery rule is (#2813). A lint clippy promotes out of nursery
stays on through its new group.

The two allows that are not exclusions are in `GROUPS` with their own
reasons, because they are properties of how the org runs clippy rather
than verdicts on a lint. `allowed` names both kinds, and
belt/rust_suppressions.py refuses an expectation of any of them.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import itertools

# THE RESTRICTION LINTS THAT ARE OFF. One more is one line, and every
# count a task prints follows it, which is the point of the list being
# here rather than spelled in prose. `docs/tooling-verdicts.md` gives
# the evidence for each.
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
    "clippy::cargo",
    "-D",
    "clippy::restriction",
    "-A",
    "clippy::blanket_clippy_restriction_lints",
    "-A",
    "clippy::multiple_crate_versions",
)

# THE NURSERY LINTS THAT ARE ON: every one clippy has at Rust 1.100.1. A
# name a toolchain does not know is an error under `-D warnings`
# (E0602), so a lint a bump adds is named once every repository's pin
# has it.
NURSERY = (
    "as_ptr_cast_mut",
    "branches_sharing_code",
    "clear_with_drain",
    "coerce_container_to_any",
    "collection_is_never_read",
    "debug_assert_with_mut_call",
    "derive_partial_eq_without_eq",
    "doc_link_code",
    "empty_enums",
    "equatable_if_let",
    "fallible_impl_from",
    "future_not_send",
    "imprecise_flops",
    "iter_on_empty_collections",
    "iter_on_single_items",
    "iter_with_drain",
    "large_stack_frames",
    "literal_string_with_formatting_args",
    "missing_const_for_fn",
    "needless_collect",
    "needless_pass_by_ref_mut",
    "needless_type_cast",
    "non_send_fields_in_send_ty",
    "option_if_let_else",
    "or_fun_call",
    "path_buf_push_overwrite",
    "read_zero_byte_vec",
    "redundant_clone",
    "redundant_pub_crate",
    "search_is_some",
    "set_contains_or_insert",
    "significant_drop_in_scrutinee",
    "significant_drop_tightening",
    "single_option_map",
    "string_lit_as_bytes",
    "suboptimal_flops",
    "suspicious_operation_groupings",
    "too_long_first_doc_paragraph",
    "trailing_empty_array",
    "trait_duplication_in_bounds",
    "transmute_undefined_repr",
    "trivial_regex",
    "tuple_array_conversions",
    "type_repetition_in_bounds",
    "uninhabited_references",
    "unnecessary_struct_initialization",
    "unused_peekable",
    "unused_rounding",
    "use_self",
    "useless_let_if_seq",
    "volatile_composites",
    "while_float",
)


def flags() -> list[str]:
    """Spell the ladder as the words that ride clippy's `--`.

    Returns:
        The groups, a `-D` for each named nursery lint, then an `-A` for
        each named exclusion.

    """
    denied = [word for name in NURSERY for word in ("-D", f"clippy::{name}")]
    excluded = [word for name in EXCLUSIONS for word in ("-A", f"clippy::{name}")]
    return [*GROUPS, *denied, *excluded]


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
        The stable groups with the count of named exclusions, then the
        count of named nursery lints.

    """
    return (
        f"every stable group (restriction minus {len(EXCLUSIONS)} named"
        f" exclusions) and {len(NURSERY)} named nursery lints"
    )
