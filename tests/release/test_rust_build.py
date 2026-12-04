"""Run belt/release/rust_build.py, the Rust release compile, on stub tools.

#2191 moved `release/rust-build.sh` into the belt, messages unchanged.

WHAT RUNS. The command's `main`, called in this process (#2177), with
stub `cargo`, `cargo-auditable`, `rustup`, `sudo` and `git` first on
PATH. The stub cargo answers `metadata` with the row's planted
document. The stub cargo-auditable records its arguments and the five
determinism inputs it was handed, then writes an executable for each
name in STUB_BINS under target/<triple>/release. The others record
their arguments.
"""

import itertools
import json
import os
import stat
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, workflow_yaml
from belt.release import rust_build
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

CANON = support.CANON
WORKFLOWS = CANON / ".github" / "workflows"
COMMAND = "rust-build"
START = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}/belt" rust-build'
GNU = "x86_64-unknown-linux-gnu"
MUSL = "x86_64-unknown-linux-musl"
# Cargo's own status for a failed build.
CARGO_FAILED = 101
INPUTS = (
    "SOURCE_DATE_EPOCH",
    "CARGO_INCREMENTAL",
    "CARGO_PROFILE_RELEASE_STRIP",
    "CARGO_PROFILE_RELEASE_LTO",
    "RUSTFLAGS",
)

CARGO_STUB = """#!/usr/bin/env bash
cat "${STUB_METADATA}"
"""

AUDITABLE_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s %s\\n' "$(basename "$0")" "$*" >> "${STUB_LOG}"
for v in SOURCE_DATE_EPOCH CARGO_INCREMENTAL CARGO_PROFILE_RELEASE_STRIP \\
  CARGO_PROFILE_RELEASE_LTO RUSTFLAGS; do
  printf '%s=%s\\n' "${v}" "${!v-unset}" >> "${STUB_ENV}"
done
mkdir -p "target/${TARGET}/release"
for b in ${STUB_BINS-}; do
  printf 'bin %s\\n' "${b}" > "target/${TARGET}/release/${b}"
  chmod 0700 "target/${TARGET}/release/${b}"
done
exit "${STUB_STATUS}"
"""

LOGGER_STUB = """#!/usr/bin/env bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "${STUB_LOG}"
if [[ $(basename "$0") == git ]]; then echo 1600000000; fi
"""


def package(name: str, *kinds: tuple[str, str]) -> dict[str, object]:
    """Describe one package as cargo metadata lists it.

    Returns:
        The package object, one target per (name, kind).

    """
    return {
        "name": name,
        "targets": [{"name": t, "kind": [k]} for t, k in kinds],
    }


# A workspace of three: a tool with two bins, a library, and the pgrx
# crate a caller excludes.
WORKSPACE = [
    package("tool", ("tool", "bin"), ("tool-admin", "bin"), ("tool", "lib")),
    package("core", ("core", "lib")),
    package("pg_ext", ("pg_ext", "cdylib"), ("pgrx_embed", "bin")),
]


@dataclass
class Run:
    """What the command did."""

    status: int
    stdout: str
    stderr: str
    log: list[str]
    handed: dict[str, str]
    work: Path

    def staged(self, stage: str = "stage") -> dict[str, int]:
        """Name what the stage holds.

        Returns:
            Each staged file to its mode bits.

        """
        where = self.work / stage
        if not where.is_dir():
            return {}
        return {p.name: stat.S_IMODE(p.stat().st_mode) for p in where.iterdir()}


class Build(Protocol):
    """What the `build` fixture hands a row."""

    def __call__(
        self,
        inputs: dict[str, str],
        *,
        packages: list[dict[str, object]] = ...,
        bins: str = ...,
        status: int = ...,
    ) -> Run:
        """Run the command over a planted workspace."""
        ...


@fixture
def build(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Build:
    """Plant a workspace and stub tools, then run the command in process.

    Returns:
        A function that runs one build and says what it did.

    """
    made = itertools.count()

    def run(
        inputs: dict[str, str],
        *,
        packages: list[dict[str, object]] = WORKSPACE,
        bins: str = "tool tool-admin",
        status: int = 0,
    ) -> Run:
        tmp = tmp_path / f"build{next(made)}"
        stubs, work = tmp / "bin", tmp / "work"
        for p in (stubs, work):
            p.mkdir(parents=True)
        (stubs / "cargo").write_text(CARGO_STUB)
        (stubs / "cargo-auditable").write_text(AUDITABLE_STUB)
        for name in ("rustup", "sudo", "git"):
            (stubs / name).write_text(LOGGER_STUB)
        for p in stubs.iterdir():
            p.chmod(0o755)
        metadata = tmp / "metadata.json"
        document: dict[str, object] = {"packages": packages}
        metadata.write_text(json.dumps(document))
        log, handed = tmp / "log", tmp / "env"
        defaults = {
            "TARGET": GNU,
            "STAGE_DIR": "stage",
            "SOURCE_DATE_EPOCH": "1700000000",
        }
        environ = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            STUB_METADATA=str(metadata),
            STUB_LOG=str(log),
            STUB_ENV=str(handed),
            STUB_BINS=bins,
            STUB_STATUS=str(status),
            GITHUB_WORKSPACE="/home/runner/work/x/x",
        )
        for name, value in (environ | defaults | inputs).items():
            if value:
                monkeypatch.setenv(name, value)
            else:
                monkeypatch.delenv(name, raising=False)
        monkeypatch.chdir(work)
        code = rust_build.main([])
        out, err = capfd.readouterr()
        lines = handed.read_text().splitlines() if handed.exists() else []
        return Run(
            code,
            out,
            err,
            log.read_text().splitlines() if log.exists() else [],
            {k: v for k, _, v in (line.partition("=") for line in lines)},
            work,
        )

    return run


@fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command by itself, as a run outside mise does (#1934).

    An empty ORG_FINDINGS records nothing.
    """
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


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


