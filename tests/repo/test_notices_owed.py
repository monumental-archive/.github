"""`lint:notices` as mise runs it, on a planted tree (#3853).

The decisions are tests/unit/test_notices_owed.py's rows, over a stand-in
cargo. Here the task file starts the command, and the real cargo names the
one package of another project a workspace compiles in, a path outside it,
so no row needs the network.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from pathlib import Path

CRATE = '[package]\nname = "{}"\nversion = "1.0.0"\nedition = "2024"\nlicense = "MIT"\n'
FILES = {
    ".github/canon.toml": (
        'default-branch = "main"\n[workflows."publish.yml"]\nclasses = "rust-binary"\n'
    ),
    "Cargo.toml": (
        f'{CRATE.format("tool")}[dependencies]\nlibrary = {{ path = "library" }}\n'
        '[workspace]\nexclude = ["library"]\n'
    ),
    "LICENSES/MIT.txt": "ours\n",
    "library/Cargo.toml": CRATE.format("library"),
    "library/src/lib.rs": "",
    "src/main.rs": "fn main() {}\n",
}


@pytest.fixture
def path(tmp_path: Path, store: standins.Store) -> str:
    """Put a mise first on PATH that names the machine's cargo, and is the real one.

    Returns:
        The PATH.

    """
    mise = store.plant(tmp_path / "bin" / "mise", standins.over(support.tool("mise")))
    return f"{mise.parent}{os.pathsep}{os.environ['PATH']}"


def test_a_package_with_no_text_is_red_until_one_is_tracked(
    tmp_path: Path, path: str, track: support.Track, env: support.Env
) -> None:
    """Red by its name, once for the four targets, and green with the text."""
    tree = tmp_path / "repo"
    for name, text in FILES.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=tree, check=True)
    (tree / "mise.toml").write_text(repo_support.delivered())
    track(tree)

    def ran() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["mise", "run", "lint:notices"],
            cwd=tree,
            env=repo_support.mise_env(tmp_path, env=env, PATH=path),
            capture_output=True,
            text=True,
            timeout=60,
        )

    red = ran()
    package = "library@1.0.0@path"
    refusal = (
        f"lint:notices: {package} ships no licence file, and this repository"
        f" tracks none for it at THIRD-PARTY-LICENSES/{package}/"
    )
    assert red.returncode == 1, red.stderr
    assert red.stderr.count(refusal) == 1, red.stderr
    licence = tree / "THIRD-PARTY-LICENSES" / package / "LICENSE"
    licence.parent.mkdir(parents=True)
    licence.write_text("theirs\n")
    track(tree)
    green = ran()
    assert green.returncode == 0, green.stderr
    assert "lint:notices: 4 shipment(s) hold" in green.stdout
