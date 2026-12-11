"""audit_legs's helpers, shared by both suites (#2706).

tests/unit/test_audit_legs.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from belt import audit_legs

# Workflow stem to job id to its row, as `load_table` reads the table.
Table = dict[str, dict[str, audit_legs.Row]]


def applies(out: str) -> dict[str, bool]:
    """Read what the helper wrote, as $GITHUB_OUTPUT would read it.

    Returns:
        Job id to whether it applies.

    """
    pairs = [line.split("=", 1) for line in out.splitlines()]
    return {job: value == "true" for job, value in pairs}
