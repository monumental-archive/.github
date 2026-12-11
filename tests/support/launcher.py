"""launcher's helpers, shared by both suites (#2706).

tests/unit/test_launcher.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

USAGE = "usage: belt [-h] command\n"
# The status a planted refusal carries: neither 1 nor 0.
REFUSED_STATUS = 3
TYPES_REFUSED = (
    "usage: belt python-types [-h]\n"
    "belt python-types: error: unrecognized arguments: --no-such-flag\n"
)
