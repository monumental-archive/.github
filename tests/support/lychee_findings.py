"""lychee_findings's helpers, shared by both suites (#2706).

tests/unit/test_lychee_findings.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

from typing import TYPE_CHECKING

from belt import decoded

if TYPE_CHECKING:
    from pathlib import Path


TASK = "audit:links"
NOT_FOUND = "File not found. Check if file exists and path is correct"


def records(file: Path) -> list[dict[str, object]]:
    """Read every record appended to a findings file.

    Returns:
        The records, in order; none when the file was not written.

    """
    if not file.exists():
        return []
    return [
        decoded.as_object(decoded.load_json(line), "a record")
        for line in file.read_bytes().splitlines()
    ]
