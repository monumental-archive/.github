"""Run belt/archives.py, the belt's one way to unpack an archive (#2359).

Each row packs a small archive in memory and extracts it in this
process, from a path or from its bytes.
"""

import bz2
import errno
import gzip
import io
import stat
import tarfile
from typing import TYPE_CHECKING

import pytest

from belt import archives, findings
from tests.support import machine

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SETUID_MODE = 0o4755
PLAIN_MODE = 0o755
# gzip's trailer (RFC 1952): the checksum, then the length, 4 bytes each.
TRAILER = 8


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


def directory(name: str, mode: int) -> tarfile.TarInfo:
    """Describe a directory member.

    Returns:
        The member.

    """
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    info.mode = mode
    return info


def hard_link(name: str, target: str) -> tarfile.TarInfo:
    """Describe a hard link member.

    Returns:
        The member.

    """
    info = tarfile.TarInfo(name)
    info.type = tarfile.LNKTYPE
    info.linkname = target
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
    with pytest.raises(findings.RefusedError, match=refused):
        archives.extract(archive, tmp_path / "into")


def test_a_setuid_member_is_extracted_without_the_bit(tmp_path: Path) -> None:
    """The file arrives, its setuid bit dropped and the rest kept."""
    archive = packed((regular("bin/tool", SETUID_MODE), b"#!/bin/sh\n"))
    into = tmp_path / "into"
    archives.extract(archive, into)
    mode = (into / "bin" / "tool").stat().st_mode
    assert not mode & stat.S_ISUID
    assert stat.S_IMODE(mode) == PLAIN_MODE


