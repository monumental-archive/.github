"""The root conftest registers the shared helpers' asserts (#2706).

The helpers in tests/support assert as the rows they came from did,
and pytest rewrites a module's asserts only for a test module, a
conftest or a package registered before its first import. The row
plants the canon's own conftest and support package, linked, with the
package they import (`belt`), beside a helper that asserts, and runs
pytest on them in a process of its own: the failing helper assert
shows the values it compared.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

    from tests.repo import support as repo_support

# A helper a suite shares, and the row that calls it with a wrong value.
HELPER = '''"""A planted helper."""


def checked(status: int) -> None:
    """Hold a status to two."""
    assert status == 2
'''
CALLER = '''"""A planted row."""

from tests.support import helper


def test_checked() -> None:
    """One is not two."""
    helper.checked(1)
'''


def test_a_failing_helper_assert_shows_its_values(
    pytester: pytest.Pytester, plant: repo_support.Plant
) -> None:
    """The registered package's assert is rewritten: `1 == 2` is shown."""
    plant(
        pytester.path,
        [
            "belt",
            "tests/__init__.py",
            "tests/conftest.py",
            "tests/support/__init__.py",
            "tests/support/sessions.py",
            "tests/support/shared.py",
        ],
        {"tests/support/helper.py": HELPER, "tests/test_caller.py": CALLER},
    )
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "tests")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["E       assert 1 == 2"])
