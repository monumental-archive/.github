"""The gate's cache key against the canon's own tree (#1406, #1414).

The repository row of tests/unit/test_gate_cache_key.py: the real
ci.yml pins one mise version.
"""

import re

from belt import gate_cache_key
from tests.repo import support as repo_support


def test_the_gate_pins_one_version() -> None:
    """The real ci.yml reads clean."""
    ci = repo_support.CANON / ".github" / "workflows" / "ci.yml"
    assert re.search(r"^\d{4}\.", gate_cache_key.mise_version(ci.read_text()))
