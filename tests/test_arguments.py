"""Table tests for belt/arguments.py, the argparse types the belt shares.

`repository` reads OWNER/REPO split at its first slash: a name with
both halves is returned as given, and one with either half empty (a
leading slash leaves the owner empty), or no slash, is argparse's
usage error naming it.
"""

import argparse

import pytest

from belt import arguments


def test_a_repository_with_both_halves_is_read_as_given() -> None:
    """OWNER/REPO comes back unchanged."""
    assert arguments.repository("org/repo") == "org/repo"


@pytest.mark.parametrize("text", ["org", "org/", "/repo", "/org/repo", ""])
def test_a_repository_missing_a_half_is_refused(text: str) -> None:
    """An empty owner or repository, or no slash, is named."""
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        arguments.repository(text)
    assert str(refused.value) == f"{text!r} is not OWNER/REPO"
