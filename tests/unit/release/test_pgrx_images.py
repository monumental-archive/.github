"""The pgrx images' staging and consumer proof (#1381, #1439).

build-pgrx-images.yml staged the per-architecture trees and proved the
pushed image in 82 lines of inline shell with no test. The staging is
belt/release/pgrx_images.py, and so is the proof, `prove`, which renders
each recipe's Dockerfile and runs the tracked docker/pgrx-*-proof.sh.

The staging rows plant real gzip tarballs and run the helper as the
workflow does, asserting each refusal's exact `::error::` line (the
wording the inline shell had). The proof rows put a recording `docker`
first on PATH and prove against a small canon tree they plant: what it
builds, with which arguments, and the Postgres-major branch (below 18,
no path proof). The rows on the canon's own table and proof scripts are
repository rows (`tests/repo/release/test_pgrx_images.py`).
"""

import os
import re
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import findings, launcher
from belt.release import pgrx_images
from tests.support import archives

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins


# A shipped library's mode.
EXECUTABLE = 0o755

VERSION = "1.2.3"
CRATE = "crates/edtf-postgres"
THIRD_PARTY = "usr/share/licenses/edtf_postgres/THIRD-PARTY-LICENSES"


@pytest.fixture
def _named_by_command(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as the launcher does (#1934)."""
    monkeypatch.setattr(sys, "argv", ["pgrx-images"])


pytestmark = pytest.mark.usefixtures("_named_by_command")


def cell(pg: str, *, lib: bool = True, share: bool = True) -> dict[str, bytes]:
    """Lay out one cell's tarball the way the extension build ships it.

    Returns:
        Member name to bytes: the pkgroot tree, the notices beside it,
        and a file at the top, which staging must not read.

    """
    out = {
        f"usr/lib/postgresql/{pg}/lib/second-copy.so": b"no",
        "LICENSES/MIT.txt": b"the repository's own",
        "THIRD-PARTY-LICENSES/half@1.8.3/LICENSE": b"a crate's",
        "THIRD-PARTY-LICENSES/postgresql@18.7-1/copyright": b"the server's",
    }
    if lib:
        out[f"pkgroot/usr/lib/postgresql/{pg}/lib/edtf_postgres.so"] = b"elf"
    if share:
        root = f"pkgroot/usr/share/postgresql/{pg}/extension"
        out[f"{root}/edtf_postgres.control"] = b"control"
        out[f"{root}/edtf_postgres--1.2.3.sql"] = b"sql"
    return out


def plant(pg: str, arch: str, *, lib: bool = True, share: bool = True) -> str:
    """Plant one cell's tarball in the workspace, a symlink beside each file.

    Returns:
        The path the messages name, relative to the workspace.

    """
    path = Path("tarballs") / f"edtf_postgres-{VERSION}-pg{pg}-linux-{arch}.tar.gz"
    links = {}
    if lib:
        links[f"pkgroot/usr/lib/postgresql/{pg}/lib/edtf.so"] = "edtf_postgres.so"
    if share:
        links[f"pkgroot/usr/share/postgresql/{pg}/extension/edtf.sql"] = (
            "edtf_postgres--1.2.3.sql"
        )
    path.write_bytes(archives.packed(cell(pg, lib=lib, share=share), links))
    return str(path)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Work in a directory holding an empty tarballs/, as the job does.

    Returns:
        The directory.

    """
    (tmp_path / "tarballs").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def stage(pg: str, *more: str) -> int:
    """Stage one major the way the workflow step does.

    Returns:
        The command's exit status.

    """
    argv = ["stage", "--pg", pg, "--version", VERSION, "--crate-dir", CRATE, *more]
    return launcher.ended(lambda: pgrx_images.main(argv))


@pytest.mark.parametrize(
    ("more", "out"), [((), "staged"), (("--out", "elsewhere"), "elsewhere")]
)
def test_both_architectures_staged(
    workspace: Path, capfd: pytest.CaptureFixture[str], more: tuple[str, ...], out: str
) -> None:
    """The one layout, for amd64 and arm64, notices included (#3448)."""
    for arch in ("amd64", "arm64"):
        plant("17", arch)
    assert (stage("17", *more), *capfd.readouterr()) == (0, "", "")
    assert_staged(workspace / out)


def assert_staged(staged: Path) -> None:
    """Assert both architectures' image trees hold the one layout."""
    for arch in ("amd64", "arm64"):
        image = staged / arch / "image"
        found = sorted(
            str(p.relative_to(image)) for p in image.rglob("*") if not p.is_dir()
        )
        assert found == [
            "lib/edtf.so",
            "lib/edtf_postgres.so",
            "share/extension/edtf.sql",
            "share/extension/edtf_postgres--1.2.3.sql",
            "share/extension/edtf_postgres.control",
            "usr/share/licenses/edtf_postgres/LICENSES/MIT.txt",
            f"{THIRD_PARTY}/half@1.8.3/LICENSE",
            f"{THIRD_PARTY}/postgresql@18.7-1/copyright",
        ]
        so = image / "lib" / "edtf_postgres.so"
        assert stat.S_IMODE(so.stat().st_mode) == EXECUTABLE
        assert (image / "lib" / "edtf.so").is_symlink()
        assert (image / "share" / "extension" / "edtf.sql").is_symlink()


def test_staging_into_a_staged_tree_is_refused(
    workspace: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The workflow stages once into a fresh tree; an existing lib is refused."""
    for arch in ("amd64", "arm64"):
        plant("17", arch)
    (workspace / "staged" / "amd64" / "image" / "lib").mkdir(parents=True)
    with pytest.raises(FileExistsError) as refused:
        stage("17")
    assert str(refused.value) == "[Errno 17] File exists: 'staged/amd64/image/lib'"
    assert capfd.readouterr() == ("", "")


@pytest.mark.usefixtures("workspace")
@pytest.mark.parametrize(
    ("given", "named"), [("tarballs/", "tarballs"), ("./builtX//", "./builtX")]
)
def test_a_tarball_directory_named_with_a_slash(
    capfd: pytest.CaptureFixture[str], given: str, named: str
) -> None:
    """The directory is named as given, its trailing slashes alone dropped."""
    assert stage("18", "--tarballs", given) == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: missing {named}/"
        "edtf_postgres-1.2.3-pg18-linux-amd64.tar.gz"
        " — the extension build did not produce this cell\n"
    )


@pytest.mark.usefixtures("workspace")
@pytest.mark.parametrize(("built", "missing"), [("arm64", "amd64"), ("amd64", "arm64")])
def test_a_missing_tarball(
    capfd: pytest.CaptureFixture[str], built: str, missing: str
) -> None:
    """The architecture the build did not produce is named, whichever it is."""
    plant("18", built)
    assert stage("18") == 1
    assert capfd.readouterr().err == (
        "::error::pgrx-images: missing"
        f" tarballs/edtf_postgres-1.2.3-pg18-linux-{missing}.tar.gz"
        " — the extension build did not produce this cell\n"
    )


def test_a_tarball_without_lib(
    workspace: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only the second copy's lib: refused, never read (#1274)."""
    shown = plant("16", "amd64", lib=False)
    plant("16", "arm64")
    assert stage("16") == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: {shown} has no pkgroot/usr/lib/postgresql/16/lib\n"
    )
    assert not (workspace / "staged" / "amd64" / "image" / "lib").exists()


@pytest.mark.usefixtures("workspace")
def test_a_tarball_without_extension(capfd: pytest.CaptureFixture[str]) -> None:
    """No share/postgresql/<major>/extension: refused by path."""
    shown = plant("15", "amd64", share=False)
    assert stage("15") == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: {shown} has no"
        " pkgroot/usr/share/postgresql/15/extension\n"
    )


@pytest.mark.parametrize("absent", ["LICENSES", "THIRD-PARTY-LICENSES"])
def test_a_tarball_without_its_notices(
    workspace: Path, capfd: pytest.CaptureFixture[str], absent: str
) -> None:
    """A tarball lacking either directory of notices makes no image (#3448)."""
    shown = plant("17", "amd64")
    members = {k: v for k, v in cell("17").items() if not k.startswith(f"{absent}/")}
    (workspace / shown).write_bytes(archives.packed(members))
    assert stage("17") == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: {shown} has no {absent}\n"
    )


@pytest.mark.parametrize("stray", ["image/stray", "image/lib/stray.so"])
def test_a_member_named_image_is_not_shipped(workspace: Path, stray: str) -> None:
    """Only what is copied reaches the image, whatever the tarball holds (#3656)."""
    members = {**cell("17"), stray: b""}
    for arch in ("amd64", "arm64"):
        (workspace / plant("17", arch)).write_bytes(archives.packed(members))
    assert stage("17") == 0
    assert not [*(workspace / "staged").glob("*/image/**/stray*")]
    assert (workspace / "staged" / "amd64" / "tarball" / stray).is_file()


@pytest.mark.parametrize("notices", ["LICENSES", "THIRD-PARTY-LICENSES"])
@pytest.mark.parametrize(
    ("link", "target"),
    [
        ("gone", "nope"),
        ("self", "self"),
        ("loop", "."),
        ("up", ".."),
        ("file", "beside.txt"),
        ("directory", "beside"),
        ("beside/deeper", ".."),
    ],
)
def test_a_notice_that_is_a_link_is_refused_whatever_it_points_at(
    workspace: Path,
    capfd: pytest.CaptureFixture[str],
    notices: str,
    link: str,
    target: str,
) -> None:
    """What writes the notices writes no link: refused, the link named (#3783)."""
    shown = plant("17", "amd64")
    members = {
        **cell("17"),
        f"{notices}/beside.txt": b"a file",
        f"{notices}/beside/text": b"a directory's",
    }
    (workspace / shown).write_bytes(
        archives.packed(members, {f"{notices}/{link}": target})
    )
    assert stage("17") == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: {shown}: {notices}/{link} is a link;"
        " notices are files and directories alone\n"
    )


