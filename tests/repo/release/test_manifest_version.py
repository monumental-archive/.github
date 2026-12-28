"""The release's version check reads the real cargo's workspace (#3385).

A cargo-fuzz harness is told by what cargo prints of its marker, so this
row asks the real one. The command's own decisions are
tests/unit/release/test_manifest_version.py's rows.
"""

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt.release import manifest_version

if TYPE_CHECKING:
    from pathlib import Path

FILES = {
    "Cargo.toml": (
        '[workspace]\nresolver = "3"\nmembers = ["tool", "fuzz"]\n'
        '[workspace.package]\nversion = "1.2.3"\n'
    ),
    "tool/Cargo.toml": '[package]\nname = "tool"\nversion.workspace = true\n',
    "tool/src/lib.rs": "",
    "fuzz/Cargo.toml": (
        '[package]\nname = "tool-fuzz"\nversion = "0.0.0"\n'
        "[package.metadata]\ncargo-fuzz = true\n"
    ),
    "fuzz/src/lib.rs": "",
}


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo describes the workspace")
@pytest.mark.usefixtures("machine_pins")
def test_a_workspace_with_a_harness_passes_at_its_members_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The harness states 0.0.0, as each of the org's does."""
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)
    subprocess.run(["cargo", "generate-lockfile", "--offline"], check=True)
    assert manifest_version.main(["1.2.3"]) == 0
