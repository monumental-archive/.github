"""Tests for `belt/commit_scopes.py`, the one reader of the declared scopes."""

from __future__ import annotations

import pytest

from belt import commit_scopes, findings


@pytest.mark.parametrize(
    ("listed", "scopes"),
    [
        ("", []),
        (" , ,", []),
        ("derive", ["derive"]),
        (" derive, ,emit-x ,2", ["derive", "emit-x", "2"]),
    ],
)
def test_a_list_is_its_tokens_trimmed_and_blanks_dropped(
    listed: str, scopes: list[str]
) -> None:
    """Each comma-separated token is one scope, in the order declared."""
    assert commit_scopes.declared(listed) == scopes


@pytest.mark.parametrize("token", ['emit"', "Emit", "-emit", "a]b", "a b"])
def test_a_token_that_is_not_a_scope_is_refused_by_name(token: str) -> None:
    """The refusal names the token and shows the form expected."""
    with pytest.raises(findings.RefusedError) as refusal:
        commit_scopes.declared(f"derive,{token}")
    assert str(refusal.value) == (
        f'ORG_COMMIT_SCOPES holds "{token}", which is not a scope'
    )
    assert refusal.value.detail == (
        'expected a comma-separated list of lowercase names, e.g. "derive,emit"',
    )
