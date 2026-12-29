"""`belt glibc-floor`: a packaged library against its class's glibc (#1380).

The four answers are held on a real library, built here and read by the
real readelf, so those rows need `cc` and `readelf` (GNU, ELF). Both are
Linux's, and the rows run there; a Linux machine without one is red by
its name (#3633). The rows on what readelf's answer is worth stand a
readelf in, and run everywhere.
"""

import re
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
# How readelf 2.46 opens the table it prints.
TABLE = "Symbol table '.dynsym' contains 9 entries:"
# What a library readelf could not read is refused with, readelf's words after.
UNREAD = (
    "::error::glibc-floor: readelf: could not read the dynamic symbols of demo_ext.so\n"
)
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
def test_no_versioned_symbols(lib: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """A library that takes nothing from glibc has nothing to assert."""
    build(lib, NO_LIBC, "-nostdlib")
    assert floor(lib, "2.36") == 0
    assert capfd.readouterr() == (
        "::notice::no versioned glibc symbols (static or unusual link)\n",
        "",
    )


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


@LINUX
def test_a_library_cut_short_is_refused(
    lib: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A readelf that ends 0 with its errors and no table gave no answer (#3636)."""
    build(lib, SOURCE)
    lib.write_bytes(lib.read_bytes()[:-100])
    assert floor(lib, "2.36") == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"{UNREAD}  readelf: Error: ")


def test_no_table_is_no_answer(
    lib: Path,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A readelf that ends 0 having printed no table is red, never symbol-free."""
    lib.touch()
    stand_in(store, monkeypatch, tmp_path / "bin", "echo cut >&2\n")
    assert floor(lib, "2.36") == 1
    assert capfd.readouterr() == ("", f"{UNREAD}  cut\n")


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
    said = f'echo "{TABLE}"; echo one >&2; echo two >&2; exit 3\n'
    stand_in(store, monkeypatch, tmp_path / "bin", said)
    assert floor(lib, "2.36") == READELF_FAILED
    assert capfd.readouterr() == (
        "",
        f"{UNREAD}  one\n  two\n",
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
    said = f'echo "$*" >&2; echo "{TABLE}"; echo "UND strlen@GLIBC_2.36 (2)"\n'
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
