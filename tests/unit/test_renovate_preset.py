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

import re

import pytest

# What RE2 refuses that Python accepts: lookahead and lookbehind, atomic
# groups, numbered and named backreferences.
NOT_RE2 = re.compile(r"\(\?<?[=!]|\(\?>|\\[1-9]|\\k<|\(\?P=")

# A named group's opening as the preset writes it, `(?<name>`: rewritten
# to Python's `(?P<name>`, the whole of the difference for these patterns.
JS_GROUP = re.compile(r"\(\?<(?=[A-Za-z_])")


def compiled(pattern: str) -> re.Pattern[str]:
    """Translate one matchString's named groups and compile it.

    Returns:
        The pattern, as Python's `re` reads it.

    Raises:
        AssertionError: when the pattern uses what RE2 lacks.

    """
    found = NOT_RE2.search(pattern)
    if found:
        raise AssertionError(
            f"not RE2, Renovate cannot run it: {found.group(0)!r} in {pattern!r}"
        )
    return re.compile(JS_GROUP.sub("(?P<", pattern))


def test_not_re2_is_refused() -> None:
    """The RE2 guard itself reds on a lookbehind, by name."""
    with pytest.raises(AssertionError, match=r"not RE2.*\(\?<="):
        compiled('(?<=,)\\s*"(?<currentValue>[0-9.]+)"')
