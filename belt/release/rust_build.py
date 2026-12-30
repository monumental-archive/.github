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
no package, which is the workspace's default members;
build-oci-image.yml calls it with one package and stages into the image
context. Everything a release depends on lives here (the determinism
inputs, the target toolchain, the staging rule, and the plan) and a
caller states only its scope. #2191 moved it here from
`release/rust-build.sh`, messages unchanged.

WHAT MAKES THE BYTES REPRODUCIBLE (#295, #118, #778, #3394, #3332), all
of them together, and LTO and the linker's argument on darwin and
Windows are there because what stands above each was measured to be one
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
                             no strip at build time: the symbols stay,
                             and what debug sections go, the linker
                             leaves out (below). Not what keeps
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
  -C link-arg=...            what a release does not need, a platform's
                             linker is told not to write (LINKER_ARGS):
                             on darwin and Windows so that two builds
                             agree, on musl for size alone; see THE
                             LINKER below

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

THE LINKER. Apple's writes a debug map, which names each object file that
holds debug information. A C library compiled with it (ring's build
script passes `-g3` whatever the profile) reaches the linker, under fat
LTO, as a copy rustc made in a freshly named folder, so two builds name
two paths, in a file whose machine code is the same (#3394).
`--remap-path-prefix` does not reach what the linker writes. `-Wl,-S`
writes no debug map: the objects it names are gone once the build ends.
Measured on iiif-server, two cold builds on each darwin runner
(run 52036212041), whose two builds differed without either:

  setting                               digests   aarch64      x86_64
  -C link-arg=-Wl,-S                    1 of 2    13,112,648   18,860,296
  CARGO_PROFILE_RELEASE_STRIP=debuginfo 1 of 2    13,111,024   18,860,560

`.dep-v0` is whole under both. The strip setting is not the one taken:
cargo counts it into each crate's hash, so it changes the machine code
too.

MSVC's stamps the time into the file's header and into `.rdata`, which
SOURCE_DATE_EPOCH does not reach (#3332). `/Brepro` is its own switch for
the same bytes. Measured on `windows-2025` (image
`win25-vs2026 20261213.340.1`, Rust 1.100.1), four cold legs a row, each
on a runner of its own:

  setting                 distinct .exe   distinct .pdb
  none                    4               4
  -C link-arg=/Brepro     1               4

Without it `.text`, `.data`, `.pdata`, `.dep-v0` and `.reloc` agree. The
`.pdb` differs in every build, and is not shipped: what is staged is the
program alone.

On musl darwin's argument is for SIZE, and for one rule on every
platform: two builds agree without it and with it. The release profile
makes no debug information, but Rust's standard library, ring's C and
musl's libc bring theirs, about a sixth of a binary, and `-Wl,-S` leaves
the `.debug_*` sections out (#3404). Measured on iiif-server (run
52045186318):

  setting               aarch64      x86_64
  none                  18,968,288   27,072,088
  -C link-arg=-Wl,-S    15,073,984   22,585,480

Code, data, unwinding tables and `.dep-v0` are the same bytes, and every
function and object keeps its symbol. What a backtrace loses is the file
and line of the standard library's own frames.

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
signed. Distro-signed via Ubuntu's own mirrors. On Windows the linker
and the libraries it links are the image's, as the SDK is on macOS.

THE SCOPE is cargo's own metadata: which packages a bare `cargo build`
builds (`workspace_default_members`, #3330) and which of them ship
binaries, because the build's directory also holds build scripts and
deps and a glob over it would ship someone else's bytes. Where each
program is, and what its file is called, is cargo's to say too (#3332):
the build reports each one it made, and it is staged under that name,
`<bin>.exe` on Windows. Each package is named
with `--package`, never reached through `--workspace`: cargo unifies
features over the packages one command builds, so a member that is not
shipped could change the binary that is.
Staging copies each binary with mode 0755 asserted, not inherited, so a
COPY into an image cannot depend on the checkout's umask.

THE LICENCES. The stage holds, beside the binaries, the repository's own
licence texts and those of every crate compiled in, for the target:
belt/release/notices.py (#3446), called before the compile.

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
                         workspace's default members minus what a
                         release leaves out
                         (belt/release/exclude_flags.py, #2966)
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
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    inputs,
    pinned,
    tracked,
    workflow_command,
)
from belt.release import exclude_flags, notices, notices_rust

if TYPE_CHECKING:
    from collections.abc import Iterable

# What each platform's linker is told so that it leaves out what a release
# does not need, by the end of the target's name.
LINKER_ARGS = {
    "-apple-darwin": "-Wl,-S",
    "-linux-musl": "-Wl,-S",
    "-windows-msvc": "/Brepro",
}


class Package(NamedTuple):
    """A workspace member, by cargo's id and name, and the bins it ships."""

    id: str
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
        Its id, its name, and each target whose kinds include `bin`.

    """
    package = decoded.as_object(value, where)
    bins = []
    for i, t in enumerate(decoded.as_array(package.get("targets"), f"{where}.targets")):
        target = decoded.as_object(t, f"{where}.targets[{i}]")
        if "bin" in decoded.as_array(target.get("kind"), f"{where}.targets[{i}].kind"):
            bins.append(
                decoded.as_str(target.get("name"), f"{where}.targets[{i}].name")
            )
    return Package(
        decoded.as_str(package.get("id"), f"{where}.id"),
        decoded.as_str(package.get("name"), f"{where}.name"),
        bins,
    )


def released(document: dict[str, object], package: str | None) -> list[Package]:
    """Read the packages a release builds from cargo's metadata.

    The one named, or cargo's default members minus what a release
    leaves out. Metadata that is not the shape cargo prints is the
    reader's refusal.

    Returns:
        Each package, in cargo's order.

    """
    every = [
        member(p, f"packages[{i}]")
        for i, p in enumerate(decoded.as_array(document.get("packages"), "packages"))
    ]
    if package:
        return [p for p in every if p.name == package]
    key = "workspace_default_members"
    default = decoded.as_array(document.get(key), key)
    left = exclude_flags.left_out(document)
    return [p for p in every if p.id in default and p.name not in left]


def scope(
    document: dict[str, object], package: str | None
) -> tuple[list[str], list[Package]]:
    """Name the build's scope as cargo flags and as the packages it covers.

    A named package is cargo's to refuse when the workspace has none.

    Returns:
        The scope flags, and the packages they build.

    Raises:
        findings.RefusedError: the metadata is not the shape cargo prints, by
            the reader's reason (#1676).

    """
    try:
        covered = released(document, package)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"cargo metadata: {err}", annotate=True) from err
    names = [package] if package else [p.name for p in covered]
    return [flag for name in names for flag in ("--package", name)], covered


def shipments(
    document: dict[str, object], package: str | None, targets: Iterable[str]
) -> list[notices.Shipment]:
    """Say what the build of a workspace compiles in, for each target.

    `document` and `package` are `scope`'s, whose refusal this is.

    Returns:
        A shipment for each target, of the packages that ship a binary.

    """
    _, covered = scope(document, package)
    names = [p.name for p in covered if p.bins]
    return [notices.Shipment(names, target) for target in targets]


def program(message: dict[str, object]) -> tuple[tuple[str, str], Path] | None:
    """Read the program one of cargo's messages says it built.

    Returns:
        Its package's id and its target's name, and where it is; None for
        a message of anything else, which names no executable.

    """
    executable = message.get("executable")
    if executable is None:
        return None
    target = decoded.as_object(message.get("target"), "target")
    named = (
        decoded.as_str(message.get("package_id"), "package_id"),
        decoded.as_str(target.get("name"), "target.name"),
    )
    return named, decoded.as_path(executable, "executable")


def programs(said: bytes) -> dict[tuple[str, str], Path]:
    """Read where each program is from what the build reported (#3332).

    cargo writes one JSON object a line. A line that opens none is a
    procedural macro's own words, which cargo passes on.

    Returns:
        Each program's path, by its package's id and its target's name.

    Raises:
        findings.RefusedError: a message is not the shape cargo prints, by
            the reader's reason.

    """
    lines = [line for line in decoded.lines(said) if line.startswith(b"{")]
    try:
        found = [
            program(
                decoded.as_object(
                    decoded.load_json(line),
                    "message",  # pragma: no mutate -- a line that opens an object decodes to one, or not at all
                )
            )
            for line in lines
        ]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"cargo build: {err}", annotate=True) from err
    return dict(filter(None, found))


def stage(
    covered: list[Package], built: dict[tuple[str, str], Path], stage_dir: Path
) -> int:
    """Copy every bin in scope into the stage, mode 0755.

    Each from where the build reported it, under that file's name.

    Returns:
        How many were staged.

    Raises:
        findings.RefusedError: nothing to ship, a binary was not produced,
            or two are one file, the second built over the first.

    """
    wanted = [(p.id, b) for p in covered for b in p.bins]
    if not wanted:
        raise findings.RefusedError(
            "no bin targets in scope — nothing to ship", annotate=True
        )
    files: dict[str, Path] = {}
    for each in wanted:
        if each not in built:
            raise findings.RefusedError(
                f"expected binary {each[1]} was not produced", annotate=True
            )
        file = built[each]
        if file.name in files:
            raise findings.RefusedError(
                f"two packages both build a binary named {each[1]}", annotate=True
            )
        files[file.name] = file
    stage_dir.mkdir(parents=True, exist_ok=True)
    for name, file in files.items():
        shutil.copyfile(file, stage_dir / name)
        (stage_dir / name).chmod(0o755)
    return len(files)


def inventory(environ: dict[str, str]) -> Inventory | None:
    """Read the inventory plan the caller asked for.

    A class with no document prefix is the input reader's refusal.

    Returns:
        The plan's class and document naming; None when PLAN_CLASS is
        empty, as on the repro legs, which prove bytes.

    """
    klass = environ.get("PLAN_CLASS")
    if not klass:
        return None
    prefix = inputs.required(
        "PLAN_DOC_PREFIX", "a plan names a document", env=environ, annotate=True
    )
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
    lines = []
    for name in sorted({p.name for p in covered if p.bins}):
        entry: dict[str, object] = {
            "class": asked.klass,
            "doc": asked.prefix + name,
            "params": {"cargoPackage": name},
        }
        if asked.suffix:
            entry["artifact"] = name + asked.suffix
        entries.append(entry)
        lines.append(f"plans inventory {asked.prefix}{name} for package {name}")
    return entries, lines


def compiled(
    target: str, flags: list[str], environ: dict[str, str]
) -> dict[tuple[str, str], Path]:
    """Build a scope for a target, reproducibly (the module docstring).

    Returns:
        Where each program is, as `programs` reads it.

    """
    epoch = environ.get("SOURCE_DATE_EPOCH")
    if not epoch:
        command = ["log", "-1", "--pretty=%ct"]
        epoch = decoded.load_text(
            tracked.answer("date the last commit", command)
        ).strip()
    workspace = environ.get("GITHUB_WORKSPACE") or str(Path.cwd())
    rustflags = [
        f"--remap-path-prefix={workspace}=/build",
        *(
            f"-C link-arg={argument}"
            for platform, argument in LINKER_ARGS.items()
            if target.endswith(platform)
        ),
    ]
    # Set outright rather than appended: this command owns the flag set,
    # so a caller's job-level RUSTFLAGS cannot half-apply it.
    build_env = environ | {
        "SOURCE_DATE_EPOCH": epoch,
        "CARGO_INCREMENTAL": "0",
        "CARGO_PROFILE_RELEASE_STRIP": "false",
        "CARGO_PROFILE_RELEASE_LTO": "fat",
        "RUSTFLAGS": " ".join(rustflags),
    }
    # cargo-auditable run as cargo would run it, its subcommand first:
    # the binary the caller pinned, by name. Its report is read here, and
    # what the compiler says to a person stays on stderr.
    build = subprocess.run(
        [
            "cargo-auditable",
            "auditable",
            "build",
            "--locked",
            "--release",
            "--message-format=json-render-diagnostics",
            "--target",
            target,
            *flags,
        ],
        check=True,
        env=build_env,
        stdout=subprocess.PIPE,
    )
    return programs(build.stdout)


def compile_and_stage(environ: dict[str, str]) -> None:
    """Install the target, build it reproducibly, stage it and plan it.

    An input not set (the reader's refusal), before any tool runs, a
    workspace cargo cannot describe (#2444) and a build that shipped
    nothing (`stage`'s) each end it at the launcher.
    """
    target = inputs.required("TARGET", env=environ, annotate=True)
    stage_dir = inputs.required("STAGE_DIR", env=environ, annotate=True)
    asked = inventory(environ)
    document, package = cargo_workspace.workspace(), environ.get("PACKAGE")
    flags, covered = scope(document, package)
    (shipment,) = shipments(document, package, [target])
    subprocess.run([pinned.toolchain("rustup"), "target", "add", target], check=True)
    if target.endswith("-linux-musl"):
        subprocess.run(["sudo", "apt-get", "update", "-qq"], check=True)
        subprocess.run(
            ["sudo", "apt-get", "install", "-y", "-qq", "musl-tools"], check=True
        )
    # Before the compile, so that a crate with no licence text to give
    # refuses the release in seconds.
    notices.fill(notices_rust.rust, shipment, Path(stage_dir))
    staged = stage(covered, compiled(target, flags, environ), Path(stage_dir))
    workflow_command.notice(
        f"rust-build: staged {staged} binary(ies) for {target} in {stage_dir}"
    )
    if asked is not None:
        entries, planned = plan(covered, asked)
        plan_dir = Path(environ.get("PLAN_DIR") or "plan")
        plan_dir.mkdir(parents=True, exist_ok=True)
        (plan_dir / "plan.json").write_text(json.dumps(entries, indent=2) + "\n")
        for line in planned:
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
    return 0
