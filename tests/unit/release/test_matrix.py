"""Table tests for the release matrices' one derivation (#1385).

One row per branch: each known target's runner, each refusal with its
message asserted whole, and the canon's and release-lab's real requests,
whose expected outputs and notices in tests/testdata/release/matrix are
what the shell these modes replaced printed for the same request
against the same mapping. The requests are the ones recorded runs made:

- stele publish run 44161784819, job 134317322844 (go-binary targets);
- release-lab v0.28.4 publish run 43806579916: jobs 133098667199
  (rust-binary targets), 133098667244 (pgrx-extension majors) and
  133100778135 (pgrx-images majors);
- canon base-attest run 43879280295, job 133340507721 (the base set).

The mapping beside them is a frozen copy of docker/pgrx-base-images.toml
as those runs read it, and RECORDED_IMAGES the hosted images they ran on,
so a Renovate roll of either live file moves nothing here. The row on the
live image table (#3381) reads it as the modes do.
"""

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_table, launcher
from belt.release import matrix, targets

if TYPE_CHECKING:
    from tests.support.workflow_command import Runner

TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release" / "matrix"
MAPPING = str(TESTDATA / "pgrx-base-images.toml")

NOTHING = "a release that builds nothing is not a release"
NO_IMAGE = "has no digest-pinned base image in docker/pgrx-base-images.toml"
GO_HINT = "canon targets only (<goos>-<goarch>)"
RECORDED_IMAGES = {
    "linux-x64": "ubuntu-24.04",
    "linux-arm64": "ubuntu-24.04-arm",
    "macos-x64": "macos-15-intel",
    "macos-arm64": "macos-15",
    "windows-x64": "windows-2025",
}


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["matrix"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise", "runner")


@pytest.fixture
def _recorded_images(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hand the modes the images the recorded runs ran on."""
    monkeypatch.setattr(gate_table, "images", lambda: RECORDED_IMAGES)


def recorded(name: str) -> tuple[str, str]:
    """Read what the shell printed for a recorded request.

    Returns:
        The output lines and the notice lines, as text.

    """
    notices = TESTDATA / f"{name}.notices"
    return (
        (TESTDATA / f"{name}.outputs").read_text(),
        notices.read_text() if notices.exists() else "",
    )


class Rows:
    """Shared assertions and fixtures."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def mapping(self, text: str) -> str:
        """Write a mapping into a temporary directory.

        Returns:
            Its path.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        path = Path(tmp) / "pgrx-base-images.toml"
        path.write_text(text)
        return str(path)


@pytest.fixture
def rows_state(tmp_path: Path) -> Rows:
    """Give each row its own Rows.

    Returns:
        The row's Rows.

    """
    return Rows(tmp_path)


def refused(
    argv: tuple[str, ...],
    message: str,
    *,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """Assert a run refuses with exactly `message` and no outputs."""
    status = launcher.ended(lambda: matrix.main([*argv]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (1, "", message + "\n")


def assert_recorded(
    name: str, *argv: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Assert a mode writes a recorded request's outputs, and prints its notices."""
    outputs, notices = recorded(name)
    status = launcher.ended(lambda: matrix.main([*argv]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (0, outputs, notices)


@pytest.mark.usefixtures("_recorded_images")
def test_stele_go_binary(capfd: pytest.CaptureFixture[str], runner: Runner) -> None:
    """Stele's four Go targets."""
    assert_recorded(
        "stele-go-binary",
        "targets",
        "go-binary",
        "linux-amd64,linux-arm64,darwin-amd64,darwin-arm64",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.usefixtures("_recorded_images")
def test_release_lab_rust_binary(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Release-lab's four Rust targets."""
    assert_recorded(
        "lab-rust-binary",
        "targets",
        "rust-binary",
        "x86_64-unknown-linux-musl,aarch64-unknown-linux-musl,"
        "x86_64-apple-darwin,aarch64-apple-darwin",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.usefixtures("_recorded_images")
def test_release_lab_pgrx_extension(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Release-lab's five majors, ten legs, and the glibc floor."""
    assert_recorded(
        "lab-pgrx-extension",
        "pgrx-extension",
        MAPPING,
        "14,15,16,17,18",
        capfd=capfd,
        runner=runner,
    )


def test_release_lab_pgrx_images(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Release-lab's five image majors; the step printed no notices."""
    assert_recorded(
        "lab-pgrx-images", "pgrx-images", "14,15,16,17,18", capfd=capfd, runner=runner
    )


def test_canon_base_attest(capfd: pytest.CaptureFixture[str], runner: Runner) -> None:
    """The canon's ten pinned bases, build then smoke."""
    assert_recorded(
        "canon-base-attest", "base-images", MAPPING, capfd=capfd, runner=runner
    )


# Each target and the runner the recorded runs' images give it.
RUNNERS = (
    ("go-binary", "linux-amd64", "ubuntu-24.04"),
    ("go-binary", "linux-arm64", "ubuntu-24.04-arm"),
    ("go-binary", "darwin-amd64", "macos-15-intel"),
    ("go-binary", "darwin-arm64", "macos-15"),
    ("rust-binary", "x86_64-unknown-linux-musl", "ubuntu-24.04"),
    ("rust-binary", "aarch64-unknown-linux-musl", "ubuntu-24.04-arm"),
    ("rust-binary", "x86_64-apple-darwin", "macos-15-intel"),
    ("rust-binary", "aarch64-apple-darwin", "macos-15"),
    ("rust-binary", "x86_64-pc-windows-msvc", "windows-2025"),
)


@pytest.mark.parametrize(("cls", "target", "image"), RUNNERS)
@pytest.mark.usefixtures("_recorded_images")
def test_each_known_target_runs_on_its_runner(
    cls: str,
    target: str,
    image: str,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """One row per table entry, outputs and notice whole."""
    cell = f'{{"target":"{target}","runner":"{image}"}}'
    status = launcher.ended(lambda: matrix.main(["targets", cls, target]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        f'matrix={{"include":[{cell}]}}\nexpected=["{target}"]\n',
        f"::notice::will build {target} on {image}\n",
    )


def test_the_tables_hold_exactly_the_canon_targets() -> None:
    """A table row with no runner row above is a target with no test."""
    tables = {cls: set(targets.TARGETS[cls][0]) for cls in targets.TARGETS}
    rows: dict[str, set[str]] = {}
    for cls, target, _ in RUNNERS:
        rows.setdefault(cls, set()).add(target)
    assert tables == rows


@pytest.mark.usefixtures("_recorded_images")
def test_oci_image_builds_each_arch_on_its_own_hardware(
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The whole output: amd64 first, each arch with its musl target."""
    amd = (
        '{"arch":"amd64","runner":"ubuntu-24.04","target":"x86_64-unknown-linux-musl"}'
    )
    arm = (
        '{"arch":"arm64","runner":"ubuntu-24.04-arm",'
        '"target":"aarch64-unknown-linux-musl"}'
    )
    status = launcher.ended(lambda: matrix.main(["oci-image"]))
    out, err = runner.outputs(), capfd.readouterr().err
    notices = (
        "::notice::will build amd64 on ubuntu-24.04\n"
        "::notice::will build arm64 on ubuntu-24.04-arm\n"
    )
    assert (status, out, err) == (0, f'matrix={{"include":[{amd},{arm}]}}\n', notices)


# Each target, and the platform whose image it is built on.
GO_PLATFORMS = {
    "linux-amd64": "linux-x64",
    "linux-arm64": "linux-arm64",
    "darwin-amd64": "macos-x64",
    "darwin-arm64": "macos-arm64",
}
RUST_PLATFORMS = {
    "x86_64-unknown-linux-musl": "linux-x64",
    "aarch64-unknown-linux-musl": "linux-arm64",
    "x86_64-apple-darwin": "macos-x64",
    "aarch64-apple-darwin": "macos-arm64",
    "x86_64-pc-windows-msvc": "windows-x64",
}
ARCH_PLATFORMS = {"amd64": "linux-x64", "arm64": "linux-arm64"}


@pytest.mark.parametrize(
    ("argv", "key", "platforms"),
    [
        (("targets", "go-binary", ",".join(GO_PLATFORMS)), "target", GO_PLATFORMS),
        (
            ("targets", "rust-binary", ",".join(RUST_PLATFORMS)),
            "target",
            RUST_PLATFORMS,
        ),
        (("pgrx-extension", MAPPING, "18"), "arch", ARCH_PLATFORMS),
        (("oci-image",), "arch", ARCH_PLATFORMS),
    ],
    ids=["go-binary", "rust-binary", "pgrx-extension", "oci-image"],
)
def test_every_release_runner_is_the_image_of_its_platform(
    argv: tuple[str, ...],
    key: str,
    platforms: dict[str, str],
    runner: Runner,
) -> None:
    """Every leg runs on the tracked table's image, the gate's own (#3381)."""
    images = gate_table.images()
    assert launcher.ended(lambda: matrix.main([*argv])) == 0
    line = runner.outputs().splitlines()[0]
    planned = decoded.as_object(
        decoded.load_json(line.removeprefix("matrix=").encode()), "matrix"
    )
    cells = [
        decoded.as_object(cell, "include[]")
        for cell in decoded.as_array(planned["include"], "include")
    ]
    assert [(cell[key], cell["runner"]) for cell in cells] == [
        (name, images[platform]) for name, platform in platforms.items()
    ]


def test_an_empty_request_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Nothing requested, after spaces and the first line."""
    for cls in ("go-binary", "rust-binary"):
        for request in ("", "  ", "\nlinux-amd64"):
            refused(
                ("targets", cls, request),
                f"::error::matrix: no targets requested — {NOTHING}",
                capfd=capfd,
                runner=runner,
            )


def test_an_unknown_go_target_names_the_go_form(
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The Go hint names the target form."""
    refused(
        ("targets", "go-binary", "linux-amd64,plan9-386"),
        f"::error::matrix: unknown target plan9-386; {GO_HINT}",
        capfd=capfd,
        runner=runner,
    )


def test_an_unknown_rust_target_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The Rust hint is bare."""
    refused(
        ("targets", "rust-binary", "x86_64-pc-windows-gnu"),
        "::error::matrix: unknown target x86_64-pc-windows-gnu; canon targets only",
        capfd=capfd,
        runner=runner,
    )


def test_another_class_target_is_unknown(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The tables are per class: a Go target is no Rust target."""
    refused(
        ("targets", "rust-binary", "linux-amd64"),
        "::error::matrix: unknown target linux-amd64; canon targets only",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize("asked", [",linux-amd64", "linux-amd64,,darwin-arm64", ","])
def test_an_empty_field_is_an_unknown_target(
    asked: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A leading or inner empty field is kept, and refused."""
    refused(
        ("targets", "go-binary", asked),
        f"::error::matrix: unknown target ; {GO_HINT}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize(
    "asked", ["linux-amd64,linux-amd64", "linux-amd64, linux-amd64,"]
)
def test_a_duplicate_is_refused(
    asked: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The same target twice, spaced or not."""
    refused(
        ("targets", "go-binary", asked),
        "::error::matrix: duplicate target requested",
        capfd=capfd,
        runner=runner,
    )


def test_an_unknown_target_is_named_before_a_duplicate(
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The shell checked every target before counting duplicates."""
    refused(
        ("targets", "go-binary", "linux-amd64,linux-amd64,plan9-386"),
        f"::error::matrix: unknown target plan9-386; {GO_HINT}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize(
    "asked",
    [
        " linux-amd64 ",
        "linux-amd64,",
        "linux-amd64\ndarwin-arm64",
        "linux-amd64\ndarwin-arm64\nlinux-arm64",
    ],
)
def test_the_request_splits_as_the_shell_split_it(asked: str, runner: Runner) -> None:
    """Spaces removed, one trailing comma dropped, the first line only."""
    code = launcher.ended(lambda: matrix.main(["targets", "go-binary", asked]))
    out = runner.outputs()
    assert code == 0
    assert 'expected=["linux-amd64"]\n' in out


def test_the_order_requested_is_the_order_planned(
    runner: Runner,
) -> None:
    """No sorting: the caller's order is the matrix's."""
    matrix.main(["targets", "go-binary", "darwin-arm64,linux-amd64"])
    out = runner.outputs()
    assert 'expected=["darwin-arm64","linux-amd64"]\n' in out


@pytest.mark.parametrize("asked", ["", " "])
def test_pgrx_extension_an_empty_request_is_refused(
    asked: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Nothing requested."""
    refused(
        ("pgrx-extension", MAPPING, asked),
        f"::error::matrix: no PG majors requested — {NOTHING}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize("major", ["13", "19"])
def test_a_major_with_no_pinned_base_image_is_refused(
    major: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A major the mapping does not carry, numeric or not."""
    refused(
        ("pgrx-extension", MAPPING, f"14,{major}"),
        f"::error::matrix: pg{major} {NO_IMAGE}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize("major", ["x", "pg14", ""])
def test_a_non_numeric_major_is_refused(
    major: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A field that is not a number is named as such, not as unpinned."""
    refused(
        ("pgrx-extension", MAPPING, f"{major},14"),
        f"::error::matrix: {major} is not a PG major",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize(
    "text",
    [
        '[build]\n"14" = "a@sha256:1"\n[smoke]\n',
        '[build]\n[smoke]\n"14" = "a@sha256:1"\n',
        '[build]\n"14" = ""\n[smoke]\n"14" = "a@sha256:1"\n',
        '[smoke]\n"14" = "a@sha256:1"\n',
    ],
)
def test_a_major_pinned_for_one_role_only_is_refused(
    rows_state: Rows, text: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Both a build and a smoke image, or no plan."""
    refused(
        ("pgrx-extension", rows_state.mapping(text), "14"),
        f"::error::matrix: pg14 {NO_IMAGE}",
        capfd=capfd,
        runner=runner,
    )


def test_pgrx_extension_a_duplicate_is_refused(
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The same major twice."""
    refused(
        ("pgrx-extension", MAPPING, "16,17,16"),
        "::error::matrix: duplicate PG major requested",
        capfd=capfd,
        runner=runner,
    )


def test_a_duplicate_is_named_before_an_unpinned_major(
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The request's own rules run before the mapping's pins (#1531)."""
    refused(
        ("pgrx-extension", MAPPING, "16,13,16"),
        "::error::matrix: duplicate PG major requested",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.usefixtures("_recorded_images")
def test_each_major_builds_on_both_arches(
    rows_state: Rows, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Two legs per major, amd64 first, both images on each."""
    mapping = rows_state.mapping(
        '[build]\n"16" = "b@sha256:1"\n[smoke]\n"16" = "s@sha256:2"\n'
        '[floor]\nglibc = "2.36"\n'
    )
    images = '"build":"b@sha256:1","smoke":"s@sha256:2"'
    amd = f'{{"pg":"16","arch":"amd64","runner":"ubuntu-24.04",{images}}}'
    arm = f'{{"pg":"16","arch":"arm64","runner":"ubuntu-24.04-arm",{images}}}'
    outputs = (
        f'matrix={{"include":[{amd},{arm}]}}\n'
        'expected=["16-amd64","16-arm64"]\nfloor=2.36\n'
    )
    notices = (
        "::notice::will build pg16 on ubuntu-24.04\n"
        "::notice::will build pg16 on ubuntu-24.04-arm\n"
    )
    status = launcher.ended(lambda: matrix.main(["pgrx-extension", mapping, "16"]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (0, outputs, notices)


def test_a_mapping_with_no_floor_prints_null(rows_state: Rows, runner: Runner) -> None:
    """Jq's `-r .floor.glibc` printed null; the floor check is the build's."""
    mapping = rows_state.mapping('[build]\n"16" = "b"\n[smoke]\n"16" = "s"\n')
    matrix.main(["pgrx-extension", mapping, "16"])
    out = runner.outputs()
    assert out.endswith("floor=null\n")


NAME = "docker/pgrx-base-images.toml"


def test_a_mapping_that_is_not_toml_is_refused(
    rows_state: Rows, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Named by its path, with the parser's reason."""
    mapping = rows_state.mapping("[build\n")
    code = launcher.ended(lambda: matrix.main(["pgrx-extension", mapping, "16"]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (code, out) == (1, "")
    assert err.startswith(f"::error::matrix: {mapping}: Expected ']'"), err


def test_each_wrong_shape_is_refused_by_name(
    rows_state: Rows, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A role or the floor that is not a table, a pin that is not a string."""
    for text, said in (
        ('build = "x16"\n', f"[build] in {NAME} is not a table of majors"),
        ('[smoke]\n"16" = 16\n', f"smoke.16 in {NAME} is not a reference"),
        ("floor = false\n", f"[floor] in {NAME} is not a table"),
    ):
        for argv in (
            ("pgrx-extension", "16"),
            ("base-images",),
        ):
            refused(
                (argv[0], rows_state.mapping(text), *argv[1:]),
                f"::error::matrix: {said}",
                capfd=capfd,
                runner=runner,
            )


@pytest.mark.parametrize("asked", ["", "  "])
def test_pgrx_images_an_empty_request_is_refused(
    asked: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Nothing requested."""
    refused(
        ("pgrx-images", asked),
        f"::error::matrix: no PG majors requested — {NOTHING}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize("major", ["x", "1a", "pg14", "-1", "1.5", "٣"])
def test_pgrx_images_a_non_numeric_major_is_refused(
    major: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """ASCII digits only, as `^[0-9]+$` held it."""
    refused(
        ("pgrx-images", f"14,{major}"),
        f"::error::matrix: {major} is not a PG major",
        capfd=capfd,
        runner=runner,
    )


def test_an_empty_field_is_not_a_major(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A leading empty field is kept, and refused."""
    refused(
        ("pgrx-images", ",14"),
        "::error::matrix:  is not a PG major",
        capfd=capfd,
        runner=runner,
    )


def test_pgrx_images_a_duplicate_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The same major twice would build and push one image twice (#1531)."""
    refused(
        ("pgrx-images", "14,14"),
        "::error::matrix: duplicate PG major requested",
        capfd=capfd,
        runner=runner,
    )


# requested_majors: every rule about the request itself, once (#1531).
def assert_refused(request: str, message: str) -> None:
    """Assert a request is refused with exactly `message`."""
    with pytest.raises(findings.RefusedError) as caught:
        matrix.requested_majors(request)
    assert str(caught.value) == message


def test_requested_majors_an_empty_request_is_refused() -> None:
    """Nothing requested."""
    assert_refused("", f"no PG majors requested — {NOTHING}")


def test_requested_majors_a_non_numeric_major_is_refused() -> None:
    """A field that is not ASCII digits."""
    assert_refused("14,pg15", "pg15 is not a PG major")


def test_requested_majors_a_duplicate_is_refused() -> None:
    """The same major twice."""
    assert_refused("16,17,16", "duplicate PG major requested")


def test_a_clean_list_is_returned_in_order() -> None:
    """The order requested is the order returned."""
    assert matrix.requested_majors("18,14,16") == ["18", "14", "16"]


@pytest.mark.parametrize(
    "ref",
    [
        "postgres:14-bookworm",
        "postgres:14@sha512:ab",
        "postgres@",
        "postgres:14@x@sha256:1",
    ],
)
def test_a_reference_with_no_digest_is_refused_bare(
    rows_state: Rows, ref: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The heredoc's SystemExit wording, unprefixed as it always was."""
    refused(
        ("base-images", rows_state.mapping(f'[smoke]\n"14" = "{ref}"\n')),
        f"matrix: smoke.14: no digest in {ref!r}",
        capfd=capfd,
        runner=runner,
    )


@pytest.mark.parametrize(
    "text", ["", '[floor]\nglibc = "2.36"\n', "[build]\n[smoke]\n"]
)
def test_an_empty_file_is_refused(
    rows_state: Rows, text: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A mapping that pins nothing approves nothing."""
    refused(
        ("base-images", rows_state.mapping(text)),
        "::error::matrix: no pinned base images found — an empty"
        " approval"
        " set approves nothing",
        capfd=capfd,
        runner=runner,
    )


def test_a_cell_names_the_repository_without_its_tag(
    rows_state: Rows, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Docker Hub's short names are expanded; keys sort as strings."""
    mapping = rows_state.mapping(
        '[build]\n"9" = "ghcr.io/o/pg:9@sha256:1"\n"10" = "postgres:10@sha256:2"\n'
    )
    ten = (
        '{"role":"build","pg":"10","ref":"postgres:10@sha256:2",'
        '"name":"docker.io/library/postgres","digest":"sha256:2"}'
    )
    nine = (
        '{"role":"build","pg":"9","ref":"ghcr.io/o/pg:9@sha256:1",'
        '"name":"ghcr.io/o/pg","digest":"sha256:1"}'
    )
    notices = (
        "::notice::will attest build pg10: postgres:10@sha256:2\n"
        "::notice::will attest build pg9: ghcr.io/o/pg:9@sha256:1\n"
    )
    status = launcher.ended(lambda: matrix.main(["base-images", mapping]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        f'matrix={{"include":[{ten},{nine}]}}\n',
        notices,
    )


def test_a_reference_is_carried_as_the_mapping_spells_it(
    rows_state: Rows, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """UTF-8 is left as is in the outputs and the notices, as `jq -c` left it."""
    ref = "ghcr.io/o/pg-é:9@sha256:1"
    mapping = rows_state.mapping(f'[build]\n"9" = "{ref}"\n')
    cell = (
        f'{{"role":"build","pg":"9","ref":"{ref}",'
        '"name":"ghcr.io/o/pg-é","digest":"sha256:1"}'
    )
    status = launcher.ended(lambda: matrix.main(["base-images", mapping]))
    assert (runner.outputs(), capfd.readouterr().err) == (
        f'matrix={{"include":[{cell}]}}\n',
        f"::notice::will attest build pg9: {ref}\n",
    )
    assert status == 0


def test_the_name_is_cut_at_the_first_colon_as_the_build_reads_it(
    rows_state: Rows, runner: Runner
) -> None:
    """The name stops at the first `:`, as build-pgrx-extension.yml's `${repo%%:*}`."""
    ref = "ghcr.io/o/pg:9:x@sha256:1"
    mapping = rows_state.mapping(f'[build]\n"9" = "{ref}"\n')
    assert launcher.ended(lambda: matrix.main(["base-images", mapping])) == 0
    assert runner.outputs() == (
        f'matrix={{"include":[{{"role":"build","pg":"9","ref":"{ref}",'
        '"name":"ghcr.io/o/pg","digest":"sha256:1"}]}\n'
    )


# A malformed command line is a usage error, never a plan.
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "belt matrix: error: the following arguments are required: mode",
            id="nothing",
        ),
        pytest.param(
            ["targets", "oci-image", "x"],
            (
                "belt matrix targets: error: argument CLASS: invalid choice: "
                "'oci-image' (choose from 'go-binary', 'rust-binary')"
            ),
            id='["targets", "oci-image", "x"]',
        ),
        pytest.param(
            ["targets", "go-binary"],
            "belt matrix targets: error: the following arguments are required: REQUEST",
            id='["targets", "go-binary"]',
        ),
        pytest.param(
            ["pgrx-images"],
            (
                "belt matrix pgrx-images: error: the following arguments are "
                "required: REQUEST"
            ),
            id='["pgrx-images"]',
        ),
        pytest.param(
            ["base-images"],
            (
                "belt matrix base-images: error: the following arguments are "
                "required: MAPPING"
            ),
            id='["base-images"]',
        ),
        pytest.param(
            ["pgrx-extension"],
            (
                "belt matrix pgrx-extension: error: the following arguments are "
                "required: MAPPING, REQUEST"
            ),
            id='["pgrx-extension"]',
        ),
        pytest.param(
            ["pgrx-extension", MAPPING],
            (
                "belt matrix pgrx-extension: error: the following arguments are "
                "required: REQUEST"
            ),
            id='["pgrx-extension", MAPPING]',
        ),
    ],
)
def test_malformed_command_lines(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A usage error: argparse's exit 2 and its error.

    A missing argument or an unknown class prints the usage.
    """
    with pytest.raises(SystemExit) as ended:
        matrix.main(argv)
    out, err = runner.outputs(), capfd.readouterr().err
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt matrix "), err
    assert err.splitlines()[-1] == error


# The workflows pass the caller's text after `--`: a request that reads
# as an option is a request, refused by name, never argparse's help.
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            ["targets", "go-binary", "--", "-h"],
            "::error::matrix: unknown target -h; canon targets only (<goos>-<goarch>)",
            id="targets",
        ),
        pytest.param(
            ["pgrx-images", "--", "-h"],
            "::error::matrix: -h is not a PG major",
            id="pgrx-images",
        ),
        pytest.param(
            ["pgrx-extension", MAPPING, "--", "-h"],
            "::error::matrix: -h is not a PG major",
            id="pgrx-extension",
        ),
    ],
)
def test_a_request_that_reads_as_an_option_is_refused(
    argv: list[str],
    error: str,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`-h` after `--`: exit 1 naming it, no plan and no help."""
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", ["matrix"])
    status = launcher.ended(lambda: matrix.main(argv))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (1, "", f"{error}\n")


def test_a_refused_request_is_the_annotated_refusal() -> None:
    """The reader raises the one refusal: its words, annotated, and 1."""
    with pytest.raises(findings.RefusedError) as caught:
        matrix.requested_majors("14,14")
    assert (
        str(caught.value),
        caught.value.subject,
        caught.value.status,
        caught.value.annotate,
    ) == ("duplicate PG major requested", "", 1, True)


def test_a_reference_with_no_digest_is_the_bare_refusal(rows_state: Rows) -> None:
    """base-attest's refusal is not annotated: printed bare, as it always was."""
    mapping = Path(rows_state.mapping('[build]\n"16" = "postgres:16"\n'))
    with pytest.raises(findings.RefusedError) as caught:
        matrix.base_images(mapping)
    assert (
        str(caught.value),
        caught.value.subject,
        caught.value.status,
        caught.value.annotate,
    ) == ("build.16: no digest in 'postgres:16'", "", 1, False)