@pytest.mark.parametrize("notices", ["LICENSES", "THIRD-PARTY-LICENSES"])
@pytest.mark.parametrize("target", ["pkgroot", ".", "nope"])
def test_a_directory_of_notices_that_is_a_link_is_refused(
    workspace: Path, capfd: pytest.CaptureFixture[str], notices: str, target: str
) -> None:
    """The directory itself is held as what it holds is (#3783)."""
    shown = plant("17", "amd64")
    members = {k: v for k, v in cell("17").items() if not k.startswith(f"{notices}/")}
    (workspace / shown).write_bytes(archives.packed(members, {notices: target}))
    assert stage("17") == 1
    assert capfd.readouterr().err == (
        f"::error::pgrx-images: {shown}: {notices} is a link;"
        " notices are files and directories alone\n"
    )


def test_the_notices_are_filed_under_the_control_files_name(workspace: Path) -> None:
    """The extension is its control file's name, not the crate directory's."""
    control = "pkgroot/usr/share/postgresql/17/extension/edtf_postgres.control"
    members = cell("17")
    members[control.replace("edtf_postgres", "edtf")] = members.pop(control)
    for arch in ("amd64", "arm64"):
        (workspace / plant("17", arch)).write_bytes(archives.packed(members))
    assert stage("17") == 0
    licences = workspace / "staged" / "arm64" / "image" / "usr" / "share" / "licenses"
    assert [p.name for p in licences.iterdir()] == ["edtf"]


