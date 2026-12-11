"""The pgrx images' staging and refusals, out of the workflow (#1381).

build-pgrx-images.yml staged the per-architecture trees and proved the
pushed image in 82 lines of inline shell with no test. The staging is
belt/release/pgrx_images.py, and so is the proof, `prove`, which renders
each recipe's Dockerfile and runs the tracked docker/pgrx-*-proof.sh.

The staging rows plant real gzip tarballs and run the helper as the
workflow does, asserting each refusal's exact `::error::` line (the
wording the inline shell had). The rows that read the canon's tree,
the base-image table and the proof against it, are repository rows
(`tests/repo/release/test_pgrx_images.py`).
"""

import io
import stat
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt.release import pgrx_images

if TYPE_CHECKING:
    from collections.abc import Callable


# A shipped library's mode.
EXECUTABLE = 0o755

VERSION = "1.2.3"
CRATE = "crates/edtf-postgres"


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


def tarball(path: Path, members: dict[str, bytes], links: dict[str, str]) -> None:
    """Write a gzip tarball with the given files and symlinks.

    Each file is 0755 when its name ends in `.so`, else 0644.

    """
    with tarfile.open(path, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".so") else 0o644
            tar.addfile(info, io.BytesIO(data))
        for name, target in links.items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)


def cell(pg: str, *, lib: bool = True, share: bool = True) -> dict[str, bytes]:
    """Lay out one cell's tarball the way the extension build ships it.

    Returns:
        Member name to bytes: the pkgroot tree, and the tarball's second
        copy at the top (going away, #1274), which staging must not read.

    """
    out = {f"usr/lib/postgresql/{pg}/lib/second-copy.so": b"no"}
    if lib:
        out[f"pkgroot/usr/lib/postgresql/{pg}/lib/edtf_postgres.so"] = b"elf"
    if share:
        root = f"pkgroot/usr/share/postgresql/{pg}/extension"
        out[f"{root}/edtf_postgres.control"] = b"control"
        out[f"{root}/edtf_postgres--1.2.3.sql"] = b"sql"
    return out


class Stage:
    """`pgrx_images.py stage`: every branch, messages asserted."""

    def __init__(self, tmp_path: Path) -> None:
        """Make a workspace with a tarballs/ directory, removed after."""
        self.root = tmp_path
        (self.root / "tarballs").mkdir()

    def plant(self, pg: str, arch: str, **kw: bool) -> str:
        """Plant one cell's tarball.

        Returns:
            The path the messages name, relative to the workspace.

        """
        name = f"edtf_postgres-{VERSION}-pg{pg}-linux-{arch}.tar.gz"
        links = {}
        if kw.pop("link", False):
            links[f"pkgroot/usr/lib/postgresql/{pg}/lib/edtf.so"] = "edtf_postgres.so"
            links[f"pkgroot/usr/share/postgresql/{pg}/extension/edtf.control"] = (
                "edtf_postgres.control"
            )
        tarball(self.root / "tarballs" / name, cell(pg, **kw), links)
        return f"tarballs/{name}"


@pytest.fixture
def stage_state(tmp_path: Path) -> Stage:
    """Give each row its own Stage.

    Returns:
        The row's Stage.

    """
    return Stage(tmp_path)