# The inputs a caller must state, each refused by name before any tool runs.
@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        ({"TARGET": ""}, "rust-build: TARGET is unset"),
        ({"STAGE_DIR": ""}, "rust-build: STAGE_DIR is unset"),
        (
            {"PLAN_CLASS": "oci-image"},
            (
                "rust-build: PLAN_CLASS is set but PLAN_DOC_PREFIX is not"
                " — a plan names a document"
            ),
        ),
    ],
)
def test_a_missing_input_is_refused(
    build: Build, inputs: dict[str, str], message: str
) -> None:
    """There is no default triple, stage or document: they are the caller's."""
    run = build(inputs)
    assert run.status == 1
    assert f"::error::{message}\n" == run.stderr
    assert run.log == []


# The workspace scope, minus what the caller excluded.
def test_the_workspace_builds_and_stages_its_bins(build: Build) -> None:
    """Every bin of every member not excluded, staged 0755."""
    run = build({"EXCLUDE": "pg_ext, "})
    assert run.status == 0, run.stderr
    assert f"rustup target add {GNU}" in run.log
    assert (
        f"cargo-auditable auditable build --locked --release --target {GNU}"
        " --workspace --exclude pg_ext"
    ) in run.log
    assert run.staged() == {"tool": 0o755, "tool-admin": 0o755}
    assert (
        f"::notice::rust-build: staged 2 binary(ies) for {GNU} in stage\n"
    ) == run.stdout


def test_one_package_is_its_whole_scope(build: Build) -> None:
    """A named package builds alone, and only its bins are staged."""
    run = build({"PACKAGE": "pg_ext"}, packages=WORKSPACE, bins="pgrx_embed")
    assert run.status == 0, run.stderr
    assert (
        f"cargo-auditable auditable build --locked --release --target {GNU}"
        " --package pg_ext"
    ) in run.log
    assert run.staged() == {"pgrx_embed": 0o755}


def test_the_build_is_handed_the_five_determinism_inputs(build: Build) -> None:
    """Fat LTO above all: thin local LTO did not reproduce (#778)."""
    run = build({
        "RUSTFLAGS": "-C target-cpu=native",
        "CARGO_PROFILE_RELEASE_LTO": "thin",
    })
    want = {
        "SOURCE_DATE_EPOCH": "1700000000",
        "CARGO_INCREMENTAL": "0",
        "CARGO_PROFILE_RELEASE_STRIP": "false",
        "CARGO_PROFILE_RELEASE_LTO": "fat",
        "RUSTFLAGS": "--remap-path-prefix=/home/runner/work/x/x=/build",
    }
    assert want == {k: run.handed[k] for k in INPUTS}


