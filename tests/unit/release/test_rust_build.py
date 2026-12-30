"""Run belt/release/rust_build.py, the Rust release compile, on stub tools.

#2191 moved `release/rust-build.sh` into the belt, messages unchanged.

WHAT RUNS. The command's `main`, called in this process (#2177), with
stub `cargo`, `cargo-auditable`, `rustup`, `sudo` and `git` first on
PATH. The stub cargo answers `metadata` with the row's planted
document. The stub cargo-auditable records its arguments and the five
determinism inputs it was handed, then writes an executable for each
file STUB_BINS names under target/<triple>/release, and reports what the
row planted as cargo's messages. The others record
their arguments, and all but git say so on stdout, which is the step's
log as the shell's was; the call STUB_FAIL names fails with status 3.
The licence texts are `notices.fill`'s, whose rows are
test_notices.py's: it is stood in for here, and keeps what it is handed,
except in the row that builds a whole stage.
"""

import itertools
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, launcher
from belt.release import notices, notices_rust, rust_build, targets
from tests.support.answering import Answer, Call, answering
from tests.unit.release import stubs

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

    # A language's half, as `notices.fill` is handed it.
    type Half = Callable[[notices.Shipment, Path], None]

COMMAND = "rust-build"
GNU = "x86_64-unknown-linux-gnu"
MUSL = "x86_64-unknown-linux-musl"
MSVC = "x86_64-pc-windows-msvc"
# The build's command line, as far as its target.
BUILD = (
    "cargo-auditable auditable build --locked --release"
    " --message-format=json-render-diagnostics --target"
)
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
cat "${STUB_MESSAGES}"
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
        The package object, its id as cargo 1.97.1 spells it, one target
        per (name, kind), with cargo-fuzz's marker when it is a harness,
        and the dependency and the major that make a pgrx extension when
        it is one.

    """
    return {
        "id": f"path+file:///work/{name}#1.0.0",
        "name": name,
        "version": "1.0.0",
        "metadata": {"cargo-fuzz": True} if harness else None,
        "dependencies": [{"name": "pgrx"}] if pgrx else [],
        "features": {"pg18": []} if pgrx else {},
        "targets": [{"name": t, "kind": [k]} for t, k in kinds],
    }


def workspace(
    *packages: dict[str, object], default: tuple[str, ...] | None = None
) -> dict[str, object]:
    """Describe a workspace as cargo metadata does.

    `default` names its default members; None is a workspace that does
    not write the key, whose every member cargo lists.

    Returns:
        The metadata document.

    """
    return {
        "packages": list(packages),
        "workspace_members": [p["id"] for p in packages],
        "workspace_default_members": [
            p["id"] for p in packages if default is None or p["name"] in default
        ],
    }


# A tool with two bins, a library, test tooling with a bin of its own, a
# cargo-fuzz harness, and a pgrx extension, which only its Postgres
# container builds.
TOOL = package("tool", ("tool", "bin"), ("tool-admin", "bin"), ("tool", "lib"))
CORE = package("core", ("core", "lib"))
CHECKS = package("checks", ("check-image", "bin"))
FUZZ = package("tool-fuzz", ("roundtrip", "bin"), ("relate", "bin"), harness=True)
EXTENSION = package("pg_ext", ("pg_ext", "cdylib"), ("pgrx_embed", "bin"), pgrx=True)
WORKSPACE = workspace(TOOL, CORE, EXTENSION)
# The package of each program the rows build.
OWNERS = {
    "tool": "tool",
    "tool-admin": "tool",
    "check-image": "checks",
    "roundtrip": "tool-fuzz",
    "relate": "tool-fuzz",
    "pgrx_embed": "pg_ext",
    "aux": "aux",
}


def artifact(package_id: str, name: str, kind: str, path: Path | None) -> str:
    """Spell the message cargo 1.97.1 prints of one target it built (#3332).

    Returns:
        The line.

    """
    return json.dumps({
        "reason": "compiler-artifact",
        "package_id": package_id,
        "target": {"name": name, "kind": [kind]},
        "executable": None if path is None else str(path),
        "fresh": False,
    })


def messages(release: Path, files: str) -> str:
    """Spell what a build that made these program files prints.

    Returns:
        A library of the first program's name, a macro's own words, each
        program, and the end.

    """
    lines = [
        artifact("path+file:///work/tool#1.0.0", "tool", "lib", None),
        "from a macro",
    ]
    for file in files.split():
        name = file.removesuffix(".exe")
        owner = f"path+file:///work/{OWNERS[name]}#1.0.0"
        lines.append(artifact(owner, name, "bin", release / file))
    lines += ['{"reason":"build-finished","success":true}', ""]
    return "\n".join(lines)


@dataclass
class Run:
    """What the command did."""

    status: int
    stdout: str
    stderr: str
    log: list[str]
    handed: dict[str, str]
    work: Path
    filled: list[tuple[Half, notices.Shipment, Path]]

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
        document: dict[str, object] = ...,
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
    store: standins.Store,
) -> Build:
    """Plant a workspace and stub tools, then run the command in process.

    Returns:
        A function that runs one build and says what it did.

    """
    made = itertools.count()
    filled: list[tuple[Half, notices.Shipment, Path]] = []

    def fill(half: Half, shipment: notices.Shipment, stage: Path) -> None:
        filled.append((half, shipment, stage))

    monkeypatch.setattr(notices, "fill", fill)

    def run(
        inputs: dict[str, str],
        *,
        document: dict[str, object] = WORKSPACE,
        bins: str = "tool tool-admin",
        status: int = 0,
        fail: str = "",
    ) -> Run:
        tmp = tmp_path / f"build{next(made)}"
        bin_dir, work = tmp / "bin", tmp / "work"
        work.mkdir(parents=True)
        store.toolchain(bin_dir / "cargo", stubs.CARGO_METADATA)
        store.plant(bin_dir / "cargo-auditable", AUDITABLE_STUB)
        for name in ("rustup", "sudo", "git"):
            store.plant(bin_dir / name, LOGGER_STUB)
        metadata = tmp / "metadata.json"
        metadata.write_text(json.dumps(document))
        release = work / "target" / (inputs.get("TARGET") or GNU) / "release"
        reported = tmp / "messages"
        reported.write_text(messages(release, bins))
        log, handed = tmp / "log", tmp / "env"
        defaults = {
            "TARGET": GNU,
            "STAGE_DIR": "stage",
            "SOURCE_DATE_EPOCH": "1700000000",
        }
        environ = env(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_METADATA=str(metadata),
            STUB_LOG=str(log),
            STUB_ENV=str(handed),
            STUB_BINS=bins,
            STUB_MESSAGES=str(reported),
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
            filled,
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
    covered = [rust_build.Package("core-id", "core", [])]
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.stage(covered, {}, tmp_path / "stage")
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "no bin targets in scope — nothing to ship",
        "",
        1,
        True,
    )


# The scope: cargo's default members, minus what a release leaves out.
@pytest.mark.parametrize(
    ("document", "named", "covered"),
    [
        pytest.param(
            workspace(TOOL, CORE, CHECKS),
            None,
            ["tool", "core", "checks"],
            id="every member is a default member",
        ),
        pytest.param(
            workspace(TOOL, CORE, CHECKS, default=("tool", "core")),
            None,
            ["tool", "core"],
            id="some members are not",
        ),
        pytest.param(
            workspace(TOOL, FUZZ), None, ["tool"], id="a default harness is left out"
        ),
        pytest.param(
            workspace(TOOL, EXTENSION),
            None,
            ["tool"],
            id="a default extension is left out",
        ),
        pytest.param(
            workspace(TOOL, CHECKS, default=("tool",)),
            "checks",
            ["checks"],
            id="a named package is the whole scope",
        ),
    ],
)
def test_the_scope_is_the_default_members_or_the_one_named(
    document: dict[str, object], named: str | None, covered: list[str]
) -> None:
    """Flags and packages are one answer, in cargo's order (#3330)."""
    flags, packages = rust_build.scope(document, named)
    assert flags == [f for name in covered for f in ("--package", name)]
    assert [p.name for p in packages] == covered


def test_a_named_package_the_workspace_lacks_is_cargo_s_to_refuse() -> None:
    """Its name reaches cargo, which would build the default members without."""
    assert rust_build.scope(WORKSPACE, "gone") == (["--package", "gone"], [])


def test_metadata_with_no_default_members_is_refused() -> None:
    """A cargo that does not print the key has not said what it builds."""
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.scope({"packages": [TOOL], "workspace_members": [TOOL["id"]]}, None)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "cargo metadata: workspace_default_members is not a list",
        "",
        1,
        True,
    )


