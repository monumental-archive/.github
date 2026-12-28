"""lint:fuzz-build, and the committed corpus of a cargo-fuzz target (#1889).

`copy(target, dest)` copies every TRACKED file under
`fuzz/corpus/<target>/` into `dest`, keeping its path below the corpus
directory, links followed: a seed that is a link to a fixture is the
fixture's bytes, and neither cargo fuzz nor libFuzzer follows a link
(iiif-server's `master_open`, measured: "The corpus does not contain
program-input files"). The tree's corpus directory is never handed to a
tool, so an untracked local find is never read. Run from the repository
root.

The nightly search (belt/fuzz_search_rust.py) starts from this copy and
lint:fuzz-build's replay is made from it, so the corpus the gate
replays and the corpus the search starts from cannot differ.

`main` is lint:fuzz-build's logic (#2191); the task's file has the
reasons (#316, #374, #1889, #2930). In order:

  no fuzz/Cargo.toml tracked is the skip, `lint:fuzz-build: no fuzz/,
  skipped` (#2706);
  cargo-fuzz missing is red: the belt's `fuzz` environment holds it, and
  the repository has not included that file (#3460);
  the harness is a member of the repository's one workspace (#2930), so
  one dependency graph has one lockfile: a tracked fuzz/Cargo.lock is
  red, and so is a `workspace` key in fuzz/Cargo.toml, each with its
  remedy; a manifest that does not parse is left to cargo, which
  reports its own parse error;
  Cargo.lock untracked is red: an unlocked build is not deterministic;
  a harness cargo does not name among the root workspace's members is
  red, asked before the probe because cargo calls the lockfile such a
  crate has not got a lockfile refusal too;
  `cargo metadata --locked` is the probe, which cannot write: a
  lockfile refusal (both measured dialects end "--locked was passed to
  prevent this") is called stale with its remedy, any other failure is
  passed through with no remedy, cargo's words kept either way;
  `cargo fuzz build -s none`, then `cargo fuzz list`, the targets: a
  failure of either ends the lint with cargo's status, cargo's output
  on the terminal as it ran; the build and each replay below take
  cargo's own release profile, never the repository's (`environment`,
  #3163), as the search and the measurement do, and on macOS link with
  each coverage hook named to Apple's linker (#3353);
  every target needs at least one tracked seed, each one missing named,
  one refusal each;
  each target's copy is replayed once with no mutation (`-runs=0`) from
  a scratch directory, which `-artifact_prefix=` also names, after
  cargo-fuzz's own fuzz/artifacts/<target>/, so libFuzzer neither reads
  nor writes the tree (a lint must not write, #374); every failing
  target is named, libFuzzer's report after it;
  green counts the targets and the seeds.

Usage:
  belt fuzz-corpus                    (in the repository, from its root)

Exit 0 green or skipped, 1 with a finding, else cargo's status.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import (
    cargo_workspace,
    decoded,
    findings,
    gate_surface,
    mise_config,
    pinned,
    tracked,
)
from belt.skipped import skipped

MANIFEST = "fuzz/Cargo.toml"
ROOT = "Cargo.toml"
LOCK = "Cargo.lock"
SECOND_LOCK = "fuzz/Cargo.lock"
VERSION = ("--format-version", "1")
RUN = ("fuzz", "run", "-s", "none")

# cargo's release profile, each key at cargo's documented default. These
# override the workspace's profile and nothing cargo-fuzz passes itself,
# which goes by flags.
RELEASE = {
    "CARGO_PROFILE_RELEASE_OPT_LEVEL": "3",
    "CARGO_PROFILE_RELEASE_DEBUG": "false",
    "CARGO_PROFILE_RELEASE_STRIP": "none",
    "CARGO_PROFILE_RELEASE_DEBUG_ASSERTIONS": "false",
    "CARGO_PROFILE_RELEASE_OVERFLOW_CHECKS": "false",
    "CARGO_PROFILE_RELEASE_LTO": "false",
    "CARGO_PROFILE_RELEASE_PANIC": "unwind",
    "CARGO_PROFILE_RELEASE_INCREMENTAL": "false",
    "CARGO_PROFILE_RELEASE_CODEGEN_UNITS": "16",
    "CARGO_PROFILE_RELEASE_RPATH": "false",
}

# Every coverage hook the flags cargo-fuzz passes on macOS can emit, as
# Apple's linker spells it, a leading underscore before the C name. The
# source is https://clang.llvm.org/docs/SanitizerCoverage.html: inline
# 8-bit counters, the PC table, indirect calls, and the comparison,
# division and GEP traces.
COVERAGE_HOOKS = (
    "___sanitizer_cov_8bit_counters_init",
    "___sanitizer_cov_pcs_init",
    "___sanitizer_cov_trace_pc_indir",
    "___sanitizer_cov_trace_switch",
    "___sanitizer_cov_trace_cmp1",
    "___sanitizer_cov_trace_cmp2",
    "___sanitizer_cov_trace_cmp4",
    "___sanitizer_cov_trace_cmp8",
    "___sanitizer_cov_trace_const_cmp1",
    "___sanitizer_cov_trace_const_cmp2",
    "___sanitizer_cov_trace_const_cmp4",
    "___sanitizer_cov_trace_const_cmp8",
    "___sanitizer_cov_trace_div4",
    "___sanitizer_cov_trace_div8",
    "___sanitizer_cov_trace_gep",
)

STALE = "--locked was passed to prevent this"
# No cargo-fuzz on PATH, the search's refusal too (belt/fuzz_search_rust.py).
NO_CARGO_FUZZ = "cargo-fuzz missing — the belt's fuzz environment holds it:"
INCLUDE = ("include its file in mise.fuzz.toml, as the scaffold's does",)
ONE_LOCK = (
    f"the harness is a member of the repository's workspace, locked by {LOCK}",
    f"fix with: git rm {SECOND_LOCK}",
)
ONE_WORKSPACE = (
    (
        "the harness is a member of the repository's workspace: delete the"
        f' table, and name "fuzz" in the [workspace] members of {ROOT}'
    ),
)
JOIN = (f'name "fuzz" in the [workspace] members of {ROOT}, and not in its exclude',)
REFRESH = ("fix with: cargo update --workspace",)
SEED = (
    (
        "commit seed inputs under fuzz/corpus/<target>/ — the gate replays"
        " them on every pull request"
    ),
    "and make sure fuzz/.gitignore does not ignore corpus/",
)
FIX = (
    (
        "every tracked file under fuzz/corpus/<target>/ is replayed once;"
        " fix the target or the seed"
    ),
)


def linking(env: dict[str, str], *flags: str) -> dict[str, str]:
    """Add linker flags to an environment, after its own RUSTFLAGS.

    cargo-fuzz puts its own flags before the RUSTFLAGS it finds.

    Returns:
        The environment with them.

    """
    had = env.get("RUSTFLAGS")
    return env | {"RUSTFLAGS": " ".join(filter(None, (had, *flags)))}


def environment() -> dict[str, str]:
    """Name the environment every cargo-fuzz build is started with (#3163).

    cargo reads profiles from the workspace root alone, so a harness
    that is a member would build with the profile the repository wrote
    for what it ships, and one tuned for size does not link sanitized.

    cargo links a dependency's `cdylib` when it builds it, before the
    final target brings the fuzzer's runtime, which defines the coverage
    hooks. GNU's linker allows a shared library undefined symbols;
    Apple's refuses each one not named to it (#3353). A symbol outside
    COVERAGE_HOOKS stays its error.

    Returns:
        The caller's, with cargo's own release profile; on macOS, each
        of COVERAGE_HOOKS allowed after whatever RUSTFLAGS the caller
        set.

    """
    env = os.environ | RELEASE
    if sys.platform == "darwin":
        env = linking(env, *(f"-Clink-arg=-Wl,-U,{hook}" for hook in COVERAGE_HOOKS))
    return env


def copy(target: str, dest: Path) -> int:
    """Copy a target's tracked corpus into `dest`.

    Returns:
        The number of files copied.

    Raises:
        findings.RefusedError: git cannot be started to list the corpus,
            or a file cannot be copied, naming the step. A git that
            refuses raises the one error.

    """
    prefix = f"fuzz/corpus/{target}/"
    try:
        files = tracked.tracked(prefix)
    except OSError as err:
        raise findings.RefusedError(f"git could not list the tracked {prefix}") from err
    for file in files:
        to = dest / file.removeprefix(prefix)
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, to)
        except OSError as err:
            raise findings.RefusedError(
                f"could not copy {file} out of the tree"
            ) from err
    return len(files)


def said(text: str) -> None:
    """Pass a tool's captured words through, as the shell's printf did."""
    sys.stderr.write(text.rstrip("\n") + "\n")


def rooted() -> bool:
    """Ask whether fuzz/Cargo.toml declares a workspace of its own.

    Returns:
        True when it parses with a `workspace` key; False when it has
        none, or when TOML refuses it, which cargo then reports.

    """
    try:
        table = decoded.toml_file(Path(MANIFEST))
    except decoded.UndecodableError:
        return False
    return "workspace" in table


def member() -> bool:
    """Ask cargo whether the root workspace names the harness a member.

    Returns:
        True when one of its members is fuzz/Cargo.toml's package.

    """
    root = cargo_workspace.workspace(("--manifest-path", ROOT))
    harness = str(Path.cwd() / MANIFEST)
    return any(
        package.manifest_path == harness
        for package in gate_surface.members(gate_surface.metadata(root))
    )


def guard() -> None:
    """Hold the tool, the one lockfile and the membership, before the probe.

    Raises:
        findings.RefusedError: cargo-fuzz is missing, the harness has a
            lockfile or a workspace of its own, the root lockfile is
            not tracked, or the root workspace has no such member.

    """
    if shutil.which("cargo-fuzz") is None:
        raise findings.RefusedError(
            NO_CARGO_FUZZ, [*INCLUDE, *mise_config.untracked("fuzz")]
        )
    if tracked.has(SECOND_LOCK):
        raise findings.RefusedError(
            f"{SECOND_LOCK} is committed — one dependency graph has two lockfiles",
            ONE_LOCK,
        )
    if rooted():
        raise findings.RefusedError(
            f"{MANIFEST} declares a [workspace] table — the harness is a second"
            " workspace",
            ONE_WORKSPACE,
        )
    if not tracked.has(LOCK):
        raise findings.RefusedError(
            f"{LOCK} is not committed — an unlocked fuzz build is not deterministic"
        )
    if not member():
        raise findings.RefusedError(
            f"{MANIFEST} is not a member of the repository's workspace", JOIN
        )


def locked() -> bool:
    """Prove the lockfile current with a command that cannot write it.

    Returns:
        True when cargo resolves under --locked; False after a finding.

    """
    probe = subprocess.run(
        [
            pinned.toolchain("cargo"),
            "metadata",
            "--locked",
            "--manifest-path",
            ROOT,
            *VERSION,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if probe.returncode == 0:
        return True
    if STALE in probe.stderr:
        findings.finding(
            "",
            f"{LOCK} is stale — it would be rewritten by the build",
            REFRESH,
        )
    else:
        findings.finding("", "the workspace does not resolve — cargo says:")
    said(probe.stderr)
    return False


def seeded(targets: list[str], scratch: Path) -> int:
    """Copy each target's corpus to the scratch directory.

    A copy that fails is its refusal, raised before any target is
    judged.

    Returns:
        The seeds copied.

    Raises:
        ExceptionGroup: one refusal per target with no tracked seed, in
            the listing's order.

    """
    seeds = 0
    missing: list[findings.RefusedError] = []
    for target in targets:
        count = copy(target, scratch / target)
        if count == 0:
            missing.append(
                findings.RefusedError(
                    f"fuzz target '{target}' has no committed corpus"
                    f" (no tracked file under fuzz/corpus/{target}/)",
                    SEED,
                )
            )
        seeds += count
    if missing:
        raise ExceptionGroup("fuzz targets with no committed corpus", missing)
    return seeds


def replay(scratch: Path) -> tuple[str, ...]:
    """Name libFuzzer's flags for one replay: no mutation, artifacts in scratch.

    Returns:
        The words after `--`, `--` first.

    """
    return ("--", "-runs=0", f"-artifact_prefix={scratch}/")


def replayed(targets: list[str], scratch: Path) -> bool:
    """Run every target once over its copied corpus, with no mutation.

    Returns:
        True when every target passes; False after a finding per failure.

    """
    before = findings.written()
    for target in targets:
        run = subprocess.run(
            [
                pinned.toolchain("cargo"),
                *RUN,
                target,
                str(scratch / target),
                *replay(scratch),
            ],
            env=environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if run.returncode:
            findings.finding(
                "",
                f"fuzz target '{target}' fails on its committed corpus"
                " — libFuzzer says:",
                FIX,
            )
            said(run.stdout)
    return findings.written() == before


def main(argv: list[str]) -> int:
    """Build every fuzz target and replay its committed corpus.

    Returns:
        The task's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt fuzz-corpus", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    if not tracked.has(MANIFEST):
        return skipped("no fuzz/")
    guard()
    if not locked():
        return 1
    build = subprocess.run(
        [pinned.toolchain("cargo"), "fuzz", "build", "-s", "none"], env=environment()
    )
    if build.returncode:
        return build.returncode
    listed = subprocess.run(
        [pinned.toolchain("cargo"), "fuzz", "list"], stdout=subprocess.PIPE, text=True
    )
    if listed.returncode:
        return listed.returncode
    targets = listed.stdout.split()
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory)
        seeds = seeded(targets, scratch)
        if not replayed(targets, scratch):
            return 1
    print(
        f"lint:fuzz-build: {len(targets)} target(s) build, lockfile current,"
        f" {seeds} committed seed(s) replay clean"
    )
    return 0