def test_the_epoch_is_the_commit_s_when_not_given(build: Build) -> None:
    """The released commit's own time, read from git."""
    run = build({"SOURCE_DATE_EPOCH": ""})
    assert "git log -1 --pretty=%ct" in run.log
    assert run.handed["SOURCE_DATE_EPOCH"] == "1600000000"


def test_without_a_workspace_the_paths_remap_from_here(build: Build) -> None:
    """Off a runner, the working directory is the prefix removed."""
    run = build({"GITHUB_WORKSPACE": ""})
    assert run.handed["RUSTFLAGS"] == f"--remap-path-prefix={run.work}=/build"


@pytest.mark.parametrize(
    ("target", "installed"),
    [
        (MUSL, ["sudo apt-get update -qq", "sudo apt-get install -y -qq musl-tools"]),
        (GNU, []),
    ],
)
def test_a_musl_target_installs_musl_tools(
    build: Build, target: str, installed: list[str]
) -> None:
    """A C dependency needs a musl-targeting compiler; gnu needs none."""
    run = build({"TARGET": target})
    assert installed == [line for line in run.log if line.startswith("sudo ")]


# The staging refusals.
def test_a_scope_with_no_bins_is_refused(build: Build) -> None:
    """A library-only scope has nothing to ship."""
    run = build({"PACKAGE": "core"}, bins="")
    assert run.status == 1
    assert (
        run.stderr == "::error::rust-build: no bin targets in scope — nothing to ship\n"
    )


def test_a_bin_the_build_did_not_produce_is_refused(build: Build) -> None:
    """Cargo's metadata names a bin that target/ does not hold."""
    run = build({"EXCLUDE": "pg_ext"}, bins="tool")
    assert run.status == 1
    assert (
        f"::error::rust-build: expected binary target/{GNU}/release/tool-admin"
        " was not produced\n"
    ) == run.stderr


def test_a_failed_build_exits_with_cargo_s_status(build: Build) -> None:
    """Cargo said why; nothing is staged or planned."""
    run = build(
        {"PLAN_CLASS": "rust-binary", "PLAN_DOC_PREFIX": "sbom-cargo-"},
        status=CARGO_FAILED,
    )
    assert run.status == CARGO_FAILED
    assert run.staged() == {}
    assert not (run.work / "plan").exists()


# The inventory plan.
def test_the_plan_maps_each_shipping_package_to_its_document(build: Build) -> None:
    """One entry per package with a bin, in name order, each noticed."""
    run = build(
        {
            "PLAN_CLASS": "rust-binary",
            "PLAN_DOC_PREFIX": "sbom-cargo-",
            "PLAN_DIR": "out/plan",
        },
        packages=[*WORKSPACE, package("aux", ("aux", "bin"))],
        bins="tool tool-admin aux pgrx_embed",
    )
    assert run.status == 0, run.stderr
    want = [
        {
            "class": "rust-binary",
            "doc": f"sbom-cargo-{n}",
            "params": {"cargoPackage": n},
        }
        for n in ("aux", "pg_ext", "tool")
    ]
    assert want == decoded.load_json(
        (run.work / "out" / "plan" / "plan.json").read_text()
    )
    notices = [line for line in run.stdout.splitlines() if "plans inventory" in line]
    assert [
        f"::notice::plans inventory sbom-cargo-{n} for package {n}"
        for n in ("aux", "pg_ext", "tool")
    ] == notices


def test_a_suffix_names_the_artifact_apart_from_the_package(build: Build) -> None:
    """One package shipped as an image is a second document (#843)."""
    run = build(
        {
            "PACKAGE": "tool",
            "PLAN_CLASS": "oci-image",
            "PLAN_DOC_PREFIX": "sbom-image-",
            "PLAN_ARTIFACT_SUFFIX": "-image",
        },
        bins="tool tool-admin",
    )
    assert run.status == 0, run.stderr
    want = [
        {
            "class": "oci-image",
            "doc": "sbom-image-tool",
            "params": {"cargoPackage": "tool"},
            "artifact": "tool-image",
        }
    ]
    assert want == decoded.load_json((run.work / "plan" / "plan.json").read_text())


def test_no_class_writes_no_plan(build: Build) -> None:
    """The repro legs prove bytes, not inventories."""
    run = build({"EXCLUDE": "pg_ext"})
    assert run.status == 0, run.stderr
    assert not (run.work / "plan").exists()
    assert "plans inventory" not in run.stdout
