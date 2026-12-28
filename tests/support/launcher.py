"""launcher's helpers, shared by both suites (#2706).

tests/unit/test_launcher.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support. `launched` reads
the launch line back: the one pattern every row that names a text's belt
commands reads them by (#2706).
"""

import re

# The launch line (#2743): `-I`, the tree (quoted, or a word that is no
# option), or the task that starts it, `mise run belt --` (#3459); then
# the command, a module's name with dashes.
LAUNCH = re.compile(
    r'(?:-I\s+(?:"[^"]*"|[^\s"-]\S*)|\bmise\s+run\s+belt\s+--)'
    r"\s+([a-z][a-z0-9]*(?:-[a-z0-9]+)*)\b"
)

USAGE = "usage: belt [-h] command\n"
# The status a planted refusal carries: neither 1 nor 0.
REFUSED_STATUS = 3
TYPES_REFUSED = (
    "usage: belt python-types [-h]\n"
    "belt python-types: error: unrecognized arguments: --no-such-flag\n"
)


def launched(text: str) -> list[str]:
    """Name every belt command a text starts, by the launch line (#2706).

    The line is `python -I <tree> <command>` (#2743), or the task that
    starts it, `mise run belt -- <command>` (#3459). The tree may be spelled any way: a variable, `.`, a path, quoted.
    This is the one reader of it; every other names its commands
    through here.

    Returns:
        The commands, in text order.

    """
    return [found.group(1) for found in LAUNCH.finditer(text)]
