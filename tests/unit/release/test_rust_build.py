"""Run belt/release/rust_build.py, the Rust release compile, on stub tools.

#2191 moved `release/rust-build.sh` into the belt, messages unchanged.

WHAT RUNS. The command's `main`, called in this process (#2177), with
stub `cargo`, `cargo-auditable`, `rustup`, `sudo` and `git` first on
PATH. The stub cargo answers `metadata` with the row's planted
document. The stub cargo-auditable records its arguments and the five
determinism inputs it was handed, then writes an executable for each
name in STUB_BINS under target/<triple>/release. The others record
their arguments, and all but git say so on stdout, which is the step's
log as the shell's was; the call STUB_FAIL names fails with status 3.
"""

import itertools
import json
import os
import stat
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, launcher
from belt.release import rust_build

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

COMMAND = "rust-build"
GNU = "x86_64-unknown-linux-gnu"
MUSL = "x86_64-unknown-linux-musl"
# Cargo's own status for a failed build, and a stub tool's.
CARGO_FAILED = 101
TOOL_FAILED = 3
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
[[ "$(basename "$0") $*" != "${STUB_FAIL-}" ]] || exit 3
if [[ $(basename "$0") == git ]]; then
  echo 1600000000
else
  echo "$(basename "$0") done"
fi
"""


def package(
    name: str, *kinds: tuple[str, str], harness: bool = False, pgrx: bool = False
) -> dict[str, object]:
    """Describe one package as cargo metadata lists it.

    Returns:
        The package object, one target per (name, kind), with
        cargo-fuzz's marker when it is a harness, and the dependency and
        the major that make a pgrx extension when it is one.

    """
    return {
        "id": name,
        "name": name,
        "version": "1.0.0",
        "metadata": {"cargo-fuzz": True} if harness else None,
        "dependencies": [{"name": "pgrx"}] if pgrx else [],
        "features": {"pg18": []} if pgrx else {},
        "targets": [{"name": t, "kind": [k]} for t, k in kinds],
    }


# A workspace of three: a tool with two bins, a library, and the pgrx
# extension, which only its Postgres container builds.
WORKSPACE = [
    package("tool", ("tool", "bin"), ("tool-admin", "bin"), ("tool", "lib")),
    package("core", ("core", "lib")),
    package("pg_ext", ("pg_ext", "cdylib"), ("pgrx_embed", "bin"), pgrx=True),
]
# Each package's id, which is its name here: all are members.
MEMBERS = ["tool", "core", "pg_ext", "aux", "tool-fuzz"]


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
        packages: object = ...,
        bins: str = ...,
        status: int = ...,
        fail: str = ...,
    ) -> Run:
        """Run the command over a planted workspace."""
        ...


@pytest.fixture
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
        packages: object = WORKSPACE,
        bins: str = "tool tool-admin",
        status: int = 0,
        fail: str = "",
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
        metadata.write_text(
            json.dumps({"packages": packages, "workspace_members": MEMBERS})
        )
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
            STUB_FAIL=fail,
            GITHUB_WORKSPACE="/home/runner/work/x/x",
        )
        for name, value in (environ | defaults | inputs).items():
            if value:
                monkeypatch.setenv(name, value)
            else:
                monkeypatch.delenv(name, raising=False)
        monkeypatch.chdir(work)
        code = launcher.ended(lambda: rust_build.main([]))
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


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command by itself, as a run outside mise does (#1934).

    An empty ORG_FINDINGS records nothing.
    """
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


