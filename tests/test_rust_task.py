"""Table tests for belt/rust_task.py, the Rust task helpers' shared steps.

One row per branch, in this process. The belt is an empty directory
named by ORG_BELT_DIR. belt/pgrx_env.py's check and per-major
provisioning are stand-ins that log and answer from the row's
variables, so a row says what each call was given and what it
returned without a Mac or a Postgres; its derivation of the majors is the real one.
`mise` is a stub on PATH and pgrx_postgres.py's `resolved` a
stand-in; both log what they were asked.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    cargo_workspace,
    gate_surface,
    pgrx_env,
    pgrx_postgres,
    rust_task,
    tree,
)
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from tests import support

# Statuses the planted commands exit with, each its own: a command's
# and a compile under at_major's.
FAILED = 3
FAILED_AT_MAJOR = 7

ALL: list[str] = ["--all-features"]
PREPARED: list[str] = ["prepare 17"]
NOTHING: list[str] = []

MISE_STUB = r"""#!/usr/bin/env bash
printf 'mise %s\n' "$*" >> "${PLANT_DIR}/log"
echo '[installed]'
exit "${PLANT_MISE_STATUS:-0}"
"""
RUSTUP_STUB = r"""#!/usr/bin/env bash
case "$*" in
  "component list --installed") printf 'clippy-host\nrustfmt-host\n' ;;
  "component list --installed --toolchain nightly") printf 'miri-host\n' ;;
  *) exit 99 ;;
esac
echo 'planted: rustup said this on stderr' >&2
exit "${PLANT_RUSTUP_STATUS:-0}"
"""
CARGO_STUB = r"""#!/usr/bin/env bash
printf 'cargo %s\n' "$*" >> "${PLANT_DIR}/log"
meta='{"meta": 1}'
printf '%s\n' "${PLANT_CARGO_OUT:-${meta}}"
exit "${PLANT_CARGO_STATUS:-0}"
"""


def resolved(majors: str, listing: bytes) -> list[Path] | None:
    """Stand in for pgrx_postgres.resolved, which `register` calls in process.

    It logs `resolved <majors> <listing>`, the majors and the bytes of
    mise's listing it was handed, beside the planted stubs, and refuses
    when PLANT_CHECK_REFUSED is set.

    Returns:
        A plan; None, as after its finding, when the row refuses.

    """
    log(f"resolved {majors} <{listing.decode().rstrip()}>")
    return None if os.environ.get("PLANT_CHECK_REFUSED") else [Path("planned")]


def log(line: str) -> None:
    """Append one line to the stubs' log."""
    with Path(os.environ["PLANT_DIR"], "log").open("a") as out:
        out.write(f"{line}\n")


def checked(majors: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.check: log, then answer PLANT_PREPARE_STATUS.

    Returns:
        The SDK correction.

    Raises:
        pgrx_env.RefusedError: the row planted a refusal.

    """
    log(f"prepare {majors}")
    if os.environ.get("PLANT_PREPARE_STATUS", "0") != "0":
        raise pgrx_env.RefusedError
    return {"PLANT_SDK": "sdk"}


def at(major: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: the major, unless refused.

    Returns:
        The major's one variable.

    Raises:
        pgrx_env.RefusedError: the row planted a refusal.

    """
    log(f"major {major}")
    if os.environ.get("PLANT_MAJOR_REFUSED"):
        raise pgrx_env.RefusedError
    return {"PLANT_MAJOR": major}


# Prints what a compile under at_major would see.
SHOW = 'echo "major=${PLANT_MAJOR-unset} sdk=${PLANT_SDK-unset}"; exit "${1:-0}"'


class Planted:
    """A planted belt, the stubs, and the row's environment."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Plant the belt, the stubs and the row's environment."""
        self.make_env = env
        monkeypatch.setattr(pgrx_postgres, "resolved", resolved)
        monkeypatch.setattr(pgrx_env, "check", checked)
        monkeypatch.setattr(pgrx_env, "major_env", at)
        self.tmp = tmp_path
        self.belt = self.tmp / "belt"
        self.belt.mkdir()
        bins = self.tmp / "bin"
        bins.mkdir()
        stubs = {
            "mise": MISE_STUB,
            "rustup": RUSTUP_STUB,
            "cargo": CARGO_STUB,
        }
        for name, text in stubs.items():
            stub = bins / name
            stub.write_text(text)
            stub.chmod(0o755)
        (self.tmp / "log").touch()
        environ = self.make_env()
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in (
            environ
            | {
                "PATH": f"{bins}:{environ['PATH']}",
                "ORG_BELT_DIR": str(self.belt),
                "PLANT_DIR": str(self.tmp),
            }
        ).items():
            monkeypatch.setenv(name, value)

    def logged(self) -> list[str]:
        """Read the stubs' log, the belt masked.

        Returns:
            One line per call, in order.

        """
        text = (self.tmp / "log").read_text()
        return text.replace(str(self.belt), "<belt>").splitlines()


@fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, env=env)


