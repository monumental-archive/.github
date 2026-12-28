"""The Rust-binary workflows start belt/release/rust_build.py.

The repository rows of the Rust release compile: each class that ships
a Rust binary starts the one command from the canon tree it linked, and
a program is staged from what the real cargo reports. The command's own
decisions are tests/unit/release/test_rust_build.py's rows.
"""

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, workflow_yaml
from belt.release import notices, notices_rust, rust_build
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

WORKFLOWS = repo_support.CANON / ".github" / "workflows"
START = 'python -I "${CANON_PATH:?}" rust-build'


# Both classes that ship a Rust binary compile through this one command.
@pytest.mark.parametrize("workflow", ["build-rust-binary.yml", "build-oci-image.yml"])
def test_each_caller_starts_the_command(workflow: str) -> None:
    """The step runs the belt's command from the canon tree it linked."""
    document = workflow_yaml.document(WORKFLOWS / workflow)
    runs = [
        str(s.get("run", ""))
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
    ]
    assert any(START in r for r in runs)


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo says where a program is")
@pytest.mark.usefixtures("machine_pins")
def test_a_program_is_staged_from_the_real_cargo_s_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its id and its name are one in cargo's metadata and in its report."""
    source = tmp_path / "crate" / "src"
    source.mkdir(parents=True)
    (tmp_path / "crate" / "Cargo.toml").write_text(
        '[package]\nname = "probe"\nversion = "1.0.0"\nedition = "2024"\n'
    )
    (source / "lib.rs").write_text("")
    (source / "main.rs").write_text('fn main() {\n    println!("it runs");\n}\n')
    monkeypatch.chdir(tmp_path / "crate")
    build = ["cargo", "build", "--offline", "--message-format=json-render-diagnostics"]
    said = subprocess.run(build, stdout=subprocess.PIPE, check=True).stdout
    _, covered = rust_build.scope(cargo_workspace.workspace(), None)
    stage = tmp_path / "stage"
    assert rust_build.stage(covered, rust_build.programs(said), stage) == 1
    (program,) = stage.iterdir()
    ran = subprocess.run([program], stdout=subprocess.PIPE, text=True, check=True)
    assert (program.stem, ran.stdout) == ("probe", "it runs\n")


@pytest.mark.skipif(not shutil.which("cargo"), reason="the toolchain ships the notices")
@pytest.mark.usefixtures("machine_pins")
def test_the_real_toolchain_answers_for_a_shipped_crate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """Cargo's own graph is walked, and the toolchain holds both notices (#3446).

    A `*-linux-musl` target asks for the two: neither needs its standard
    library installed.
    """
    source = tmp_path / "crate" / "src"
    source.mkdir(parents=True)
    (tmp_path / "crate" / "Cargo.toml").write_text(
        '[package]\nname = "probe"\nversion = "1.0.0"\nedition = "2024"\n'
        'license = "0BSD"\n'
    )
    (source / "main.rs").write_text("fn main() {}\n")
    monkeypatch.chdir(tmp_path / "crate")
    subprocess.run(["cargo", "generate-lockfile", "--offline"], check=True)
    track(tmp_path / "crate")
    out = tmp_path / "out"
    notices_rust.rust(notices.Shipment(["probe"], "x86_64-unknown-linux-musl"), out)
    assert sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()) == [
        "_texts/0BSD.txt",
        "_toolchain/COPYRIGHT-library.html",
        "_toolchain/COPYRIGHT.html",
    ]