def test_a_bin_outside_the_default_members_is_not_released(build: Build) -> None:
    """Test tooling with a bin is not built, staged or planned (#3330)."""
    run = build(
        {"PLAN_CLASS": "rust-binary", "PLAN_DOC_PREFIX": "sbom-cargo-"},
        document=workspace(TOOL, CHECKS, default=("tool",)),
        bins="tool tool-admin check-image",
    )
    assert run.status == 0, run.stderr
    assert run.log[-1] == (f"{BUILD} {GNU} --package tool")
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


def test_the_workspace_builds_and_stages_its_bins(build: Build) -> None:
    """Every bin of every member but the extension's, staged 0755 (#2966)."""
    run = build({})
    assert run.status == 0, run.stderr
    assert run.log == [
        f"rustup target add {GNU}",
        (f"{BUILD} {GNU} --package tool --package core"),
    ]
    assert run.staged() == {"tool": 0o755, "tool-admin": 0o755}
    assert run.stdout == (
        f"rustup done\n::notice::rust-build: staged 2 binary(ies) for {GNU} in stage\n"
    )


def test_a_member_fuzz_harness_is_not_released(build: Build) -> None:
    """Not built, staged or planned (#2960)."""
    run = build(
        {"PLAN_CLASS": "rust-binary", "PLAN_DOC_PREFIX": "sbom-cargo-"},
        document=workspace(TOOL, FUZZ),
        bins="tool tool-admin roundtrip relate",
    )
    assert run.status == 0, run.stderr
    assert run.log[-1] == (f"{BUILD} {GNU} --package tool")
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


