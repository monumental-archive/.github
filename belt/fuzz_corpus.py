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

`main` is lint:fuzz-build's logic (#2191); the task's comment in
mise/config.toml has the reasons (#316, #374, #1290, #1889). In order:

  no fuzz/Cargo.toml tracked is the skip, `lint:fuzz-build: no fuzz/,
  skipped` (#2706);
  cargo-fuzz missing is red: the repository pins it, never installed
  mid-run;
  fuzz/Cargo.lock untracked is red: an unlocked build is not
  deterministic;
  fuzz/Cargo.toml with no `workspace` key is red, because a workspace
  above the checkout (a nested worktree) would claim the crate; a
  manifest that does not parse is left to the probe, which reports
  cargo's own parse error;
  `cargo metadata --locked` is the probe, which cannot write: a
  lockfile refusal (both measured dialects end "--locked was passed to
  prevent this") is called stale with its remedy, any other failure is
  passed through with no remedy, cargo's words kept either way;
  `cargo fuzz build -s none`, then `cargo fuzz list`, the targets: a
  failure of either ends the lint with cargo's status, cargo's output
  on the terminal as it ran;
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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import decoded, findings, tracked
from belt.skipped import skipped

MANIFEST = "fuzz/Cargo.toml"
LOCK = "fuzz/Cargo.lock"
VERSION = ("--format-version", "1")
RUN = ("fuzz", "run", "-s", "none")
STALE = "--locked was passed to prevent this"
PIN = (
    (
        'mise.toml: "cargo:cargo-fuzz" = "<version>"'
        " (installed before tasks, never mid-run)"
    ),
)
ROOT = (
    (
        "a workspace above the checkout (a nested worktree) claims the"
        " crate; make it its own root"
    ),
    f"the belt requires an empty [workspace] table in {MANIFEST}:",
    "  [workspace]",
)
REFRESH = (
    "fuzz/ is its own workspace: its lock names the parent crate's version and",
    "the release step refreshes it (belt prepare-release)",
    f"fix locally with: cargo update --workspace --manifest-path {MANIFEST}",
)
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


def rootless() -> bool:
    """Ask whether fuzz/Cargo.toml parses and declares no workspace root.

    Returns:
        True when it parses with no `workspace` key; False when it has
        one, or when TOML refuses it, which the probe then reports.

    """
    try:
        table = decoded.load_toml(Path(MANIFEST).read_bytes())
    except decoded.UndecodableError:
        return False
    return "workspace" not in table


def guard() -> None:
    """Hold the tool, the lockfile and the workspace table, before the probe.

    Raises:
        findings.RefusedError: cargo-fuzz is missing, the lockfile is
            not tracked, or the manifest declares no workspace root.

    """
    if shutil.which("cargo-fuzz") is None:
        raise findings.RefusedError(
            "fuzz/ exists but cargo-fuzz is missing — pin it as a build input:",
            PIN,
        )
    if not tracked.has(LOCK):
        raise findings.RefusedError(
            f"{LOCK} is not committed — an unlocked fuzz build is not deterministic"
        )
    if rootless():
        raise findings.RefusedError(
            f"{MANIFEST} declares no [workspace] table — its resolution depends"
            " on where the checkout sits",
            ROOT,
        )


def locked() -> bool:
    """Prove the lockfile current with a command that cannot write it.

    Returns:
        True when cargo resolves under --locked; False after a finding.

    """
    probe = subprocess.run(
        ["cargo", "metadata", "--locked", "--manifest-path", MANIFEST, *VERSION],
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
        findings.finding("", "the fuzz manifest does not resolve — cargo says:")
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
    clean = True
    for target in targets:
        run = subprocess.run(
            ["cargo", *RUN, target, str(scratch / target), *replay(scratch)],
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
            clean = False  # pragma: no mutate -- None is as false to `not`
    return clean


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
    build = subprocess.run(["cargo", "fuzz", "build", "-s", "none"])
    if build.returncode:
        return build.returncode
    listed = subprocess.run(
        ["cargo", "fuzz", "list"], stdout=subprocess.PIPE, text=True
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
