"""Run belt/archives.py, the belt's one way to unpack an archive (#2359).

Each row packs a small archive in memory and extracts it in this
process, from a path or from its bytes.
"""

import io
import stat
import tarfile
from typing import TYPE_CHECKING

import pytest

from belt import archives

if TYPE_CHECKING:
    from pathlib import Path

SETUID_MODE = 0o4755
PLAIN_MODE = 0o755


def packed(*members: tuple[tarfile.TarInfo, bytes]) -> bytes:
    """Pack members into a gzipped tar archive.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for info, payload in members:
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def regular(name: str, mode: int = 0o644) -> tarfile.TarInfo:
    """Describe a regular file member.

    Returns:
        The member.

    """
    info = tarfile.TarInfo(name)
    info.mode = mode
    return info


def symlink(name: str, target: str) -> tarfile.TarInfo:
    """Describe a symlink member.

    Returns:
        The member.

    """
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    return info


@pytest.mark.parametrize("from_path", [True, False], ids=["path", "bytes"])
def test_a_regular_file_is_extracted(tmp_path: Path, *, from_path: bool) -> None:
    """A plain member lands under the destination, from either source."""
    archive = packed((regular("pkgroot/lib/demo.so"), b"\x7fELF"))
    source = tmp_path / "a.tar.gz"
    source.write_bytes(archive)
    into = tmp_path / "into"
    archives.extract(source if from_path else archive, into)
    assert (into / "pkgroot" / "lib" / "demo.so").read_bytes() == b"\x7fELF"


def test_a_symlink_to_an_absolute_path_is_refused(tmp_path: Path) -> None:
    """A link out of the destination is refused, not followed."""
    archive = packed((symlink("pkgroot/escape", "/etc/passwd"), b""))
    refused = "'pkgroot/escape' is a link to an absolute path"
    with pytest.raises(tarfile.AbsoluteLinkError, match=refused):
        archives.extract(archive, tmp_path / "into")


def test_a_setuid_member_is_extracted_without_the_bit(tmp_path: Path) -> None:
    """The file arrives, its setuid bit dropped and the rest kept."""
    archive = packed((regular("bin/tool", SETUID_MODE), b"#!/bin/sh\n"))
    into = tmp_path / "into"
    archives.extract(archive, into)
    mode = (into / "bin" / "tool").stat().st_mode
    assert not mode & stat.S_ISUID
    assert stat.S_IMODE(mode) == PLAIN_MODE


def test_an_unreadable_archive_is_a_tar_error(tmp_path: Path) -> None:
    """Bytes that are no archive raise tarfile's own error."""
    with pytest.raises(tarfile.ReadError):
        archives.extract(b"not a tarball", tmp_path / "into")
