"""What the rows about licence texts plant and read (#3446).

A package's source is unpacked as files that each hold their own name,
so a row says what was carried by the names alone.
"""

import stat
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def unpacked(root: Path, *files: str) -> Path:
    """Unpack a package's source, each file holding its own name.

    Returns:
        The source's root.

    """
    root.mkdir(parents=True)
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"{name}\n")
    return root


def names(directory: Path) -> dict[str, str]:
    """Read every file under a directory.

    Returns:
        Each path to its text.

    """
    return {path: text.decode() for path, (text, _) in held(directory).items()}


def held(stage: Path) -> dict[str, tuple[bytes, int]]:
    """Read every file of a stage.

    Returns:
        Each path to its bytes and its mode bits.

    """
    return {
        str(p.relative_to(stage)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
        for p in stage.rglob("*")
        if p.is_file()
    }