NOT_MAJORS_TO_REFERENCES = [
    ("build = false\n", "[build] in {t} is not a table of majors"),
    ('build = "x16"\n', "[build] in {t} is not a table of majors"),
    ("build = {16 = []}\n", "pg16's build image in {t} is not a reference"),
    ('build = {16 = ""}\n', "pg16's build image in {t} is not a reference"),
    ("build = {16 = 16}\n", "pg16's build image in {t} is not a reference"),
    ("", "pg16 has no build image in {t}"),
]


def refusal(call: Callable[[], object], capfd: pytest.CaptureFixture[str]) -> str:
    """Read the finding a step of the proof refuses with, as it is written.

    Returns:
        The refusal's lines on stderr.

    """
    with pytest.raises(findings.RefusedError) as refused:
        call()
    refused.value.write()
    return capfd.readouterr().err


@pytest.mark.parametrize(("text", "want"), NOT_MAJORS_TO_REFERENCES)
def test_a_table_that_is_not_majors_to_references(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], text: str, want: str
) -> None:
    """#1556's shrunk examples are refused by name.

    `build = false` and a row of `[]` died with a TypeError, and
    `build = "x16"` matched pg 16 as a substring before dying.
    """
    table = tmp_path / "pgrx-base-images.toml"
    table.write_text(text)
    assert refusal(lambda: pgrx_images.base_image(table, "16"), capfd) == (
        f"::error::pgrx-images: {want.format(t=table)}\n"
    )


