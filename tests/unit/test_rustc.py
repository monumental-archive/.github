"""Tests for belt/rustc.py: what the belt asks the `rustc` on PATH (#3555).

Each row puts a stand-in `rustc` on PATH and calls the function.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, rustc
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

# Names the toolchain it is run under, as rustup's proxy does.
RUSTC = """\
#!/bin/sh
[ "$*" = "--print sysroot" ] && echo "/toolchains/${RUSTUP_TOOLCHAIN}"
"""
FAILS = """\
#!/bin/sh
echo "error: toolchain 'gone' is not installed" >&2
exit 3
"""


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a directory first on PATH, this process's toolchain `stable`.

    Returns:
        Where a row plants its `rustc`.

    """
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")
    return tmp_path / "rustc"


def test_the_toolchain_s_directory_is_what_rustc_names(
    stub: Path, store: standins.Store
) -> None:
    """The path alone, without the line's end, for this process's toolchain."""
    store.toolchain(stub, RUSTC)
    assert str(rustc.sysroot()) == "/toolchains/stable"


def test_rustc_is_asked_under_the_environment_given(
    stub: Path, store: standins.Store
) -> None:
    """A RUSTUP_TOOLCHAIN the caller names reaches the rustup proxy."""
    store.toolchain(stub, RUSTC)
    asked = os.environ | {"RUSTUP_TOOLCHAIN": "nightly-2026-11-01"}
    assert str(rustc.sysroot(asked)) == "/toolchains/nightly-2026-11-01"


def test_a_rustc_that_fails_raises_its_failure(
    stub: Path, store: standins.Store, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its command and status in the error, its own words on stderr."""
    store.toolchain(stub, FAILS)
    with pytest.raises(subprocess.CalledProcessError) as failed:
        rustc.sysroot()
    assert (failed.value.cmd, failed.value.returncode) == (
        [str(stub), "--print", "sysroot"],
        3,
    )
    assert capfd.readouterr() == ("", "error: toolchain 'gone' is not installed\n")


def test_a_directory_that_is_not_utf8_is_refused() -> None:
    """Its answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        rustc.sysroot()