def test_the_belt_is_org_belt_dir_else_the_trees_own(planted: Planted) -> None:
    """ORG_BELT_DIR when set; the package's tree's mise/ unset or empty."""
    assert planted.belt == rust_task.belt()
    os.environ["ORG_BELT_DIR"] = ""
    assert rust_task.belt() == tree.MISE
    del os.environ["ORG_BELT_DIR"]
    assert rust_task.belt() == tree.MISE


@pytest.mark.usefixtures("planted")
def test_features_are_clippy_features_else_all() -> None:
    """CLIPPY_FEATURES split into words; --all-features unset or empty."""
    assert rust_task.features() == ALL
    os.environ["CLIPPY_FEATURES"] = ""
    assert rust_task.features() == ALL
    os.environ["CLIPPY_FEATURES"] = "--features  a,b\t--locked"
    words: list[str] = ["--features", "a,b", "--locked"]
    assert words == rust_task.features()


@pytest.mark.usefixtures("planted")
def test_run_returns_the_status_and_passes_the_environment() -> None:
    """The command's own status, under the environment it was given."""
    assert rust_task.run(["bash", "-c", f"exit {FAILED}"]) == FAILED
    script = "[[ $PLANT_X == y ]] && [[ -z ${PLANT_DIR-} ]]"
    assert rust_task.run(["bash", "-c", script], {"PLANT_X": "y"}) == 0


@pytest.mark.usefixtures("planted")
def test_output_is_the_status_and_the_bytes_it_printed() -> None:
    """Its stdout as it came, bytes that are not UTF-8 among them."""
    script = r"printf '{}\377\n'; exit 4"
    assert rust_task.output(["bash", "-c", script]) == (4, b"{}\xff\n")


def test_installed_components_are_rustups_listing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """One per line, rustup's stderr dropped; none when it fails or is absent."""
    want: list[str] = ["clippy-host", "rustfmt-host"]
    assert want == rust_task.installed_components()
    nightly: list[str] = ["miri-host"]
    assert nightly == rust_task.installed_components("nightly")
    assert capfd.readouterr() == ("", "")
    os.environ["PLANT_RUSTUP_STATUS"] = "1"
    assert rust_task.installed_components() == NOTHING
    (planted.tmp / "bin" / "rustup").unlink()
    os.environ["PATH"] = str(planted.tmp / "bin")
    assert rust_task.installed_components() == NOTHING


@pytest.mark.usefixtures("planted")
def test_a_component_is_had_when_a_line_starts_with_its_name() -> None:
    """`grep -q "^<name>"`: a prefix of a line, never a middle."""
    listing = ["clippy-host", "rustfmt-host"]
    assert rust_task.has(listing, "rustfmt")
    assert not rust_task.has(listing, "host")
    assert not rust_task.has([], "clippy")


# A workspace of three members: a plain crate, an extension at 16 and
# 17, and one CLIPPY_EXCLUDE may hold out.
MEMBERS = (
    '{"workspace_root": "/w", "workspace_members": ["a", "ext", "held"],'
    ' "packages": ['
    '{"id": "a", "name": "a", "version": "1.0.0",'
    ' "manifest_path": "/w/a/Cargo.toml"},'
    '{"id": "ext", "name": "ext", "version": "2.0.0",'
    ' "features": {"pg16": [], "pg17": []}, "dependencies": [{"name": "pgrx"}],'
    ' "manifest_path": "/w/ext/Cargo.toml"},'
    '{"id": "held", "name": "held", "version": "3.0.0",'
    ' "manifest_path": "/w/held/Cargo.toml"}]}'
)


def test_the_surface_is_gate_surfaces_reading_of_cargos_metadata(
    planted: Planted,
) -> None:
    """Cargo's one read, its crates typed, CLIPPY_EXCLUDE's held out."""
    os.environ["CLIPPY_EXCLUDE"] = "held"
    os.environ["PLANT_CARGO_OUT"] = MEMBERS
    crates = rust_task.surface()
    assert [(c.spec, c.kind, c.majors, c.dir, c.excluded) for c in crates] == [
        ("a@1.0.0", "plain", (), "a", False),
        ("ext@2.0.0", "pgrx", (16, 17), "ext", False),
        ("held@3.0.0", "plain", (), "held", True),
    ]
    want = ["cargo metadata --no-deps --format-version 1 --locked"]
    assert want == planted.logged()