def test_a_program_is_staged_from_the_path_cargo_reports_under_its_own_name(
    build: Build,
) -> None:
    """A Windows program's file ends in `.exe`, and cargo says so (#3332)."""
    run = build({"TARGET": MSVC}, bins="tool.exe tool-admin.exe")
    assert run.status == 0, run.stderr
    assert run.staged() == {"tool.exe": 0o755, "tool-admin.exe": 0o755}
    assert (run.work / "stage" / "tool.exe").read_text() == "bin tool.exe\n"


def test_two_packages_programs_of_one_name_are_told_apart() -> None:
    """A program is its package's: the name alone does not say whose."""
    said = "\n".join([
        artifact("one", "tool", "bin", Path("/one/tool")),
        artifact("two", "tool", "bin", Path("/two/tool")),
    ])
    assert rust_build.programs(said.encode()) == {
        ("one", "tool"): Path("/one/tool"),
        ("two", "tool"): Path("/two/tool"),
    }


def test_two_programs_that_are_one_file_are_refused(tmp_path: Path) -> None:
    """Cargo 1.97.1 warns of it, and reports one path for both packages."""
    program = tmp_path / "tool"
    program.write_text("the second's\n")
    covered = [rust_build.Package(each, each, ["tool"]) for each in ("one", "two")]
    built = {("one", "tool"): program, ("two", "tool"): program}
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.stage(covered, built, tmp_path / "stage")
    assert (str(refused.value), refused.value.annotate) == (
        "two packages both build a binary named tool",
        True,
    )
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('{"executable": "/t",', "Expecting property name enclosed in double quotes"),
        ('{"executable": "/t"}', "target is not an object"),
        ('{"executable": "/t", "target": {}}', "package_id is not a string"),
        (
            '{"executable": "/t", "target": {}, "package_id": "one"}',
            "target.name is not a string",
        ),
        (
            '{"executable": 1, "target": {"name": "t"}, "package_id": "one"}',
            "executable is not a string",
        ),
        (
            '{"executable": "\\u0000", "target": {"name": "t"}, "package_id": "one"}',
            "executable is not a path",
        ),
    ],
)
def test_a_message_that_is_not_cargo_s_shape_is_refused(line: str, why: str) -> None:
    """Refused by name, annotated, never staged from a guess."""
    with pytest.raises(findings.RefusedError) as refused:
        rust_build.programs(line.encode())
    error = refused.value
    assert str(error).startswith(f"cargo build: {why}")
    assert (error.subject, error.status, error.annotate) == ("", 1, True)


def test_one_package_is_its_whole_scope(build: Build) -> None:
    """A named package builds alone, and only its bins are staged."""
    run = build({"PACKAGE": "pg_ext"}, bins="pgrx_embed")
    assert run.status == 0, run.stderr
    assert (f"{BUILD} {GNU} --package pg_ext") in run.log
    assert run.staged() == {"pgrx_embed": 0o755}


def test_the_build_is_handed_the_determinism_inputs(build: Build) -> None:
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


