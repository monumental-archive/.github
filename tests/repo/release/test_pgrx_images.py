"""The pgrx images' consumer proof against the canon's tree (#1381, #1439).

The rows here read what the canon tracks beside the package: the
`[build]` rows of docker/pgrx-base-images.toml, and the in-image proof
scripts under docker/. The proof rows put a recording `docker` first
on PATH and call `prove` in process against the canon tree: what it
builds, with which arguments, and the Postgres-major branch (below 18,
no path proof). The copy proof script runs for real against a planted
root. The staging and the refusals that need no tree are unit rows
(`tests/unit/release/test_pgrx_images.py`).
"""

import os
import re
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt.release import pgrx_images
from tests import support

if TYPE_CHECKING:
    from pathlib import Path


# The FROM lines of a two-stage consumer Dockerfile; and the proof's
# calls below 18 (one build, one run) and at 18 (both recipes).
STAGES = 2
COPY_CALLS = 2
BOTH_CALLS = 4

CANON = support.RELEASE.parent
# The writer of workflow commands each proof container is given (#1660).
WRITER_MOUNT = (
    f"-v {CANON}/mise/findings.sh:/opt/org/findings.sh:ro"
    f" -v {CANON}/mise/workflow-command.sh:/opt/org/workflow-command.sh:ro"
    f" -v {CANON}/mise/tracked.sh:/opt/org/tracked.sh:ro"
    " -e ORG_FINDINGS_WRITER=/opt/org/findings.sh"
)
TABLE = CANON / "docker" / "pgrx-base-images.toml"


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["pgrx-images"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def run(
    args: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a helper the way the workflow step does.

    Returns:
        The finished process, output captured as text.

    """
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)


def build_rows() -> dict[str, str]:
    """Read the table's [build] rows.

    Returns:
        Postgres major to its digest-pinned build image.

    """
    table = decoded.load_toml(TABLE.read_bytes())
    rows = decoded.as_object(table.get("build"), "[build]")
    return {pg: decoded.as_str(ref, f"[build].{pg}") for pg, ref in rows.items()}


# The proof's base image: the [build] row, or a refusal.
def test_every_major_names_its_build_image() -> None:
    """Each [build] row is the major's base image."""
    for pg, ref in build_rows().items():
        assert pgrx_images.base_image(TABLE, pg) == ref
        assert "@sha256:" in ref


def test_a_major_with_no_row() -> None:
    """A major the table does not pin is refused by name."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_images.base_image(TABLE, "13")
    assert str(refused.value) == f"pg13 has no build image in {TABLE}"


def build_image(pg: str) -> str:
    """Read the [build] row the proof must use.

    Returns:
        The digest-pinned reference.

    """
    return build_rows()[pg]


IMAGE = "ghcr.io/example/edtf-postgres"
PINNED = IMAGE + "@sha256:" + "a" * 64


# The proof's Dockerfiles: the recipes, pinned or refused.
def test_the_copy_recipe() -> None:
    """The text the workflow's first heredoc wrote, byte for byte."""
    assert pgrx_images.consumer_dockerfile("copy", PINNED, build_image("17"), "17") == (
        f"FROM {PINNED} AS ext\n"
        f"FROM {build_image('17')}\n"
        "COPY --from=ext /lib/ /usr/lib/postgresql/17/lib/\n"
        "COPY --from=ext /share/extension/ /usr/share/postgresql/17/extension/\n"
    )


def test_the_path_recipe() -> None:
    """The text the workflow's second heredoc wrote, byte for byte."""
    assert pgrx_images.consumer_dockerfile("path", PINNED, build_image("18"), "18") == (
        f"FROM {PINNED} AS ext\n"
        f"FROM {build_image('18')}\n"
        "COPY --from=ext / /extensions/ext/\n"
    )


def test_every_rendered_from_is_pinned() -> None:
    """Every recipe on every [build] row: each FROM carries a digest."""
    for pg, base in build_rows().items():
        for recipe in ("copy", "path"):
            out = pgrx_images.consumer_dockerfile(recipe, PINNED, base, pg)
            from_lines = [ln for ln in out.splitlines() if ln.startswith("FROM")]
            assert len(from_lines) == STAGES
            for line in from_lines:
                assert "@sha256:" in line.split()[1]


def test_an_unpinned_extension_image() -> None:
    """A tag, not a digest: refused, nothing rendered."""
    tagged = IMAGE + ":1.2.3-pg17-artifact"
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_images.consumer_dockerfile("copy", tagged, build_image("17"), "17")
    assert str(refused.value) == (
        f"the extension image {tagged} is not pinned by digest (@sha256:);"
        " the consumer proof builds only from pinned references"
    )


# A recording docker: each call's arguments, then the Dockerfile it was
# handed, so a row sees what the proof actually builds. A call whose
# arguments hold DOCKER_FAIL_ON exits 3, as a failed build or proof.
DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${DOCKER_LOG}"
args=("$@")
for i in "${!args[@]}"; do
  if [[ ${args[i]} == --file ]]; then
    sed 's/^/  | /' "${args[i + 1]}" >> "${DOCKER_LOG}"
  fi
done
if [[ -n ${DOCKER_FAIL_ON:-} && $* == *"${DOCKER_FAIL_ON}"* ]]; then
  exit 3
fi
"""


FAILED = 3


class Proof:
    """`pgrx-images prove`: the recipes it runs, per Postgres major."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Put a recording docker first on PATH, beside a digest record."""
        self.root = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(DOCKER)
        docker.chmod(0o755)
        self.log = self.root / "docker.log"
        self.record = self.root / "pg.json"
        self.staged = self.root / "staged" / "amd64" / "image" / "share" / "extension"
        self.staged.mkdir(parents=True)
        (self.staged / "edtf_postgres.control").write_text("control\n")
        (self.staged / "edtf_postgres--1.2.3.sql").write_text("sql\n")
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("DOCKER_LOG", str(self.log))
        monkeypatch.delenv("DOCKER_FAIL_ON", raising=False)

    def fail_on(self, needle: str) -> None:
        """Make the docker call whose arguments hold `needle` exit 3."""
        self.monkeypatch.setenv("DOCKER_FAIL_ON", needle)

    def prove(
        self, pg: str, digest: str = "sha256:" + "a" * 64, record: str | None = None
    ) -> tuple[int, str, str, list[str]]:
        """Run the proof for one major against the canon tree, in process.

        Returns:
            Its status, stdout and stderr, and the recorder's lines: each
            docker call, and under a build the Dockerfile it built,
            `  | `-led.

        """
        if record is None:
            record = f'{{"pg": "{pg}", "digest": "{digest}"}}\n'
        self.record.write_text(record)
        status = launcher.ended(
            lambda: pgrx_images.main([
                "prove",
                "--image",
                IMAGE,
                "--record",
                str(self.record),
                "--pg",
                pg,
                "--canon",
                str(CANON),
                "--staged",
                str(self.staged),
            ])
        )
        out, err = self.capfd.readouterr()
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return status, out, err, lines


@pytest.fixture
def proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> Proof:
    """Give each row its own Proof.

    Returns:
        The row's Proof.

    """
    return Proof(tmp_path, monkeypatch, capfd)


def calls_of(lines: list[str]) -> list[str]:
    """Keep the recorder's docker calls, dropping the Dockerfiles.

    Returns:
        One line per docker call.

    """
    return [ln for ln in lines if not ln.startswith("  | ")]


def test_below_18_runs_the_copy_recipe_only(proof: Proof) -> None:
    """pg17: one build, one run, and the branch says why it stops."""
    status, out, err, lines = proof.prove("17")
    assert status == 0, err
    assert out == (
        "pg17: below 18, no extension_control_path; path proof not applicable\n"
    )
    calls = calls_of(lines)
    built = [ln[4:] for ln in lines if ln.startswith("  | ")]
    assert len(calls) == COPY_CALLS, lines
    assert re.search(
        r"^buildx build --file \S+/copy\.Dockerfile --load"
        r" --tag consumer-proof:pg17 \S+$",
        calls[0],
    )
    want: list[str] = [
        f"FROM {PINNED} AS ext",
        f"FROM {build_image('17')}",
        "COPY --from=ext /lib/ /usr/lib/postgresql/17/lib/",
        "COPY --from=ext /share/extension/ /usr/share/postgresql/17/extension/",
    ]
    assert want == built
    docker_dir = (CANON / "docker").resolve()
    assert (
        f"run --rm -v {docker_dir}:/proof:ro {WRITER_MOUNT} consumer-proof:pg17"
        " bash /proof/pgrx-copy-proof.sh edtf_postgres"
    ) == calls[1]


def test_18_adds_the_path_recipe(proof: Proof) -> None:
    """pg18: the copy recipe, then the image mounted whole, as postgres."""
    status, out, err, lines = proof.prove("18")
    assert status == 0, err
    assert not out
    calls = calls_of(lines)
    built = [ln[4:] for ln in lines if ln.startswith("  | ")]
    assert len(calls) == BOTH_CALLS, lines
    assert re.search(
        r"^buildx build --file \S+/path\.Dockerfile --load"
        r" --tag consumer-path-proof:pg18 \S+$",
        calls[2],
    )
    want: list[str] = [
        f"FROM {PINNED} AS ext",
        f"FROM {build_image('18')}",
        "COPY --from=ext / /extensions/ext/",
    ]
    assert want == built[4:]
    docker_dir = (CANON / "docker").resolve()
    assert (
        f"run --rm --user postgres -v {docker_dir}:/proof:ro {WRITER_MOUNT}"
        " consumer-path-proof:pg18 bash /proof/pgrx-path-proof.sh"
    ) == calls[3]


@pytest.mark.parametrize(
    ("pg", "needle", "made"),
    [
        ("17", "copy.Dockerfile", 1),
        ("17", "pgrx-copy-proof.sh", COPY_CALLS),
        ("18", "pgrx-copy-proof.sh", COPY_CALLS),
        ("18", "path.Dockerfile", COPY_CALLS + 1),
        ("18", "pgrx-path-proof.sh", BOTH_CALLS),
    ],
)
def test_a_failed_docker_call_ends_the_proof_with_its_status(
    proof: Proof, pg: str, needle: str, made: int
) -> None:
    """No later call is made, and no below-18 line claims the proof."""
    proof.fail_on(needle)
    status, out, _err, lines = proof.prove(pg)
    assert (status, out) == (FAILED, "")
    calls = calls_of(lines)
    assert len(calls) == made, lines
    assert needle in calls[-1]


def test_a_major_with_no_build_image_builds_nothing(proof: Proof) -> None:
    """No [build] row: refused before any docker call."""
    status, _out, err, lines = proof.prove("13")
    assert status == 1
    assert err == (
        "::error::pgrx-images: pg13 has no build image in"
        f" {CANON / 'docker' / 'pgrx-base-images.toml'}\n"
    )
    assert list[str]() == lines


@pytest.mark.parametrize(
    "record",
    [
        '{"pg": "18", "digest": ""}\n',
        '{"pg": "18"}\n',
        '{"pg": "18", "digest": null}\n',
    ],
)
def test_a_record_without_a_digest_builds_nothing(proof: Proof, record: str) -> None:
    """An empty, absent or non-string digest renders no Dockerfile."""
    status, _out, err, lines = proof.prove("18", record=record)
    assert status == 1
    assert err == (
        f"::error::pgrx-images: the extension image {IMAGE}@ is not pinned by"
        " digest (@sha256:); the consumer proof builds only from pinned"
        " references\n"
    )
    assert list[str]() == lines


@pytest.mark.parametrize("record", ["[]\n", "not json\n"])
def test_a_record_that_is_not_an_object_builds_nothing(
    proof: Proof, record: str
) -> None:
    """The push step's record must be a JSON object: refused by name."""
    status, _out, err, lines = proof.prove("18", record=record)
    assert status == 1
    assert err.startswith("::error::pgrx-images: ")
    assert list[str]() == lines


def test_an_array_record_names_the_record(proof: Proof) -> None:
    """The refusal says which file was not an object."""
    _status, _out, err, _lines = proof.prove("18", record="[]\n")
    assert err == (
        f"::error::pgrx-images: the digest record {proof.record} is not an object\n"
    )


@pytest.mark.usefixtures("proof")
@pytest.mark.parametrize("name", ["pgrx-copy-proof.sh", "pgrx-path-proof.sh"])
def test_the_in_image_scripts_are_tracked(name: str) -> None:
    """What runs inside the images is files a person can read and run."""
    assert os.access(CANON / "docker" / name, os.X_OK)


def test_a_staged_tree_without_one_extension_builds_nothing(proof: Proof) -> None:
    """None or two control files in the artifact's tree: no docker call."""
    (proof.staged / "edtf_postgres.control").unlink()
    status, _out, err, lines = proof.prove("17")
    assert status == 1
    assert "holds no extension control file" in err
    assert list[str]() == lines
    (proof.staged / "a.control").write_text("")
    (proof.staged / "b.control").write_text("")
    status, _out, err, lines = proof.prove("17")
    assert status == 1
    assert "holds 2 extension control files (a, b)" in err
    assert list[str]() == lines


COPY_PROOF = CANON / "docker" / "pgrx-copy-proof.sh"


SU = """#!/usr/bin/env bash
# su postgres -c CMD
exec bash -c "$3"
"""


PSQL = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${PSQL_LOG}"
"""


class CopyProof:
    """docker/pgrx-copy-proof.sh, run for real against a planted root."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a stock postgres's directories and stub su and psql."""
        self.make_env = env
        self.root = tmp_path
        share = self.root / "usr" / "share" / "postgresql" / "17" / "extension"
        share.mkdir(parents=True)
        # The stock image's contrib control file that sorts first on 17 and
        # 18 (measured on #1439), beside the one the artifact shipped.
        (share / "amcheck.control").write_text("")
        (share / "edtf_postgres.control").write_text("")
        self.share = share
        bin_dir = self.root / "usr" / "lib" / "postgresql" / "17" / "bin"
        bin_dir.mkdir(parents=True)
        stubs = self.root / "stubs"
        stubs.mkdir()
        for path, text in (
            (bin_dir / "initdb", "#!/usr/bin/env bash\n"),
            (bin_dir / "pg_ctl", "#!/usr/bin/env bash\n"),
            (stubs / "su", SU),
            (stubs / "psql", PSQL),
        ):
            path.write_text(text)
            path.chmod(0o755)
        self.log = self.root / "psql.log"
        self.env = self.make_env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            PGRX_PROOF_ROOT=str(self.root),
            PSQL_LOG=str(self.log),
        )


@pytest.fixture
def copy_proof(tmp_path: Path, env: support.Env) -> CopyProof:
    """Give each row its own CopyProof.

    Returns:
        The row's CopyProof.

    """
    return CopyProof(tmp_path, env=env)


def test_copy_proof_creates_the_shipped_extension(copy_proof: CopyProof) -> None:
    """Create edtf_postgres, though amcheck sorts first in the destination."""
    result = run(
        ["bash", str(COPY_PROOF), "edtf_postgres"], copy_proof.root, copy_proof.env
    )
    assert result.returncode == 0, result.stderr
    want: list[str] = ["-c CREATE EXTENSION edtf_postgres;"]
    assert want == copy_proof.log.read_text().splitlines()
    assert result.stdout == "created extension edtf_postgres from the COPY recipe\n"


def test_a_copy_that_did_not_land(copy_proof: CopyProof) -> None:
    """The shipped control file is absent from the destination: refused."""
    (copy_proof.share / "edtf_postgres.control").unlink()
    result = run(
        ["bash", str(COPY_PROOF), "edtf_postgres"], copy_proof.root, copy_proof.env
    )
    assert result.returncode == 1
    assert result.stderr == (
        "::error::pgrx-copy-proof.sh: edtf_postgres: edtf_postgres.control"
        " is not under /usr/share/postgresql/*/extension; the COPY did not"
        " place the shipped extension\n"
    )
    assert not copy_proof.log.exists()
