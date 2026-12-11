"""renovate_preset's helpers, shared by both suites (#2706).

tests/unit/test_renovate_preset.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import re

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
