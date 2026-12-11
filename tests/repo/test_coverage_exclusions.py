"""The canon holds its own rule: lint:coverage-exclusions on its tree (#1522).

The lint's rows are tests/unit/test_coverage_exclusions.py's.
"""

from typing import TYPE_CHECKING

from belt import coverage_exclusions as ce
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest


def test_the_canon_carries_no_coverage_exclusion(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every tracked source file in this repository is clean.

    The row that fails before #1522: seven `_SPEC is None` guards
    carried a coverage pragma.
    """
    monkeypatch.chdir(repo_support.CANON)
    status = ce.main([])
    assert (status, capfd.readouterr().err) == (0, "")
