"""The pgrx images' consumer proof, as the canon tracks it (#1381, #1439).

The rows here have the canon's own files as their subject: the live
`[build]` rows of docker/pgrx-base-images.toml, each of which must
render, and the in-image proof scripts under docker/, the copy one run
for real against a planted root. What belt/release/pgrx_images.py does
is pinned by its unit rows (`tests/unit/release/test_pgrx_images.py`).
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt.release import pgrx_images
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


DOCKER = repo_support.CANON / "docker"


def test_every_major_renders_both_recipes() -> None:
    """Each live [build] row is a reference the proof builds from, pinned."""
    table = DOCKER / "pgrx-base-images.toml"
    build = decoded.load_toml(table.read_bytes()).get("build")
    majors = decoded.as_object(build, "[build]")
    assert majors
    pinned = "ghcr.io/example/edtf-postgres@sha256:" + "a" * 64
    for pg in majors:
        base = pgrx_images.base_image(table, pg)
        for recipe in pgrx_images.RECIPES:
            out = pgrx_images.consumer_dockerfile(recipe, pinned, base, pg)
            assert out.splitlines()[:2] == [f"FROM {pinned} AS ext", f"FROM {base}"]


@pytest.mark.parametrize("name", ["pgrx-copy-proof.sh", "pgrx-path-proof.sh"])
def test_the_in_image_scripts_are_tracked(name: str) -> None:
    """What runs inside the images is files a person can read and run."""
    assert os.access(DOCKER / name, os.X_OK)


COPY_PROOF = DOCKER / "pgrx-copy-proof.sh"


SU = """#!/usr/bin/env bash
# su postgres -c CMD
exec bash -c "$3"
"""


PSQL = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${PSQL_LOG}"
"""


class CopyProof:
    """docker/pgrx-copy-proof.sh, run for real against a planted root."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Plant a stock postgres's directories and stub su and psql."""
        self.root = tmp_path
        share = self.root / "usr" / "share" / "postgresql" / "17" / "extension"
        share.mkdir(parents=True)
        # The stock image's contrib control file that sorts first on 17 and
        # 18 (measured on #1439), beside the one the artifact shipped.
        (share / "amcheck.control").write_text("")
        (share / "edtf_postgres.control").write_text("")
        self.share = share
        bin_dir = self.root / "usr" / "lib" / "postgresql" / "17" / "bin"
        stubs = self.root / "stubs"
        for path, text in (
            (bin_dir / "initdb", "#!/usr/bin/env bash\n"),
            (bin_dir / "pg_ctl", "#!/usr/bin/env bash\n"),
            (stubs / "su", SU),
            (stubs / "psql", PSQL),
        ):
            store.plant(path, text)
        self.log = self.root / "psql.log"
        self.env = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            PGRX_PROOF_ROOT=str(self.root),
            PSQL_LOG=str(self.log),
        )

    def run(self) -> subprocess.CompletedProcess[str]:
        """Run the script for edtf_postgres, as the proof container does.

        Returns:
            The finished process, output captured as text.

        """
        return subprocess.run(
            ["bash", str(COPY_PROOF), "edtf_postgres"],
            cwd=self.root,
            capture_output=True,
            text=True,
            env=self.env,
        )


@pytest.fixture
def copy_proof(tmp_path: Path, env: support.Env, store: standins.Store) -> CopyProof:
    """Give each row its own CopyProof.

    Returns:
        The row's CopyProof.

    """
    return CopyProof(tmp_path, env=env, store=store)


def test_copy_proof_creates_the_shipped_extension(copy_proof: CopyProof) -> None:
    """Create edtf_postgres, though amcheck sorts first in the destination."""
    result = copy_proof.run()
    assert result.returncode == 0, result.stderr
    assert copy_proof.log.read_text().splitlines() == [
        "-c CREATE EXTENSION edtf_postgres;"
    ]
    assert result.stdout == "created extension edtf_postgres from the COPY recipe\n"


def test_a_copy_that_did_not_land(copy_proof: CopyProof) -> None:
    """The shipped control file is absent from the destination: refused."""
    (copy_proof.share / "edtf_postgres.control").unlink()
    result = copy_proof.run()
    assert result.returncode == 1
    assert result.stderr == (
        "::error::pgrx-copy-proof.sh: edtf_postgres: edtf_postgres.control"
        " is not under /usr/share/postgresql/*/extension; the COPY did not"
        " place the shipped extension\n"
    )
    assert not copy_proof.log.exists()