# The inputs a caller must state, each refused by name before any tool runs.
@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        ({"TARGET": ""}, "rust-build: TARGET must be set"),
        ({"STAGE_DIR": ""}, "rust-build: STAGE_DIR must be set"),
        (
            {"PLAN_CLASS": "oci-image"},
            "rust-build: PLAN_DOC_PREFIX must be set (a plan names a document)",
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


@pytest.mark.parametrize("name", ["TARGET", "STAGE_DIR"])
def test_the_inputs_are_the_mapping_s(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name the mapping lacks is refused, whatever the environment holds."""
    given = {"TARGET": GNU, "STAGE_DIR": "stage"}
    monkeypatch.setenv(name, given.pop(name))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        rust_build.compile_and_stage(given)


def test_a_class_with_no_prefix_raises_its_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plan's reader refuses, annotated, whatever the environment holds."""
    monkeypatch.setenv("PLAN_DOC_PREFIX", "sbom-image-")
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.inventory({"PLAN_CLASS": "oci-image"})
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "PLAN_DOC_PREFIX must be set (a plan names a document)",
        "",
        1,
        True,
    )


def test_a_scope_with_no_bins_raises_its_refusal(tmp_path: Path) -> None:
    """Staging nothing raises the refusal, annotated, status 1."""
    covered = [rust_build.Package("core", [])]
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.stage(covered, GNU, tmp_path / "stage")
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "no bin targets in scope — nothing to ship",
        "",
        1,
        True,
    )


# The workspace scope, minus what a release leaves out.
def test_the_workspace_builds_and_stages_its_bins(build: Build) -> None:
    """Every bin of every member but the extension's, staged 0755 (#2966)."""
    run = build({})
    assert run.status == 0, run.stderr
    assert run.log == [
        f"rustup target add {GNU}",
        (
            f"cargo-auditable auditable build --locked --release --target {GNU}"
            " --workspace --exclude pg_ext"
        ),
    ]
    assert run.staged() == {"tool": 0o755, "tool-admin": 0o755}
    assert run.stdout == (
        f"rustup done\n::notice::rust-build: staged 2 binary(ies) for {GNU} in stage\n"
    )


def test_nothing_left_out_builds_the_whole_workspace(build: Build) -> None:
    """With no extension and no harness, `--workspace` alone."""
    run = build({}, packages=WORKSPACE[:2])
    assert run.status == 0, run.stderr
    assert (
        f"cargo-auditable auditable build --locked --release --target {GNU} --workspace"
    ) == run.log[-1]


def test_a_member_fuzz_harness_is_not_released(build: Build) -> None:
    """Not built, staged or planned (#2960)."""
    run = build(
        {"PLAN_CLASS": "rust-binary", "PLAN_DOC_PREFIX": "sbom-cargo-"},
        packages=[
            WORKSPACE[0],
            package("tool-fuzz", ("roundtrip", "bin"), ("relate", "bin"), harness=True),
        ],
        bins="tool tool-admin roundtrip relate",
    )
    assert run.status == 0, run.stderr
    assert run.log[-1] == (
        f"cargo-auditable auditable build --locked --release --target {GNU}"
        " --workspace --exclude tool-fuzz"
    )
    assert run.staged() == {"tool": 0o755, "tool-admin": 0o755}
    want = [
        {
            "class": "rust-binary",
            "doc": "sbom-cargo-tool",
            "params": {"cargoPackage": "tool"},
        }
    ]
    plan = (run.work / "plan" / "plan.json").read_text()
    assert json.dumps(want, indent=2) + "\n" == plan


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
    assert [f"{line.split()[0]} done" for line in installed] == [
        line for line in run.stdout.splitlines() if line.startswith("sudo ")
    ]


