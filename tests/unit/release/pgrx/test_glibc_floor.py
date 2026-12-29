"""`belt glibc-floor`: a packaged library against its class's glibc (#1380).

The three answers are held on a real library, built here and read by the
real readelf, so those rows need `cc` and `readelf` (GNU, ELF). Both are
Linux's, and the rows run there; a Linux machine without one is red by
its name (#3633). The rows on what readelf's answer is worth stand a
readelf in, and run everywhere.
"""

import re
import struct
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, tool_run
from belt.release.pgrx import glibc_floor
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="ELF and GNU binutils are Linux's"
)
SOURCE = """\
#include <string.h>
int demo_one(const char *s) { return (int)strlen(s); }
"""
NO_LIBC = "int demo_one(int a) { return a + 1; }\n"
# A symbol as readelf 2.46 lists it.
STRLEN = "FUNC    GLOBAL DEFAULT  UND strlen@GLIBC_2.36 (2)"
# What a library readelf could not read is refused with, readelf's words after.
UNREAD = (
    "::error::glibc-floor: readelf: could not read the dynamic symbols of demo_ext.so\n"
)
# What a library with no versioned glibc symbol is refused with.
UNVERSIONED = (
    "::error::glibc-floor: demo_ext.so has no versioned glibc symbol, and a pgrx"
    " library always needs one\n"
)
# The type of the section that holds the dynamic symbols, in elf.h.
SHT_DYNSYM = 11
# A status no other path of the command ends with.
READELF_FAILED = 3


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command as the launcher does for a run outside mise."""
    monkeypatch.setattr(sys, "argv", ["glibc-floor"])


pytestmark = pytest.mark.usefixtures("_outside_mise")


@pytest.fixture
def lib(tmp_path: Path) -> Path:
    """Lay out a package root, and name the library a row puts in it.

    Returns:
        The library's path, in a directory that exists.

    """
    path = tmp_path / "pkgroot" / "usr" / "lib" / "demo_ext.so"
    path.parent.mkdir(parents=True)
    return path


def floor(lib: Path, version: str) -> int:
    """Hold the package root `lib` is in to a floor.

    Returns:
        The command's exit status.

    """
    argv = [str(lib.parents[2]), version]
    return launcher.ended(lambda: glibc_floor.main(argv))


def build(lib: Path, source: str, *flags: str) -> None:
    """Compile `source` into the shared library `lib`."""
    src = lib.with_suffix(".c")
    src.write_text(source)
    subprocess.run(
        [support.tool("cc"), "-shared", "-fPIC", *flags, "-o", str(lib), str(src)],
        check=True,
    )


@LINUX
def test_within_the_floor(lib: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """Every versioned symbol at or under a floor far above them."""
    build(lib, SOURCE)
    assert floor(lib, "99.0") == 0
    out, err = capfd.readouterr()
    assert re.fullmatch(
        r"::notice::glibc ceiling GLIBC_\d+(\.\d+)+ within floor 99\.0\n", out
    )
    assert not err


@LINUX
def test_above_the_floor_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A symbol newer than the floor fails the release, not dlopen."""
    build(lib, SOURCE)
    assert floor(lib, "1.0") == 1
    out, err = capfd.readouterr()
    assert not out
    assert re.fullmatch(
        r"::error::glibc-floor: demo_ext\.so needs GLIBC_\d+(\.\d+)+, above the"
        r" 1\.0 floor the class guarantees\n",
        err,
    )


@LINUX
def test_no_versioned_symbol_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A library that takes nothing from glibc is none pgrx built (#3636)."""
    build(lib, NO_LIBC, "-nostdlib")
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"{UNVERSIONED}  \n  Symbol table '.dynsym' contains ")
    assert err.endswith(" demo_one\n")


@LINUX
def test_a_file_that_is_no_library_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """What readelf could not read is red in its words, never symbol-free (#3636)."""
    lib.write_text(SOURCE)
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        f"{UNREAD}  readelf: Error: Not an ELF file - it has the wrong magic bytes"
        " at the start\n"
    )


def set_dynsym(lib: Path, at: int, form: str, value: int) -> None:
    """Write one field of the header of a 64-bit ELF file's .dynsym section."""
    data = bytearray(lib.read_bytes())
    headers = int.from_bytes(data[0x28:0x30], "little")
    size = int.from_bytes(data[0x3A:0x3C], "little")
    count = int.from_bytes(data[0x3C:0x3E], "little")
    (dynsym,) = [
        header
        for header in range(headers, headers + size * count, size)
        if int.from_bytes(data[header + 4 : header + 8], "little") == SHT_DYNSYM
    ]
    struct.pack_into(form, data, dynsym + at, value)
    lib.write_bytes(data)