@pytest.mark.usefixtures("planted")
def test_a_failed_cargo_is_raised_with_its_status() -> None:
    """Cargo's own status rides the read's error to the launcher (#2444)."""
    os.environ["PLANT_CARGO_STATUS"] = str(FAILED)
    with pytest.raises(cargo_workspace.WorkspaceError) as failed:
        rust_task.surface()
    assert failed.value.status == FAILED


@pytest.mark.usefixtures("planted")
def test_a_document_that_names_no_workspace_is_raised(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Not an object: the read's finding and 1, never an empty workspace."""
    os.environ["PLANT_CARGO_OUT"] = "[]"
    with pytest.raises(cargo_workspace.WorkspaceError) as failed:
        rust_task.surface()
    assert failed.value.status == 1
    assert capfd.readouterr().err.endswith(": cargo metadata is not a JSON object\n")


def test_a_cargo_absent_from_path_is_not_started(planted: Planted) -> None:
    """No cargo on PATH: the start fails naming it, and nothing ran."""
    os.environ["PATH"] = str(planted.tmp / "belt")
    with pytest.raises(FileNotFoundError, match=r": 'cargo'$"):
        rust_task.surface()
    assert planted.logged() == []


def crate(spec: str, majors: tuple[int, ...], *, excluded: bool) -> gate_surface.Crate:
    """Build one crate of a surface.

    Returns:
        The crate.

    """
    name = spec.partition("@")[0]
    return gate_surface.Crate(name, spec, majors, name, excluded=excluded)


@pytest.mark.usefixtures("planted")
def test_pairs_are_each_extension_and_its_major() -> None:
    """Each extension at its highest major, and their union."""
    surface = [
        crate("a@1", (16, 17), excluded=False),
        crate("plain@1", (), excluded=False),
        crate("held@1", (18,), excluded=True),
        crate("b@2", (16,), excluded=False),
    ]
    got = rust_task.pgrx_pairs(surface)
    assert got == ([(surface[0], 17), (surface[3], 16)], [16, 17])


def test_registering_prepares_then_checks_every_majors_postgres(
    planted: Planted,
) -> None:
    """The SDK correction, the listing on pgrx-postgres's stdin."""
    assert rust_task.register([16, 17]) == (0, {"PLANT_SDK": "sdk"})
    want = [
        "prepare 16,17",
        "mise ls aqua:theseus-rs/postgresql-binaries --json",
        "resolved 16,17 <[installed]>",
    ]
    assert want == planted.logged()


def test_a_failed_prepare_registers_nothing(planted: Planted) -> None:
    """A refused check is 1, no correction, and no Postgres looked at."""
    os.environ["PLANT_PREPARE_STATUS"] = "4"
    assert rust_task.register([17]) == (1, {})
    assert planted.logged() == PREPARED


@pytest.mark.usefixtures("planted")
def test_registrations_status_is_the_check_else_the_listing() -> None:
    """A refused check is 1 first; else the listing's own status."""
    rows = {("0", "y"): 1, ("3", ""): 3, ("3", "y"): 1}
    for (listing, refused), want in rows.items():
        os.environ |= {
            "PLANT_MISE_STATUS": listing,
            "PLANT_CHECK_REFUSED": refused,
        }
        status, _ = rust_task.register([17])
        assert want == status


def test_a_compile_runs_at_its_major_with_what_was_prepared(planted: Planted) -> None:
    """The major's variables and the prepared ones reach the compile."""
    out = planted.tmp / "out"
    argv = ["bash", "-c", f'{{ {SHOW}; }} > "{out}"', "show", str(FAILED_AT_MAJOR)]
    assert rust_task.at_major("17", argv, {"PLANT_SDK": "sdk"}) == FAILED_AT_MAJOR
    assert out.read_text() == "major=17 sdk=sdk\n"
    assert rust_task.at_major(None, argv[:-1], {}) == 0
    assert out.read_text() == "major=unset sdk=unset\n"
    want = ["major 17"]
    assert want == planted.logged()
    assert "PLANT_MAJOR" not in os.environ


def test_a_major_that_cannot_be_provisioned_runs_nothing(planted: Planted) -> None:
    """A refused major is 1, and the compile never starts."""
    os.environ["PLANT_MAJOR_REFUSED"] = "1"
    out = planted.tmp / "out"
    argv = ["bash", "-c", f'echo ran > "{out}"']
    assert rust_task.at_major("17", argv, {}) == 1
    assert not out.exists()
