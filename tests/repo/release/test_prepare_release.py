"""The scaffold's changelog feeds the release path (#742, #847, #2803).

The edtf import (#669) died twice on `main`, after a merge, on the
changelog `belt prepare-release` hands stele: it had none, and then one
whose h2 prose held a version, which is that version's section. The
contract itself is held in tests/unit/release/test_prepare_release.py.
What is here is the live file: scaffold/CHANGELOG.md, the one the org
tells every new repository to copy, read from the tree and never
transcribed, handed to the deriver that killed edtf's first release.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import pinned
from belt.release import prepare_release
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path


def test_a_first_release_is_written_beneath_the_scaffold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No heading in it is a version's section, and stele splices beneath it.

    A version in any h2 is that version's section, so a file with no h2
    holds none, for every version a repository may release first.
    """
    if not support.optional_tool("stele"):
        pytest.skip("stele is the belt's release engine and derives the plan")
    scaffold = (repo_support.CANON / "scaffold" / "CHANGELOG.md").read_text()
    root = tmp_path / "repo"
    root.mkdir()
    (root / "CHANGELOG.md").write_text(scaffold)
    # A HOME of its own: the machine's git configuration is not read.
    monkeypatch.setenv("MISE_INSTALLS_DIR", str(pinned.installs_dir()))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(root)
    for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "feat: initial")):
        subprocess.run(["git", *args], check=True, capture_output=True)
    status = prepare_release.prepare(
        "monumental-archive/under-test",
        tmp_path / "plan.json",
        tmp_path / "outputs",
        "",
    )
    assert status == 0
    assert "\n## " not in scaffold
    released = (root / "CHANGELOG.md").read_text()
    assert released.startswith(f"{scaffold}\n## [0.1.0](")
