"""The Rust mutation leg reads real cargo's dep-info (#3360).

What the compiler leaves out for its platform is a fact of the real
toolchain, so this row builds a planted crate with it. The leg's own
decisions are tests/unit/test_mutants_rust.py's rows.
"""

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import mutants_rust

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

CARGO = shutil.which("cargo")
# A platform this machine is not.
OTHER = "unix" if sys.platform == "win32" else "windows"


@pytest.mark.skipif(not CARGO, reason="cargo writes the dep-info the leg reads")
def test_a_module_of_another_platform_is_not_among_the_files_built(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`lib.rs` was read, and the module its `cfg` leaves out was not."""
    crate = tmp_path / "crate"
    source = crate / "src"
    source.mkdir(parents=True)
    (crate / "Cargo.toml").write_text(
        '[package]\nname = "probe"\nversion = "1.0.0"\nedition = "2024"\n'
    )
    (source / "lib.rs").write_text(f"#[cfg({OTHER})]\nmod service;\n")
    (source / "service.rs").write_text("pub fn stop() -> bool {\n    true\n}\n")
    build = tmp_path / "build"
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", str(build)],
        cwd=crate,
        env=env(),
        check=True,
    )
    monkeypatch.chdir(crate)
    assert mutants_rust.sources_read(build) == {source / "lib.rs"}