IMAGE = "ghcr.io/example/edtf-postgres"
DIGEST = "sha256:" + "a" * 64
PINNED = f"{IMAGE}@{DIGEST}"
# The planted canon's [build] rows: a major on each side of the floor.
BASES = {
    "17": "postgres:17-bookworm@sha256:" + "b" * 64,
    "18": "postgres:18-bookworm@sha256:" + "c" * 64,
}


@pytest.mark.parametrize(
    ("image", "base", "named"),
    [
        (f"{IMAGE}:1.2.3-pg17-artifact", BASES["17"], "extension image {image}"),
        (PINNED, "postgres:17-bookworm", "base image {base}"),
    ],
)
def test_an_unpinned_reference(
    capfd: pytest.CaptureFixture[str], image: str, base: str, named: str
) -> None:
    """A tag, not a digest, in either place: refused, nothing rendered."""
    assert refusal(
        lambda: pgrx_images.consumer_dockerfile("copy", image, base, "17"), capfd
    ) == (
        f"::error::pgrx-images: the {named.format(image=image, base=base)} is not"
        " pinned by digest (@sha256:); the consumer proof builds only from"
        " pinned references\n"
    )


def test_one_control_file_names_the_extension(tmp_path: Path) -> None:
    """The stem of the one control file, SQL scripts beside it ignored."""
    (tmp_path / "edtf_postgres.control").write_text("")
    (tmp_path / "edtf_postgres--1.2.3.sql").write_text("")
    assert pgrx_images.extension_name(tmp_path) == "edtf_postgres"


