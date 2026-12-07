"""The org's Rust release compile, stated once (#775).

Org canon: docs/release.md, "The compile lives outside the Dockerfile".

Two classes ship a Rust binary the org signs: `rust-binary`, whose
artifact IS the binary, and `oci-image`, whose artifact is an image
with a binary inside it. Before this command they compiled through two
copies of one recipe: build-rust-binary.yml's own steps, and a
`prepare` script every image consumer wrote for itself (measured
2026-08-21: release-lab's and iiif-server's were the same 25 lines
with one binary name changed, #775). A second copy of a compile is a
second set of reproducibility flags to forget, and the inventory plan
the SBOM aggregator needs (#537) existed on only one of them, which is
what made an oci-image-only repository unpublishable (#773).

So: one definition, two callers. build-rust-binary.yml calls it with
the whole workspace; build-oci-image.yml calls it with one package and
stages into the image context. Everything a release depends on lives
here (the determinism inputs, the target toolchain, the staging rule,
and the plan) and a caller states only its scope. #2191 moved it here
from `release/rust-build.sh`, messages unchanged.

WHAT MAKES THE BYTES REPRODUCIBLE (#295, #118, #778), all five
together, and the fifth is there because four was measured to be one
short:

  SOURCE_DATE_EPOCH          the released commit's own time, so the
                             same tag rebuilds to the same bytes on any
                             machine on any day. Measured: two clean
                             builds of one crate differ without it and
                             are byte-identical with it, because a
                             build script that stamps a time has
                             nothing else to read.
  CARGO_INCREMENTAL=0        incremental artifacts embed local state
  --remap-path-prefix        no runner paths inside the binary
  CARGO_PROFILE_RELEASE_STRIP=false
                             no strip at build time. Not what keeps
                             cargo-auditable's .dep-v0 section, the
                             dependency surface a scanner reads out of
                             published bytes: it is non-allocated
                             PROGBITS, GNU strip keeps it at
                             --strip-debug and --strip-unneeded, and
                             only llvm-strip --strip-all removes it
                             (measured, #1274)
  CARGO_PROFILE_RELEASE_LTO=fat
                             the release profile's default is thin
                             LOCAL LTO across 16 codegen units, and
                             that path does not reproduce (#778); see
                             LTO below

LTO. Cargo's release default is `lto = false`, which is NOT "no LTO":
it performs thin LOCAL LTO across the profile's 16 codegen units, and
that path does not reproduce. Measured on x86_64 GitHub runners, four
independently allocated legs per candidate, cold, through this very
compile (iiif-server probe runs 32514356144 and 32514981377):

  candidate            distinct digests / 4 legs   size      mean s
  baseline (default)   4                           23.7 MB   141
  codegen-units=1      4                           20.4 MB   148
  lto="off"            4                           27.4 MB   118
  lto="fat"            1                           18.2 MB   184
  both                 1                           17.0 MB   182

THE OBVIOUS CANDIDATE IS FALSIFIED, which is why the reasoning sits
here rather than a bare flag. `codegen-units=1` removes every
`.llvm.<hash>` symbol (rustc disables the local LTO entirely at one
codegen unit), so `.strtab` becomes identical and the binaries still
differ four ways out of four. Per-section digests say why: the sections
that vary are `.note.gnu.build-id` (a hash of the content, so a
consequence) and `.text` itself. The machine code varies, not just the
symbol table, and only whole-graph LTO makes it stop. iiif-server
v0.2.0's failure looked narrower than it was.

`codegen-units=1` is deliberately NOT set beside it: measured
insufficient alone, measured unnecessary with fat, and it costs
front-half parallelism that grows with the workspace. The cost, stated
rather than discovered: +30% wall time and -23% size on that graph, and
fat LTO's peak memory scales with the whole dependency graph, so a much
larger workspace on a 7 GB runner could meet a limit thin-local never
did. Checked before adopting: the `.dep-v0` section survives fat LTO
(2881 bytes in the measured binaries), so the dependency surface a
scanner reads is intact.

`auditable`: the shipped binary carries its dependency tree in the
.dep-v0 linker section, so image and binary scanners see the Rust
surface of the artifact itself (docs/dependency-track.md).
cargo-auditable is a build input like the toolchain itself, pinned in
the caller's own mise config: `belt caller-pins install` refuses it
unpinned, and the job installs exactly that pin.

THE TARGET TOOLCHAIN, installed identically on every leg. musl-tools
is unconditional on the Linux musl legs, deliberately: Rust's *-musl
targets bundle their own musl libc and self-link pure Rust, but one C
dependency (ring, mimalloc, both in the org's locks) needs a
musl-targeting C compiler, and a transitive C dep can arrive in any
PR. Identical environments beat conditional ones on a path that gets
signed. Distro-signed via Ubuntu's own mirrors.

THE SCOPE is cargo's own metadata: which packages exist and which of
them ship binaries, because target/<triple>/release also holds build
scripts and deps and a glob over it would ship someone else's bytes.
Staging copies each binary with mode 0755 asserted, not inherited, so a
COPY into an image cannot depend on the checkout's umask.

THE INVENTORY PLAN is the artifact-to-package mapping as data, emitted
where it is certain: here, in the job that just built the artifact from
cargo's own metadata (#537). The sbom job derives each package's
closure from it on the prove leg, so no caller ever declares (and
drifts) a second copy of what this build knows. Every leg states the
same mapping; the sbom job collapses identical entries and refuses
divergent ones.

Inputs are environment variables, like the release steps' other
commands:

  TARGET                 rust target triple (required)
  PACKAGE                one cargo package to build; empty builds the
                         whole workspace
  EXCLUDE                comma-separated workspace members to leave
                         alone (workspace scope only: the
                         pgrx-extension crate above all, which builds
                         only inside its Postgres container)
  STAGE_DIR              directory the staged binaries land in
                         (required)
  PLAN_CLASS             evidence class to emit an inventory plan for;
                         empty emits none (the repro legs prove bytes,
                         not inventories)
  PLAN_DOC_PREFIX        document-name prefix for the plan, e.g.
                         sbom-cargo- or sbom-image-. The prefix names
                         what the artifact IS; the params name what it
                         is MADE OF, and the two disagreeing silently
                         is the #544 defect
  PLAN_ARTIFACT_SUFFIX   appended to the package name to name the
                         DOCUMENT apart from the package, when one
                         package ships as more than one artifact
  PLAN_DIR               directory the plan lands in (default: plan)
  SOURCE_DATE_EPOCH      normally supplied by the caller; derived from
                         the checked-out commit when it is not

Exit status: 0 built and staged, 1 refused, else the failing tool's.
"""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

