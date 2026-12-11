"""The RE2 guard every preset pattern is compiled through (#1773).

Renovate compiles matchStrings with RE2; Python's `re` is not RE2. A
named group is `(?<name>…)` in the preset and `(?P<name>…)` to Python,
so `compiled` translates it by JS_GROUP and by nothing else. A
construct RE2 lacks — lookaround, atomic groups, backreferences — would
pass in Python and match nothing for Renovate, so `compiled` refuses a
pattern that carries one, by name. This row holds that refusal; the
rows that read default.json's patterns, ages and limits are
tests/repo/test_renovate_preset.py's.
"""

import pytest

from tests.support.renovate_preset import compiled


def test_not_re2_is_refused() -> None:
    """The RE2 guard itself reds on a lookbehind, by name."""
    with pytest.raises(AssertionError, match=r"not RE2.*\(\?<="):
        compiled('(?<=,)\\s*"(?<currentValue>[0-9.]+)"')
