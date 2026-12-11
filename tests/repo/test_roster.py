"""belt/roster.py on the canon's own roster (#680).

The comparison itself is tests/unit/test_roster.py's, on planted trees.
This row reads the canon's tree: the default roster is its
slsa/assert-policy.json, and it names a population.
"""

from typing import TYPE_CHECKING

from belt import roster
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest


def test_the_canon_roster_is_the_default(capfd: pytest.CaptureFixture[str]) -> None:
    """Unnamed, the roster is the canon's slsa/assert-policy.json."""
    assert roster.ROSTER == "slsa/assert-policy.json"
    names = roster.members(repo_support.CANON)
    assert names
    assert capfd.readouterr() == ("", "")
