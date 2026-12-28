"""`belt cell-notices`: what one pgrx cell says it compiled in (#3448).

`belt.release.notices` writes the notices and has rows of its own
(tests/unit/release/test_notices.py). These rows put a recorder in its
place, and hold what the cell tells it: the Rust half, the crate by its
package name, the arch's target, and the major's feature alone.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import notices, notices_rust
from belt.release.pgrx import cell_notices
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    type Half = Callable[[notices.Shipment, Path], None]

# A status no other path of the command ends with.
TOOL_FAILED = 101


@pytest.fixture
def _crate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in a repository whose crate is not named as its directory is."""
    crate = tmp_path / "crates" / "edtf-postgres"
    crate.mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[package]\nname = "edtf_pg"\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["cell-notices"])


pytestmark = pytest.mark.usefixtures("_crate")


def fill(arch: str, crate_dir: str = "crates/edtf-postgres") -> int:
    """Fill pg18's stage the way the workflow step does.

    Returns:
        The command's exit status.

    """
    argv = ["--crate-dir", crate_dir, "--pg", "18", "--arch", arch, "--stage", "up"]
    return launcher.ended(lambda: cell_notices.main(argv))


@pytest.mark.parametrize(
    ("arch", "target"),
    [("amd64", "x86_64-unknown-linux-gnu"), ("arm64", "aarch64-unknown-linux-gnu")],
)
def test_the_cell_is_stated_as_it_was_built(
    monkeypatch: pytest.MonkeyPatch, arch: str, target: str
) -> None:
    """The package, the arch's target and the one feature, into the stage."""
    told: list[tuple[Half, notices.Shipment, str]] = []

    def record(half: Half, shipment: notices.Shipment, stage: Path) -> None:
        told.append((half, shipment, str(stage)))

    monkeypatch.setattr(notices, "fill", record)
    assert fill(arch) == 0
    shipment = notices.Shipment(["edtf_pg"], target, "pg18")
    assert told == [(notices_rust.rust, shipment, "up")]


def test_a_failing_tools_status_is_the_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the tool said is on stderr already; its status ends the step."""

    def fail(half: Half, shipment: notices.Shipment, stage: Path) -> None:
        del half, shipment, stage
        raise subprocess.CalledProcessError(TOOL_FAILED, ["cargo", "metadata"])

    monkeypatch.setattr(notices, "fill", fail)
    assert fill("amd64") == TOOL_FAILED


def test_a_crate_dir_with_no_manifest_is_refused(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The manifest that cannot be read is named, and nothing is filled."""
    assert fill("amd64", "crates/none") == 1
    assert capfd.readouterr().err == (
        "::error::cell-notices: crates/none/Cargo.toml: [Errno 2] No such file or"
        " directory: 'crates/none/Cargo.toml'\n"
    )


def test_an_arch_with_no_target_is_a_usage_error() -> None:
    """Only the two arches the class builds."""
    with pytest.raises(SystemExit) as refused:
        fill("riscv64")
    assert refused.value.code == support.USAGE
