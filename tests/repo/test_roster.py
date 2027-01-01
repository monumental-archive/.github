"""belt/roster.py on the canon's own roster (#680).

The comparison itself is tests/unit/test_roster.py's, on planted trees.
This row reads the canon's tree: its slsa/policy.json names a
population.
"""

import contextlib
from typing import TYPE_CHECKING

from belt import roster
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest


def test_the_canon_s_policy_names_a_population(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is a member of the roster its own policy holds."""
    with contextlib.chdir(repo_support.CANON):
        assert ".github" in roster.members()
    assert capfd.readouterr() == ("", "")