from belt import cargo_workspace, decoded, findings, workflow_command


class RefusedError(Exception):
    """A refusal; the message is the finding."""


class Package(NamedTuple):
    """A workspace member, and the bin targets it ships."""

    name: str
    bins: list[str]


class Inventory(NamedTuple):
    """The inventory plan a caller asked for."""

    klass: str
    prefix: str
    suffix: str | None


def member(value: object, where: str) -> Package:
    """Read one package of cargo's metadata, `where` naming it.

    A package or field that is not the shape cargo prints is the
    reader's refusal, naming it.

    Returns:
        Its name, and each target whose kinds include `bin`.

    """
    package = decoded.as_object(value, where)
    bins = []
    for i, t in enumerate(decoded.as_array(package.get("targets"), f"{where}.targets")):
        target = decoded.as_object(t, f"{where}.targets[{i}]")
        if "bin" in decoded.as_array(target.get("kind"), f"{where}.targets[{i}].kind"):
            bins.append(
                decoded.as_str(target.get("name"), f"{where}.targets[{i}].name")
            )
    return Package(decoded.as_str(package.get("name"), f"{where}.name"), bins)


def packages() -> list[Package]:
    """Read the workspace's packages from cargo's metadata.

    A cargo that fails, or prints what is not a JSON object, ends the
    step at the launcher (#2444).

    Returns:
        Each package, as cargo lists them.

    Raises:
        RefusedError: the metadata is not the shape cargo prints, by
            the reader's reason (#1676).

    """
    document = cargo_workspace.workspace()
    try:
        return [
            member(p, f"packages[{i}]")
            for i, p in enumerate(
                decoded.as_array(document.get("packages"), "packages")
            )
        ]
    except decoded.UndecodableError as err:
        msg = f"cargo metadata: {err}"
        raise RefusedError(msg) from err


def scope(
    every: list[Package], package: str | None, exclude: str
) -> tuple[list[str], list[Package]]:
    """Name the build's scope as cargo flags and as the packages it covers.

    Returns:
        The scope flags, and the packages they build.

    """
    if package:
        return ["--package", package], [p for p in every if p.name == package]
    flags = ["--workspace"]
    members = [m for m in exclude.replace(" ", "").split(",") if m]
    for m in members:
        flags += ["--exclude", m]
    return flags, [p for p in every if p.name not in members]


def stage(covered: list[Package], target: str, stage_dir: Path) -> int:
    """Copy every bin in scope into the stage, mode 0755.

    Returns:
        How many were staged.

    Raises:
        RefusedError: nothing to ship, or a binary was not produced.

    """
    names = sorted({b for p in covered for b in p.bins})
    if not names:
        msg = "no bin targets in scope — nothing to ship"
        raise RefusedError(msg)
    stage_dir.mkdir(parents=True, exist_ok=True)
    for b in names:
        src = Path("target") / target / "release" / b
        if not os.access(src, os.X_OK):
            msg = f"expected binary {src} was not produced"
            raise RefusedError(msg)
        shutil.copyfile(src, stage_dir / b)
        (stage_dir / b).chmod(0o755)
    return len(names)


