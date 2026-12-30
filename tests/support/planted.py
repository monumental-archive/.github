"""A directory's files written and read whole, for a property (#3664).

A property's example is a tree it drew: `plant` writes it under a
directory, and `held` reads one back, so a row compares two trees as two
dicts, each path to its bytes.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def plant(directory: Path, files: Mapping[str, bytes]) -> None:
    """Write files under a directory, each at its path below it."""
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def held(directory: Path) -> dict[str, bytes]:
    """Read every file under a directory.

    Returns:
        Each path below it to its bytes; none where it is absent.

    """
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }
