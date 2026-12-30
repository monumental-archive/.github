"""Release tarballs a test packs in memory (#3656).

One packer for a row or a property that hands `belt.archives` an
archive: files by name and bytes, then symlinks by name and target. A
shared library is executable, as the extension build ships it.
"""

import io
import tarfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


def packed(files: Mapping[str, bytes], links: Mapping[str, str] | None = None) -> bytes:
    """Pack files, then symlinks, into a gzipped tar archive.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".so") else 0o644
            tar.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    return buffer.getvalue()
