"""The canon's own deny.toml stub against `lint:deny`'s advisory rule (#1926).

A repository row: it reads the scaffold every repository copies, from
the canon's tree. The rule's own rows are tests/unit/'s.
"""

from belt import deny_advisories
from tests.repo import support as repo_support


def test_the_scaffold_is_green() -> None:
    """The stub every repository copies passes the rule it is held to."""
    scaffold = repo_support.CANON / "scaffold" / "deny.toml"
    assert deny_advisories.refusals(str(scaffold)) == []
