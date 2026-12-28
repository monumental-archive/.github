"""The Rust mutation leg asks the real cargo what it reads (#3360).

What the compiler leaves out for its platform is a fact of the real
toolchain, so this row checks a planted workspace with it. The leg's own
decisions are tests/unit/test_mutants_rust.py's rows.
"""

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import mutants_rust, rust_task
from tests.support import sessions

if TYPE_CHECKING:
    from pathlib import Path

CARGO = shutil.which("cargo")
# A platform this machine is not.
OTHER = "unix" if sys.platform == "win32" else "windows"
PACKAGE = 'version = "1.0.0"\nedition = "2024"\n'
FILES = {
    "Cargo.toml": '[workspace]\nresolver = "3"\nmembers = ["probe", "fuzz"]\n',
    "probe/Cargo.toml": (
        f'[package]\nname = "probe"\n{PACKAGE}'
        '[[bin]]\nname = "tool"\npath = "src/tool.rs"\ntest = false\n'
    ),
    "probe/src/lib.rs": f"#[cfg({OTHER})]\nmod service;\n",
    "probe/src/service.rs": "pub fn stop() -> bool {\n    true\n}\n",
    "probe/src/tool.rs": "fn main() {}\n",
    # What a harness is to cargo: marked, and compiled under one cfg alone.
    "fuzz/Cargo.toml": (
        f'[package]\nname = "probe-fuzz"\n{PACKAGE}'
        "[package.metadata]\ncargo-fuzz = true\n"
        '[[bin]]\nname = "target"\npath = "target.rs"\ntest = false\n'
    ),
    "fuzz/target.rs": (
        '#[cfg(not(fuzzing))]\ncompile_error!("not fuzzing");\nfn main() {}\n'
    ),
}


@pytest.mark.skipif(not CARGO, reason="cargo writes the dep-info the leg reads")
@pytest.mark.usefixtures("machine_pins")
def test_only_a_module_of_another_platform_is_not_among_the_files_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A binary kept from the tests is read, and so is a harness's target."""
    root, build = tmp_path / "root", tmp_path / "build"
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.chdir(root)
    for name, value in {"CARGO_TARGET_DIR": str(build), **sessions.reachable()}.items():
        monkeypatch.setenv(name, value)
    subprocess.run(["cargo", "generate-lockfile", "--offline"], check=True)
    mutants_rust.checked(rust_task.surface())
    assert mutants_rust.sources_read(build) == {
        root / "probe" / "src" / "lib.rs",
        root / "probe" / "src" / "tool.rs",
        root / "fuzz" / "target.rs",
    }