def test_an_msvc_target_links_with_brepro(build: Build) -> None:
    """The linker's own switch, after the paths': four builds, one digest."""
    run = build({"TARGET": MSVC})
    assert run.handed["RUSTFLAGS"] == (
        "--remap-path-prefix=/home/runner/work/x/x=/build -C link-arg=/Brepro"
    )


@pytest.mark.parametrize(
    "target", sorted({*targets.TARGETS["rust-binary"][0]} - {MSVC})
)
def test_no_other_target_s_flags_hold_brepro(build: Build, target: str) -> None:
    """The argument is the MSVC linker's alone."""
    run = build({"TARGET": target})
    assert run.status == 0, run.stderr
    assert "/Brepro" not in run.handed["RUSTFLAGS"]


@pytest.mark.parametrize("target", ["aarch64-apple-darwin", "x86_64-apple-darwin"])
def test_a_darwin_target_links_with_wl_s(build: Build, target: str) -> None:
    """Apple's linker writes no debug map, on either architecture (#3394)."""
    run = build({"TARGET": target})
    assert run.status == 0, run.stderr
    assert run.handed["RUSTFLAGS"] == (
        "--remap-path-prefix=/home/runner/work/x/x=/build -C link-arg=-Wl,-S"
    )


@pytest.mark.parametrize("target", [MUSL, "aarch64-unknown-linux-musl"])
def test_a_musl_target_links_with_wl_s(build: Build, target: str) -> None:
    """No debug sections, the standard library's and C's alike (#3404)."""
    run = build({"TARGET": target})
    assert run.status == 0, run.stderr
    assert run.handed["RUSTFLAGS"] == (
        "--remap-path-prefix=/home/runner/work/x/x=/build -C link-arg=-Wl,-S"
    )


def test_a_windows_target_s_flags_hold_no_wl_s(build: Build) -> None:
    """The argument is a Unix compiler driver's, which MSVC's linker is not."""
    run = build({"TARGET": MSVC})
    assert run.status == 0, run.stderr
    assert "-Wl,-S" not in run.handed["RUSTFLAGS"]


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
        pytest.param([TOOL, "core"], "packages[1] is not an object", id="package"),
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
            [{"name": "tool", "targets": []}],
            "packages[0].id is not a string",
            id="package id",
        ),
        pytest.param(
            [{"id": "tool-id", "targets": []}],
            "packages[0].name is not a string",
            id="package name",
        ),
    ],
)
def test_metadata_that_is_not_cargo_s_shape_is_refused(
    build: Build, packages: object, where: str
) -> None:
    """Refused by name, where a traceback ended the step before."""
    run = build({}, document={"packages": packages})
    assert run.status == 1
    assert f"::error::rust-build: cargo metadata: {where}\n" == run.stderr
    assert run.log == []


# The licence texts (#3446).
@pytest.mark.parametrize("package_named", ["", "tool"])
def test_the_stage_is_filled_for_the_packages_that_ship(
    build: Build, package_named: str
) -> None:
    """Those with a bin alone, for the leg's target, into the stage."""
    run = build({"TARGET": MUSL, "PACKAGE": package_named})
    assert run.status == 0, run.stderr
    shipment = notices.Shipment(["tool"], MUSL)
    assert run.filled == [(notices_rust.rust, shipment, Path("stage"))]
    assert rust_build.shipments(WORKSPACE, package_named, [GNU, MUSL]) == [
        notices.Shipment(["tool"], GNU),
        shipment,
    ]


def test_the_stage_of_a_package_named_is_filled_for_it_alone(build: Build) -> None:
    """One that no release builds unnamed, as an image's crate may be."""
    document = workspace(TOOL, CHECKS, default=("tool",))
    run = build({"PACKAGE": "checks"}, document=document, bins="check-image")
    assert run.status == 0, run.stderr
    assert [shipment.packages for _, shipment, _ in run.filled] == [["checks"]]


