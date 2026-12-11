"""gate_shard's helpers, shared by both suites (#2706).

tests/unit/test_gate_shard.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""


def legs(rows: list[dict[str, object]]) -> list[tuple[object, ...]]:
    """Read the plan's rows as (leg, task, shard, of).

    Returns:
        One tuple per runner.

    """
    return [(r["leg"], r["task"], r["shard"], r["of"]) for r in rows]
