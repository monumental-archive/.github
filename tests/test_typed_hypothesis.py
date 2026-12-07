"""The typed `given` is Hypothesis's at run time (#1604).

Each row plants a property file that takes `given` from
belt/testing/typed_hypothesis.py and runs it with pytester in this
process. The type each form gets is test_python_types.py's to hold;
these rows hold that the decorator still makes the test Hypothesis
would, on a module function and on a test class's method.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


def test_a_function_property_runs_its_examples(pytester: pytest.Pytester) -> None:
    """Two strategies over a module function: each example reaches it."""
    pytester.makepyfile(
        test_function="""
        from hypothesis import settings, strategies as st
        from belt.testing.typed_hypothesis import given

        SEEN = []


        @settings(max_examples=5, database=None)
        @given(st.integers(), st.text())
        def test_pairs(n, s):
            SEEN.append((type(n), type(s)))


        def test_last():
            assert SEEN
            assert set(SEEN) == {(int, str)}
        """
    )
    result = pytester.runpytest_inprocess("-p", "no:randomly")
    result.assert_outcomes(passed=2)


def test_a_method_property_takes_self_then_its_example(
    pytester: pytest.Pytester,
) -> None:
    """One strategy over a test class's method: `self` first, then the value."""
    pytester.makepyfile(
        test_method="""
        from hypothesis import settings, strategies as st
        from belt.testing.typed_hypothesis import given


        class TestHeld:
            @settings(max_examples=5, database=None)
            @given(st.just(7))
            def test_seven(self, n):
                assert isinstance(self, TestHeld)
                assert n == 7
        """
    )
    pytester.runpytest_inprocess("-p", "no:randomly").assert_outcomes(passed=1)