def test_no_control_file(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """An artifact that ships no extension is refused by name."""
    (tmp_path / "edtf_postgres--1.2.3.sql").write_text("")
    assert refusal(lambda: pgrx_images.extension_name(tmp_path), capfd) == (
        f"::error::pgrx-images: {tmp_path} holds no extension control file; the"
        " artifact image ships no extension for the consumer proof to create\n"
    )


def test_two_control_files(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """Two control files: the proof cannot tell which it is proving."""
    (tmp_path / "edtf_postgres.control").write_text("")
    (tmp_path / "amcheck.control").write_text("")
    assert refusal(lambda: pgrx_images.extension_name(tmp_path), capfd) == (
        f"::error::pgrx-images: {tmp_path} holds 2 extension control files"
        " (amcheck, edtf_postgres); the consumer proof creates the one extension"
        " the artifact image ships and cannot tell which\n"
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


class Proved(NamedTuple):
    """How a proof ended, what it said, and what docker was asked."""

    status: int
    out: str
    err: str
    calls: list[str]
    built: list[str]


class Proof:
    """A job's directory with all `pgrx-images prove` reads, and its docker."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant the canon's table, a staged tree and the recording docker."""
        self.capfd = capfd
        self.canon = root / "canon"
        table = self.canon / "docker" / "pgrx-base-images.toml"
        table.parent.mkdir(parents=True)
        rows = (f'"{pg}" = "{ref}"\n' for pg, ref in BASES.items())
        table.write_text("[build]\n" + "".join(rows))
        self.staged = root / "staged"
        self.staged.mkdir()
        (self.staged / "edtf_postgres.control").write_text("control\n")
        self.record = root / "pg.json"
        self.log = root / "docker.log"
        docker = store.plant(root / "bin" / "docker", DOCKER)
        monkeypatch.setenv("PATH", f"{docker.parent}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("DOCKER_LOG", str(self.log))
        monkeypatch.chdir(root)

    def prove(self, pg: str, record: str = f'{{"digest": "{DIGEST}"}}') -> Proved:
        """Run the proof for one major, the canon named as the workflow does.

        Returns:
            Its status, stdout and stderr, each docker call it made, and
            the lines of the Dockerfiles it built, in order.

        """
        self.record.write_text(record)
        argv = ["prove", "--image", IMAGE, "--record", str(self.record), "--pg", pg]
        argv += ["--canon", "canon", "--staged", str(self.staged)]
        status = launcher.ended(lambda: pgrx_images.main(argv))
        out, err = self.capfd.readouterr()
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        calls = [ln for ln in lines if not ln.startswith("  | ")]
        built = [ln[4:] for ln in lines if ln.startswith("  | ")]
        return Proved(status, out, err, calls, built)

    def mounts(self) -> str:
        """Name what each proof container is given: absolute, read-only.

        Returns:
            docker run's arguments: the proof scripts, then the writers
            they source (#1660, #1934, #1986).

        """
        return (
            f"-v {self.canon}/docker:/proof:ro"
            f" -v {self.canon}/mise/findings.sh:/opt/org/findings.sh:ro"
            f" -v {self.canon}/mise/workflow-command.sh:/opt/org/workflow-command.sh:ro"
            " -e ORG_FINDINGS_WRITER=/opt/org/findings.sh"
        )


@pytest.fixture
def proof(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Proof:
    """Give each row its own Proof.

    Returns:
        The row's Proof.

    """
    return Proof(tmp_path, monkeypatch, capfd, store)


def test_below_18_runs_the_copy_recipe_only(proof: Proof) -> None:
    """pg17: one build, one run, and the branch says why it stops."""
    status, out, err, calls, built = proof.prove("17")
    assert (status, err) == (0, "")
    assert out == (
        "pg17: below 18, no extension_control_path; path proof not applicable\n"
    )
    build, run = calls
    assert re.fullmatch(
        r"buildx build --file (\S+)/copy\.Dockerfile --load"
        r" --tag consumer-proof:pg17 \1",
        build,
    )
    assert run == (
        f"run --rm {proof.mounts()} consumer-proof:pg17"
        " bash /proof/pgrx-copy-proof.sh edtf_postgres"
    )
    assert built == [
        f"FROM {PINNED} AS ext",
        f"FROM {BASES['17']}",
        "COPY --from=ext /lib/ /usr/lib/postgresql/17/lib/",
        "COPY --from=ext /share/extension/ /usr/share/postgresql/17/extension/",
        "COPY --from=ext /usr/share/licenses/ /usr/share/licenses/",
    ]


def test_18_adds_the_path_recipe(proof: Proof) -> None:
    """pg18: the copy recipe, then the image mounted whole, as postgres."""
    status, out, err, calls, built = proof.prove("18")
    assert (status, out, err) == (0, "", "")
    copy_build, copy_run, path_build, path_run = calls
    assert "/copy.Dockerfile " in copy_build
    assert copy_run == (
        f"run --rm {proof.mounts()} consumer-proof:pg18"
        " bash /proof/pgrx-copy-proof.sh edtf_postgres"
    )
    assert re.fullmatch(
        r"buildx build --file (\S+)/path\.Dockerfile --load"
        r" --tag consumer-path-proof:pg18 \1",
        path_build,
    )
    assert path_run == (
        f"run --rm --user postgres {proof.mounts()} consumer-path-proof:pg18"
        " bash /proof/pgrx-path-proof.sh"
    )
    assert built == [
        f"FROM {PINNED} AS ext",
        f"FROM {BASES['18']}",
        "COPY --from=ext /lib/ /usr/lib/postgresql/18/lib/",
        "COPY --from=ext /share/extension/ /usr/share/postgresql/18/extension/",
        "COPY --from=ext /usr/share/licenses/ /usr/share/licenses/",
        f"FROM {PINNED} AS ext",
        f"FROM {BASES['18']}",
        "COPY --from=ext / /extensions/ext/",
    ]


@pytest.mark.parametrize(
    ("pg", "needle", "made"),
    [
        ("17", "copy.Dockerfile", 1),
        ("17", "pgrx-copy-proof.sh", 2),
        ("18", "pgrx-copy-proof.sh", 2),
        ("18", "path.Dockerfile", 3),
        ("18", "pgrx-path-proof.sh", 4),
    ],
)
def test_a_failed_docker_call_ends_the_proof_with_its_status(
    proof: Proof, monkeypatch: pytest.MonkeyPatch, pg: str, needle: str, made: int
) -> None:
    """No later call is made, and no below-18 line claims the proof."""
    monkeypatch.setenv("DOCKER_FAIL_ON", needle)
    status, out, err, calls, _built = proof.prove(pg)
    assert (status, out, err) == (FAILED, "", "")
    assert len(calls) == made
    assert needle in calls[-1]


def refused_before_docker(message: str) -> Proved:
    """Say how a refused proof ends.

    Returns:
        Status 1, the one error line, and no docker call.

    """
    return Proved(1, "", f"::error::pgrx-images: {message}\n", [], [])


def test_a_major_with_no_build_image_builds_nothing(proof: Proof) -> None:
    """No [build] row: refused before any docker call."""
    assert proof.prove("13") == refused_before_docker(
        "pg13 has no build image in canon/docker/pgrx-base-images.toml"
    )


@pytest.mark.parametrize("pg", ["latest", "17.2"])
def test_a_major_that_is_none_builds_nothing(proof: Proof, pg: str) -> None:
    """A row the table holds under no major is refused by name (#3656)."""
    table = proof.canon / "docker" / "pgrx-base-images.toml"
    table.write_text(f'[build]\n"{pg}" = "{BASES["18"]}"\n')
    assert proof.prove(pg) == refused_before_docker(f"{pg!r} is not a Postgres major")


@pytest.mark.parametrize("record", ['{"digest": ""}', "{}", '{"digest": null}'])
def test_a_record_without_a_digest_builds_nothing(proof: Proof, record: str) -> None:
    """An empty, absent or non-string digest renders no Dockerfile."""
    assert proof.prove("18", record) == refused_before_docker(
        f"the extension image {IMAGE}@ is not pinned by digest (@sha256:);"
        " the consumer proof builds only from pinned references"
    )


@pytest.mark.parametrize(
    ("record", "why"),
    [
        ("[]", "the document is not an object"),
        ("not json", "Expecting value: line 1 column 1 (char 0)"),
    ],
)
def test_a_record_that_is_not_an_object_builds_nothing(
    proof: Proof, record: str, why: str
) -> None:
    """The push step's record must be a JSON object: the refusal names it."""
    assert proof.prove("18", record) == refused_before_docker(f"{proof.record}: {why}")


def test_a_table_that_is_not_toml_builds_nothing(proof: Proof) -> None:
    """The base-image table must decode: the refusal names it."""
    table = proof.canon / "docker" / "pgrx-base-images.toml"
    table.write_text("[build")
    assert proof.prove("18") == refused_before_docker(
        "canon/docker/pgrx-base-images.toml: Expected ']' at the end of a table"
        " declaration (at end of document)"
    )


def test_a_table_that_is_not_there_builds_nothing(proof: Proof) -> None:
    """A canon with no base-image table is refused by name, not a traceback."""
    table = proof.canon / "docker" / "pgrx-base-images.toml"
    table.unlink()
    named = "canon/docker/pgrx-base-images.toml"
    assert proof.prove("18") == refused_before_docker(
        f"{named}: [Errno 2] No such file or directory: '{named}'"
    )


def test_a_staged_tree_without_an_extension_builds_nothing(proof: Proof) -> None:
    """No control file in the artifact's tree: no docker call."""
    (proof.staged / "edtf_postgres.control").unlink()
    assert proof.prove("17") == refused_before_docker(
        f"{proof.staged} holds no extension control file; the artifact image"
        " ships no extension for the consumer proof to create"
    )


# Each verb's arguments, every one required: dropping any is a usage
# error naming it, before anything is read.
VERBS = {
    "stage": ["--version", "1", "--crate-dir", "c", "--pg", "17"],
    "prove": [
        "--image",
        "i",
        "--record",
        "r",
        "--pg",
        "17",
        "--canon",
        "c",
        "--staged",
        "s",
    ],
}


def usage_error(
    argv: list[str], capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> str:
    """Run the command into a usage error.

    Returns:
        The last line it writes, the error itself.

    """
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        pgrx_images.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    return err.splitlines()[-1]


@pytest.mark.parametrize(
    ("verb", "dropped"),
    [(verb, i) for verb, argv in VERBS.items() for i in range(0, len(argv), 2)],
)
def test_every_argument_is_required(
    verb: str,
    dropped: int,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A verb without one of its arguments names it and does nothing."""
    argv = VERBS[verb]
    rest = argv[:dropped] + argv[dropped + 2 :]
    assert usage_error([verb, *rest], capfd, monkeypatch) == (
        f"belt pgrx-images {verb}: error:"
        f" the following arguments are required: {argv[dropped]}"
    )


def test_a_verb_is_required(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No verb: a usage error naming the missing verb."""
    assert usage_error([], capfd, monkeypatch) == (
        "belt pgrx-images: error: the following arguments are required: verb"
    )