# Cargo's metadata is read whole before any tool runs, and a field that
# is not cargo's shape is refused by the reader's reason (#1676).
@pytest.mark.parametrize(
    ("packages", "where"),
    [
        pytest.param("tool", "packages is not a list", id="packages"),
        pytest.param(
            [WORKSPACE[0], "core"], "packages[1] is not an object", id="package"
        ),
        pytest.param(
            [{"name": "tool"}], "packages[0].targets is not a list", id="targets"
        ),
        pytest.param(
            [{"name": "tool", "targets": [{"name": "t", "kind": ["lib"]}, "t"]}],
            "packages[0].targets[1] is not an object",
            id="target",
        ),
        pytest.param(
            [{"name": "tool", "targets": [{"name": "t", "kind": "bin"}]}],
            "packages[0].targets[0].kind is not a list",
            id="kind",
        ),
        pytest.param(
            [{"name": "tool", "targets": [{"name": 1, "kind": ["bin"]}]}],
            "packages[0].targets[0].name is not a string",
            id="target name",
        ),
        pytest.param(
            [{"targets": []}], "packages[0].name is not a string", id="package name"
        ),
    ],
)
def test_metadata_that_is_not_cargo_s_shape_is_refused(
    build: Build, packages: object, where: str
) -> None:
    """Refused by name, where a traceback ended the step before."""
    run = build({}, packages=packages)
    assert run.status == 1
    assert f"::error::rust-build: cargo metadata: {where}\n" == run.stderr
    assert run.log == []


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
    run = build({}, bins="tool")
    assert run.status == 1
    assert (
        f"::error::rust-build: expected binary target/{GNU}/release/tool-admin"
        " was not produced\n"
    ) == run.stderr


@pytest.mark.parametrize(
    ("target", "call"),
    [
        (GNU, f"rustup target add {GNU}"),
        (MUSL, "sudo apt-get update -qq"),
        (MUSL, "sudo apt-get install -y -qq musl-tools"),
    ],
)
def test_a_failed_setup_exits_with_its_status(
    build: Build, target: str, call: str
) -> None:
    """The tool said why; nothing runs after it, nothing is staged."""
    run = build({"TARGET": target, "SOURCE_DATE_EPOCH": ""}, fail=call)
    assert run.status == TOOL_FAILED
    assert run.log[-1] == call
    assert run.staged() == {}


def test_an_epoch_git_cannot_give_is_refused_in_its_words(build: Build) -> None:
    """No commit to date the build by: nothing is compiled, nothing staged."""
    call = "git log -1 --pretty=%ct"
    run = build({"TARGET": GNU, "SOURCE_DATE_EPOCH": ""}, fail=call)
    assert run.status == 1
    assert run.stderr.startswith("rust-build: git could not date the last commit (exit")
    assert run.log[-1] == call
    assert run.staged() == {}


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
        bins="tool tool-admin aux",
    )
    assert run.status == 0, run.stderr
    want = [
        {
            "class": "rust-binary",
            "doc": f"sbom-cargo-{n}",
            "params": {"cargoPackage": n},
        }
        for n in ("aux", "tool")
    ]
    plan = (run.work / "out" / "plan" / "plan.json").read_text()
    assert json.dumps(want, indent=2) + "\n" == plan
    notices = [line for line in run.stdout.splitlines() if "plans inventory" in line]
    assert [
        f"::notice::plans inventory sbom-cargo-{n} for package {n}"
        for n in ("aux", "tool")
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
    assert (
        json.dumps(want, indent=2) + "\n"
        == (run.work / "plan" / "plan.json").read_text()
    )


def test_the_stage_and_plan_may_exist_or_nest(build: Build, tmp_path: Path) -> None:
    """Made as `mkdir -p` makes them: parents and all, or already there."""
    stage, plan = tmp_path / "out" / "stage", tmp_path / "out" / "plan"
    inputs = {
        "STAGE_DIR": str(stage),
        "PLAN_CLASS": "rust-binary",
        "PLAN_DOC_PREFIX": "sbom-cargo-",
        "PLAN_DIR": str(plan),
    }
    for _ in range(2):
        run = build(inputs)
        assert run.status == 0, run.stderr
        assert run.staged(str(stage)) == {"tool": 0o755, "tool-admin": 0o755}
        assert (plan / "plan.json").is_file()


def test_no_class_writes_no_plan(build: Build) -> None:
    """The repro legs prove bytes, not inventories."""
    run = build({})
    assert run.status == 0, run.stderr
    assert not (run.work / "plan").exists()
    assert "plans inventory" not in run.stdout


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command and what it does, and takes no other."""
    monkeypatch.setattr(sys, "argv", ["belt"])
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        rust_build.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt rust-build [-h]\n\n"
            "Build, stage and plan a Rust release binary\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