def test_an_archive_cut_short_is_refused_by_its_path(tmp_path: Path) -> None:
    """A download that ended early is a refusal naming the file."""
    archive = packed((regular("pkgroot/lib/demo.so"), b"\x7fELF"))
    source = tmp_path / "a.tar.gz"
    source.write_bytes(archive[: len(archive) // 2])
    with pytest.raises(findings.RefusedError, match="Compressed file ended") as refused:
        archives.extract(source, tmp_path / "into")
    assert refused.value.subject == str(source)


def test_an_archive_whose_checksum_fails_is_refused(tmp_path: Path) -> None:
    """The stream is read past the tar's end, to the checksum gzip holds."""
    archive = bytearray(packed((regular("pkgroot/lib/demo.so"), b"\x7fELF")))
    archive[-TRAILER] ^= 1
    with pytest.raises(findings.RefusedError, match="CRC check failed"):
        archives.extract(bytes(archive), tmp_path / "into")


def test_an_archive_whose_deflate_data_is_damaged_is_refused(tmp_path: Path) -> None:
    """A block of no known type is zlib's own error, and refused alike."""
    archive = bytearray(gzip.compress(b""))
    archive[-TRAILER - 2] = 0b111
    with pytest.raises(findings.RefusedError, match="invalid block type"):
        archives.extract(bytes(archive), tmp_path / "into")


def test_bytes_that_are_no_archive_are_refused(tmp_path: Path) -> None:
    """Bytes have no path, so the refusal names no subject."""
    with pytest.raises(findings.RefusedError, match="Not a gzipped file") as refused:
        archives.extract(b"not a tarball", tmp_path / "into")
    assert not refused.value.subject


def test_a_second_compression_inside_the_gzip_is_refused(tmp_path: Path) -> None:
    """The gzip stream holds a plain tar, and no other compression is tried."""
    plain = gzip.decompress(packed((regular("pkgroot/lib/demo.so"), b"\x7fELF")))
    archive = gzip.compress(bz2.compress(plain))
    with pytest.raises(findings.RefusedError, match="truncated header"):
        archives.extract(archive, tmp_path / "into")


def test_a_destination_already_there_is_no_refusal(tmp_path: Path) -> None:
    """The archive is whole, so the system's own error is kept (#3651)."""
    archive = packed((regular("demo.so"), b"\x7fELF"))
    with pytest.raises(FileExistsError):
        archives.extract(archive, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_destination_that_cannot_be_made_is_no_refusal(tmp_path: Path) -> None:
    """A parent that is a file is not the archive's fault either."""
    archive = packed((regular("demo.so"), b"\x7fELF"))
    above = tmp_path / "above"
    above.write_bytes(b"")
    with pytest.raises(NotADirectoryError):
        archives.extract(archive, above / "into")


@pytest.mark.parametrize(
    "number",
    [
        errno.ENOSPC,
        errno.EDQUOT,
        errno.EIO,
        errno.EMFILE,
        errno.ENFILE,
        errno.ENOMEM,
    ],
    ids=errno.errorcode.get,
)
def test_a_failure_of_the_machine_is_no_refusal(
    number: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk says nothing of the archive: its error is kept."""

    def failing(*_: object, **__: object) -> None:
        raise OSError(number, "the machine's own")

    monkeypatch.setattr(tarfile.TarFile, "extractall", failing)
    with pytest.raises(OSError, match="the machine's own") as raised:
        archives.extract(packed(), tmp_path / "into")
    assert raised.value.errno == number


def test_an_archive_that_is_not_there_is_refused(tmp_path: Path) -> None:
    """The archive file's own error names it, as a member's does (#3651)."""
    source = tmp_path / "a.tar.gz"
    with pytest.raises(findings.RefusedError, match="No such file") as refused:
        archives.extract(source, tmp_path / "into")
    assert refused.value.subject == str(source)


def test_the_parents_of_the_destination_are_made(tmp_path: Path) -> None:
    """A caller names where it goes, and makes nothing first."""
    archive = packed((regular("demo.so"), b"\x7fELF"))
    archives.extract(archive, tmp_path / "staged" / "amd64" / "tarball")
    held = tmp_path / "staged" / "amd64" / "tarball" / "demo.so"
    assert held.read_bytes() == b"\x7fELF"


def refused_by_the_archive(
    tmp_path: Path, members: tuple[tarfile.TarInfo, ...], said: str
) -> None:
    """Hold that empty members are refused in these words, the archive named."""
    source = tmp_path / "a.tar.gz"
    source.write_bytes(packed(*((member, b"") for member in members)))
    with pytest.raises(findings.RefusedError, match=said) as refused:
        archives.extract(source, tmp_path / "into")
    assert refused.value.subject == str(source)


@pytest.mark.parametrize(
    ("members", "said"),
    [
        ((regular("a"), regular("a/b")), "Not a directory"),
        ((regular("a/b"), regular("a")), "Is a directory"),
        ((regular("n" * 300),), "File name too long"),
        ((symlink("a", "a"), regular("a/b")), "Too many levels of symbolic links"),
        ((symlink("a", "b"), regular("a/b/c")), "No such file or directory"),
        ((regular("a/b"), symlink("a", "a")), "maximum recursion depth exceeded"),
    ],
    ids=[
        "a file then under it",
        "a directory then a file",
        "a long name",
        "a loop",
        "under a link to nothing",
        "a directory then a link to itself",
    ],
)
def test_members_that_conflict_are_refused_by_the_archive(
    members: tuple[tarfile.TarInfo, ...], said: str, tmp_path: Path
) -> None:
    """In a directory just made only the archive can cause it (#3651)."""
    refused_by_the_archive(tmp_path, members, said)


def test_a_member_under_a_link_to_a_read_only_directory_is_refused(
    tmp_path: Path,
) -> None:
    """A copy of the directory, its mode with it, takes no file (#3651)."""
    machine.unprivileged()
    members = (directory("a", 0o555), hard_link("b", "a"), regular("b/c"))
    refused_by_the_archive(tmp_path, members, "Permission denied")


def test_a_name_the_filesystem_cannot_hold_is_refused_by_the_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """APFS takes no unassigned code point, and the gate's filesystem does (#3651)."""

    def unheld(*_: object, **__: object) -> None:
        raise OSError(errno.EILSEQ, "Illegal byte sequence")

    monkeypatch.setattr(tarfile.TarFile, "extractall", unheld)
    source = tmp_path / "a.tar.gz"
    source.write_bytes(packed())
    with pytest.raises(findings.RefusedError, match="Illegal byte sequence") as refused:
        archives.extract(source, tmp_path / "into")
    assert refused.value.subject == str(source)


def with_header(name: str, value: str) -> bytes:
    """Pack one empty member whose extended header says `name` is `value`.

    Returns:
        The archive's bytes.

    """
    member = regular("demo.so")
    member.pax_headers = {name: value}
    return packed((member, b""))


@pytest.mark.parametrize(
    ("archive", "said"),
    [
        (lambda: with_header("path", "a\0b"), "null"),
        (lambda: with_header("mtime", "inf"), "out of range"),
        (lambda: with_header("GNU.sparse.map", "x,y"), "invalid literal"),
        (
            lambda: packed((hard_link("demo.so", "absent.so"), b"")),
            "linkname 'absent.so' not found",
        ),
    ],
    ids=["a NUL in a name", "a time no clock holds", "a map of words", "a link"],
)
def test_a_member_the_library_cannot_read_is_refused(
    archive: Callable[[], bytes], said: str, tmp_path: Path
) -> None:
    """Tarfile's own error is the archive's fault, and never a traceback (#3651)."""
    with pytest.raises(findings.RefusedError, match=said):
        archives.extract(archive(), tmp_path / "into")