def test_a_refused_licence_ends_it_before_the_compile(
    build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crate with no text to give costs seconds, not a build."""

    def refuses(_half: Half, _shipment: notices.Shipment, _stage: Path) -> None:
        raise findings.RefusedError("a@1.0.0 ships no licence file", annotate=True)

    monkeypatch.setattr(notices, "fill", refuses)
    run = build({})
    assert run.status == 1
    assert run.stderr == "::error::rust-build: a@1.0.0 ships no licence file\n"
    assert run.log == [f"rustup target add {GNU}"]
    assert run.staged() == {}


RUSTC_STUB = """#!/usr/bin/env bash
echo "${STUB_SYSROOT}"
"""


def test_a_staged_rust_archive_holds_both_licence_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    store: standins.Store,
) -> None:
    """The program, the repository's texts and the crates', and no more."""
    bins, work = tmp_path / "bin", tmp_path / "work"
    planted = {
        work / "LICENSES" / "0BSD.txt": "ours\n",
        tmp_path / "library" / "LICENSE": "theirs\n",
        tmp_path / "rust" / "share/doc/rust/COPYRIGHT-library.html": "std\n",
    }
    for path, text in planted.items():
        path.parent.mkdir(parents=True)
        path.write_text(text)
    track(work)
    tool = TOOL | {"manifest_path": str(work / "Cargo.toml"), "license": "0BSD"}
    library = {
        "id": "library-id",
        "name": "library",
        "version": "2.0.0",
        "manifest_path": str(tmp_path / "library" / "Cargo.toml"),
        "source": notices_rust.CRATES_IO,
        "license": "MIT",
        "targets": [],
    }
    kinds = [{"kind": None, "target": None}]
    document = workspace(tool) | {
        "packages": [tool, library],
        "resolve": {
            "nodes": [
                {
                    "id": tool["id"],
                    "deps": [{"pkg": "library-id", "dep_kinds": kinds}],
                },
                {"id": "library-id", "deps": []},
            ]
        },
    }
    (tmp_path / "metadata.json").write_text(json.dumps(document))
    release = work / "target" / GNU / "release"
    (tmp_path / "messages").write_text(messages(release, "tool tool-admin"))
    store.toolchain(bins / "cargo", stubs.CARGO_METADATA)
    store.plant(bins / "cargo-auditable", AUDITABLE_STUB)
    store.toolchain(bins / "rustup", LOGGER_STUB)
    store.toolchain(bins / "rustc", RUSTC_STUB)
    given = {
        "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
        "STUB_METADATA": str(tmp_path / "metadata.json"),
        "STUB_LOG": str(tmp_path / "log"),
        "STUB_ENV": str(tmp_path / "env"),
        "STUB_BINS": "tool tool-admin",
        "STUB_MESSAGES": str(tmp_path / "messages"),
        "STUB_STATUS": "0",
        "STUB_SYSROOT": str(tmp_path / "rust"),
        "SOURCE_DATE_EPOCH": "1700000000",
        "TARGET": GNU,
        "STAGE_DIR": "staged",
    }
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("PLAN_CLASS", raising=False)
    monkeypatch.delenv("PACKAGE", raising=False)
    monkeypatch.chdir(work)
    assert launcher.ended(lambda: rust_build.main([])) == 0
    staged = work / "staged"
    third = "THIRD-PARTY-LICENSES"
    assert {
        str(path.relative_to(staged)): stat.S_IMODE(path.stat().st_mode)
        for path in staged.rglob("*")
        if path.is_file()
    } == {
        "tool": 0o755,
        "tool-admin": 0o755,
        "LICENSES/0BSD.txt": 0o644,
        f"{third}/library@2.0.0/LICENSE": 0o644,
        f"{third}/_toolchain/COPYRIGHT-library.html": 0o644,
        f"{third}/_texts/0BSD.txt": 0o644,
        f"{third}/_texts/MIT.txt": 0o644,
    }


# The staging refusals.
def test_a_scope_with_no_bins_is_refused(build: Build) -> None:
    """A library-only scope has nothing to ship."""
    run = build({"PACKAGE": "core"}, bins="")
    assert run.status == 1
    assert (
        run.stderr == "::error::rust-build: no bin targets in scope — nothing to ship\n"
    )


def test_a_program_cargo_names_no_executable_for_is_refused(build: Build) -> None:
    """Cargo's metadata names a bin that its build does not report."""
    run = build({}, bins="tool")
    assert run.status == 1
    assert run.stderr == (
        "::error::rust-build: expected binary tool-admin was not produced\n"
    )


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
        document=workspace(TOOL, CORE, EXTENSION, package("aux", ("aux", "bin"))),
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


def test_a_commit_date_that_is_not_utf8_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    monkeypatch.setattr(notices, "fill", lambda *_: None)
    answers = {"cargo": json.dumps(WORKSPACE).encode(), "git": b"\xff\n"}

    def answer(call: Call) -> Answer:
        return Answer(out=answers.get(call.program, b""))

    with (
        answering(answer),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        rust_build.compile_and_stage({"TARGET": GNU, "STAGE_DIR": "stage"})