def test_both_architectures_staged(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The one layout, for amd64 and arm64, from pkgroot only."""
    for arch in ("amd64", "arm64"):
        stage_state.plant("17", arch, link=True)
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "17",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    )
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert_staged(stage_state.root / "staged")


def assert_staged(staged: Path) -> None:
    """Assert both architectures' image trees hold the one layout."""
    for arch in ("amd64", "arm64"):
        image = staged / arch / "image"
        found = sorted(
            str(p.relative_to(image)) for p in image.rglob("*") if not p.is_dir()
        )
        want: list[str] = [
            "lib/edtf.so",
            "lib/edtf_postgres.so",
            "share/extension/edtf.control",
            "share/extension/edtf_postgres--1.2.3.sql",
            "share/extension/edtf_postgres.control",
        ]
        assert want == found
        so = image / "lib" / "edtf_postgres.so"
        assert stat.S_IMODE(so.stat().st_mode) == EXECUTABLE
        assert (image / "lib" / "edtf.so").is_symlink()
        assert (image / "share" / "extension" / "edtf.control").is_symlink()


def test_staging_into_a_staged_tree_is_refused(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The workflow stages once into a fresh tree; an existing lib is refused."""
    for arch in ("amd64", "arm64"):
        stage_state.plant("17", arch)
    (stage_state.root / "staged" / "amd64" / "image" / "lib").mkdir(parents=True)
    monkeypatch.chdir(stage_state.root)
    with pytest.raises(FileExistsError) as refused:
        pgrx_images.main([
            "stage",
            "--pg",
            "17",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    _out, err = capfd.readouterr()
    assert (str(refused.value), err) == (
        "[Errno 17] File exists: 'staged/amd64/image/lib'",
        "",
    )


@pytest.mark.parametrize(
    ("given", "named"), [("tarballs/", "tarballs"), ("./builtX//", "./builtX")]
)
def test_a_tarball_directory_named_with_a_slash(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    given: str,
    named: str,
) -> None:
    """The directory is named as given, its trailing slashes alone dropped."""
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "18",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
            "--tarballs",
            given,
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        f"::error::pgrx-images: missing {named}/"
        "edtf_postgres-1.2.3-pg18-linux-amd64.tar.gz"
        " — the extension build did not produce this cell\n"
    )


def test_a_missing_tarball(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No amd64 tarball: the build did not produce the cell."""
    stage_state.plant("18", "arm64")
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "18",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "::error::pgrx-images: missing"
        " tarballs/edtf_postgres-1.2.3-pg18-linux-amd64.tar.gz"
        " — the extension build did not produce this cell\n"
    )


def test_a_missing_second_architecture(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """amd64 stages, arm64 is missing and named."""
    stage_state.plant("18", "amd64")
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "18",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "::error::pgrx-images: missing"
        " tarballs/edtf_postgres-1.2.3-pg18-linux-arm64.tar.gz"
        " — the extension build did not produce this cell\n"
    )


def test_a_tarball_without_lib(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Only the second copy's lib: refused, never read (#1274)."""
    shown = stage_state.plant("16", "amd64", lib=False)
    stage_state.plant("16", "arm64")
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "16",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert (
        f"::error::pgrx-images: {shown} has no pkgroot/usr/lib/postgresql/16/lib\n"
    ) == err
    image_lib = stage_state.root / "staged" / "amd64" / "image" / "lib"
    assert not image_lib.exists()


def test_a_tarball_without_extension(
    stage_state: Stage,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No share/postgresql/<major>/extension: refused by path."""
    shown = stage_state.plant("15", "amd64", share=False)
    monkeypatch.chdir(stage_state.root)
    status = launcher.ended(
        lambda: pgrx_images.main([
            "stage",
            "--pg",
            "15",
            "--version",
            VERSION,
            "--crate-dir",
            CRATE,
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert (
        f"::error::pgrx-images: {shown} has no"
        f" pkgroot/usr/share/postgresql/15/extension\n"
    ) == err


A_TABLE_THAT_IS_NOT_MAJORS_TO_REFERENCES_ROWS = [
    ("build = false\n", "[build] in {t} is not a table of majors"),
    ('build = "x16"\n', "[build] in {t} is not a table of majors"),
    ("build = {16 = []}\n", "pg16's build image in {t} is not a reference"),
    ('build = {16 = ""}\n', "pg16's build image in {t} is not a reference"),
    ("build = {16 = 16}\n", "pg16's build image in {t} is not a reference"),
    ("", "pg16 has no build image in {t}"),
]


def refusal(call: Callable[[], object]) -> str:
    """Name the reason a step of the proof refuses.

    Returns:
        The refusal's text.

    """
    with pytest.raises(findings.RefusedError) as refused:
        call()
    return str(refused.value)


@pytest.mark.parametrize(
    ("text", "want"), A_TABLE_THAT_IS_NOT_MAJORS_TO_REFERENCES_ROWS
)
def test_a_table_that_is_not_majors_to_references(text: str, want: str) -> None:
    """#1556's shrunk examples are refused by name.

    `build = false` and a row of `[]` died with a TypeError, and
    `build = "x16"` matched pg 16 as a substring before dying.
    """
    with tempfile.TemporaryDirectory() as tmp:
        table = Path(tmp) / "pgrx-base-images.toml"
        table.write_text(text)
        assert refusal(lambda: pgrx_images.base_image(table, "16")) == want.format(
            t=table
        )


IMAGE = "ghcr.io/example/edtf-postgres"
PINNED = IMAGE + "@sha256:" + "a" * 64


def test_an_unpinned_base_image() -> None:
    """A stock postgres by tag: refused, nothing rendered."""
    assert refusal(
        lambda: pgrx_images.consumer_dockerfile(
            "path", PINNED, "postgres:18-bookworm", "18"
        )
    ) == (
        "the base image postgres:18-bookworm is not pinned by digest"
        " (@sha256:); the consumer proof builds only from pinned references"
    )


class ExtensionName:
    """`extension_name`: the one shipped extension (#1439)."""

    def __init__(self, tmp_path: Path) -> None:
        """Make an empty staged share/extension tree, removed after."""
        self.tree = tmp_path


@pytest.fixture
def extension_name_state(tmp_path: Path) -> ExtensionName:
    """Give each row its own ExtensionName.

    Returns:
        The row's ExtensionName.

    """
    return ExtensionName(tmp_path)


def test_one_control_file_names_the_extension(
    extension_name_state: ExtensionName,
) -> None:
    """The stem of the one control file, SQL scripts beside it ignored."""
    tree = extension_name_state.tree
    (tree / "edtf_postgres.control").write_text("")
    (tree / "edtf_postgres--1.2.3.sql").write_text("")
    assert pgrx_images.extension_name(tree) == "edtf_postgres"


def test_no_control_file(extension_name_state: ExtensionName) -> None:
    """An artifact that ships no extension is refused by name."""
    tree = extension_name_state.tree
    (tree / "edtf_postgres--1.2.3.sql").write_text("")
    assert refusal(lambda: pgrx_images.extension_name(tree)) == (
        f"{tree} holds no extension control file; the artifact image ships"
        " no extension for the consumer proof to create"
    )


def test_two_control_files(extension_name_state: ExtensionName) -> None:
    """Two control files: the proof cannot tell which it is proving."""
    tree = extension_name_state.tree
    (tree / "edtf_postgres.control").write_text("")
    (tree / "amcheck.control").write_text("")
    assert refusal(lambda: pgrx_images.extension_name(tree)) == (
        f"{tree} holds 2 extension control files (amcheck, edtf_postgres);"
        " the consumer proof creates the one extension the artifact image"
        " ships and cannot tell which"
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
