"""shard_times's helpers, shared by both suites (#2706).

tests/unit/test_shard_times.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from pathlib import Path

RECORDED = Path(__file__).resolve().parents[1] / "testdata" / "shard-times"


def recorded(name: str) -> bytes:
    """Read one recorded report.

    Returns:
        Its bytes.

    """
    return (RECORDED / name).read_bytes()