@LINUX
def test_a_null_symbol_table_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Of a .dynsym typed null, readelf says nothing and ends 0 (#3636)."""
    build(lib, SOURCE)
    set_dynsym(lib, 4, "<I", 0)
    assert floor(lib, "2.36") == 1
    assert capfd.readouterr() == ("", UNVERSIONED)


@LINUX
def test_a_symbol_table_past_the_end_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Of a .dynsym out of the file, readelf ends 0 with an error (#3636)."""
    build(lib, SOURCE)
    set_dynsym(lib, 24, "<Q", 1 << 40)
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"{UNREAD}  readelf: Error: ")


def test_no_readelf_is_refused_by_name(
    lib: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A PATH with no readelf is red, never symbol-free (#3636)."""
    lib.touch()
    monkeypatch.setenv("PATH", str(tmp_path))
    assert floor(lib, "2.36") == tool_run.NOT_FOUND
    assert capfd.readouterr() == (
        "",
        "glibc-floor: readelf: No such file or directory\n",
    )


def stand_in(
    store: standins.Store, monkeypatch: pytest.MonkeyPatch, bin_dir: Path, body: str
) -> None:
    """Put a readelf that runs `body` alone on PATH."""
    store.plant(bin_dir / "readelf", f"#!/bin/sh\n{body}")
    monkeypatch.setenv("PATH", str(bin_dir))


def test_a_table_readelf_did_not_finish_is_not_read(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """What it printed before it failed is no answer; its status is the step's."""
    lib.touch()
    said = f'echo "{STRLEN}"; echo one >&2; echo two >&2; exit 3\n'
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == READELF_FAILED
    assert capfd.readouterr() == (
        "",
        f"{UNREAD}  one\n  two\n",
    )


def test_an_error_beside_a_table_is_refused(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A readelf that ends 0 but writes an error did not read it all (#3636)."""
    lib.touch()
    said = f'echo "{STRLEN}"; echo one >&2; echo "readelf: Error: two" >&2\n'
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == 1
    assert capfd.readouterr() == ("", f"{UNREAD}  one\n  readelf: Error: two\n")


def test_what_readelf_printed_is_shown_where_no_version_is(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its table, then its warnings, each once."""
    lib.touch()
    said = "echo 'UND strlen'; echo 'readelf: Warning: one' >&2\n"
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == 1
    assert capfd.readouterr() == (
        "",
        f"{UNVERSIONED}  UND strlen\n  readelf: Warning: one\n",
    )


def test_a_version_is_read_after_the_at_alone(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Not from the symbol's own name, and with every part it has (#3636)."""
    lib.touch()
    said = "echo 'UND my_GLIBC_2.99@GLIBC_2.2.5 (2)'\n"
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == 0
    assert capfd.readouterr() == (
        "::notice::glibc ceiling GLIBC_2.2.5 within floor 2.36\n",
        "",
    )


def test_every_library_is_held(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The second of two is above the floor, so the package is red (#3636)."""
    lib.touch()
    lib.with_name("other.so").touch()
    said = 'case $3 in */other.so) v=2.38 ;; *) v=2.17 ;; esac; echo "f@GLIBC_$v"\n'
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        "::error::glibc-floor: other.so needs GLIBC_2.38, above the 2.36 floor the"
        " class guarantees\n"
    )


def test_a_warning_is_passed_on(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A readelf that ended 0 is asked for the whole table, and its words kept."""
    lib.touch()
    said = f'echo "$*" >&2; echo "{STRLEN}"\n'
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == 0
    assert capfd.readouterr() == (
        "::notice::glibc ceiling GLIBC_2.36 within floor 2.36\n",
        f"--dyn-syms --wide {lib}\n",
    )


def test_no_library_is_refused(lib: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """A link and a file of another name are no library: nothing to prove is red."""
    (lib.parent / "demo_ext.control").touch()
    lib.symlink_to("demo_ext.control")
    assert floor(lib, "2.36") == 1
    assert capfd.readouterr() == (
        "",
        "::error::glibc-floor: no shared library packaged\n",
    )


def test_a_package_that_cannot_be_read_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A root that is not there was not looked in, so it is not called empty."""
    lib.parent.rmdir()
    lib.parents[1].rmdir()
    lib.parents[2].rmdir()
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        "::error::glibc-floor: could not read the package: [Errno 2] No such file"
        f" or directory: '{lib.parents[2]}'\n"
    )


def test_a_floor_that_is_no_version_is_a_usage_error(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A mapping with no floor hands the step `null` (belt/release/matrix.py)."""
    with pytest.raises(SystemExit) as refused:
        floor(lib, "null")
    assert refused.value.code == support.USAGE
    assert capfd.readouterr().err.endswith(
        "belt glibc-floor: error: argument FLOOR: invalid version value: 'null'\n"
    )