def inventory(environ: dict[str, str]) -> Inventory | None:
    """Read the inventory plan the caller asked for.

    Returns:
        The plan's class and document naming; None when PLAN_CLASS is
        empty, as on the repro legs, which prove bytes.

    Raises:
        RefusedError: a class with no document prefix.

    """
    klass = environ.get("PLAN_CLASS")
    if not klass:
        return None
    prefix = environ.get("PLAN_DOC_PREFIX")
    if not prefix:
        msg = "PLAN_CLASS is set but PLAN_DOC_PREFIX is not — a plan names a document"
        raise RefusedError(msg)
    return Inventory(klass, prefix, environ.get("PLAN_ARTIFACT_SUFFIX"))


def plan(
    covered: list[Package], asked: Inventory
) -> tuple[list[dict[str, object]], list[str]]:
    """Map each package in scope that ships a bin to its inventory document.

    Returns:
        The plan's entries, one per package in name order, and the notice
        line for each.

    """
    entries: list[dict[str, object]] = []
    notices = []
    for name in sorted({p.name for p in covered if p.bins}):
        entry: dict[str, object] = {
            "class": asked.klass,
            "doc": asked.prefix + name,
            "params": {"cargoPackage": name},
        }
        if asked.suffix:
            entry["artifact"] = name + asked.suffix
        entries.append(entry)
        notices.append(f"plans inventory {asked.prefix}{name} for package {name}")
    return entries, notices


def compile_and_stage(environ: dict[str, str]) -> None:
    """Install the target, build it reproducibly, stage it and plan it.

    Raises:
        RefusedError: an input is missing, or the build shipped nothing.

    """
    target = environ.get("TARGET")
    if not target:
        msg = "TARGET is unset"
        raise RefusedError(msg)
    stage_dir = environ.get("STAGE_DIR")
    if not stage_dir:
        msg = "STAGE_DIR is unset"
        raise RefusedError(msg)
    asked = inventory(environ)
    flags, covered = scope(
        packages(), environ.get("PACKAGE"), environ.get("EXCLUDE", "")
    )
    subprocess.run(["rustup", "target", "add", target], check=True)
    if target.endswith("-linux-musl"):
        subprocess.run(["sudo", "apt-get", "update", "-qq"], check=True)
        subprocess.run(
            ["sudo", "apt-get", "install", "-y", "-qq", "musl-tools"], check=True
        )
    epoch = (
        environ.get("SOURCE_DATE_EPOCH")
        or subprocess.run(
            ["git", "log", "-1", "--pretty=%ct"],
            check=True,
            stdout=subprocess.PIPE,
            text=True,  # pragma: no mutate -- Popen hands cargo a bytes epoch as it does a str one
        ).stdout.strip()
    )
    workspace = environ.get("GITHUB_WORKSPACE") or str(Path.cwd())
    # Set outright rather than appended: this command owns the flag set,
    # so a caller's job-level RUSTFLAGS cannot half-apply it.
    build_env = environ | {
        "SOURCE_DATE_EPOCH": epoch,
        "CARGO_INCREMENTAL": "0",
        "CARGO_PROFILE_RELEASE_STRIP": "false",
        "CARGO_PROFILE_RELEASE_LTO": "fat",
        "RUSTFLAGS": f"--remap-path-prefix={workspace}=/build",
    }
    # cargo-auditable run as cargo would run it, its subcommand first:
    # the binary the caller pinned, by name.
    subprocess.run(
        [
            "cargo-auditable",
            "auditable",
            "build",
            "--locked",
            "--release",
            "--target",
            target,
            *flags,
        ],
        check=True,
        env=build_env,
    )
    staged = stage(covered, target, Path(stage_dir))
    workflow_command.notice(
        f"rust-build: staged {staged} binary(ies) for {target} in {stage_dir}"
    )
    if asked is not None:
        entries, notices = plan(covered, asked)
        plan_dir = Path(environ.get("PLAN_DIR") or "plan")
        plan_dir.mkdir(parents=True, exist_ok=True)
        (plan_dir / "plan.json").write_text(json.dumps(entries, indent=2) + "\n")
        for line in notices:
            workflow_command.notice(line)


def main(argv: list[str]) -> int:
    """Run the Rust release compile.

    Returns:
        The exit status: 0 staged, 1 refused, else the failing tool's.

    """
    argparse.ArgumentParser(
        prog="belt rust-build",
        description="Build, stage and plan a Rust release binary",
    ).parse_args(argv)
    try:
        compile_and_stage(dict(os.environ))
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    except RefusedError as e:
        findings.finding("", str(e), annotate=True)
        return 1
    return 0
