"""The bodies of lint:rust, lint-platform:rust and fix:rust (#1911, #3361).

Usage:
  belt rust-lint lint
  belt rust-lint clippy
  belt rust-lint fix

The command is each task's whole body (#2706): no tracked Cargo.toml is
the skip, said under the task's own name before any tool is asked
for, so it comes under the coverage and mutation legs (CONTRIBUTING, "A
helper's language").

`lint` is `clippy` and what reads text: the checks of the tracked files
and the format check. Text is the same on every platform, and clippy
reads what the compiler builds, so the gate runs `clippy` alone on each
other platform the repository names (#3361, belt/gate_shard.py).

Each runs its cargo legs once per workspace the tree tracks (#2004),
the roots named by belt/rust_workspaces.py, so a crate outside the root
workspace is formatted, linted and fixed like any other. A cargo-fuzz
harness is built the way cargo-fuzz builds it, with `--cfg fuzzing`, in
a pass of its own; every other crate is built without it (#2093, #2930).
Where the run is offline, no cargo makes a request (belt/offline.py).

The task's reasoning for each step rides beside the step below. The
steps every Rust task's helper shares (the compile surface, the pgrx
derivation and provisioning) are belt/rust_task.py's, the clippy
ladder is belt/clippy_ladder.py's, and the belt whose configs clippy
and rustfmt read is the package's own tree (belt/tree.py, #2650).

Run in the repository's root, with Rust pinned and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    clippy_ladder,
    decoded,
    findings,
    mise_config,
    offline,
    pinned,
    rust_suppressions,
    rust_workspaces,
    selections,
    tracked,
    workflow_command,
)
from belt.cargo_env import NO_DEBUG
from belt.colour import COLOUR
from belt.release import caller_pins
from belt.rust_task import (
    PIN,
    at_major,
    built_as,
    features,
    has,
    installed_components,
    pgrx_pairs,
    register,
    run,
    surface,
    toolchain_pin,
)
from belt.skipped import Skip, skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from belt.gate_surface import Crate

WHOLE_FILE = re.compile(rb"^[ \t\v\f\r]*#!\[rustfmt::skip", re.MULTILINE)
NARROW = re.compile(rb"^[ \t\v\f\r]*#\[rustfmt::skip", re.MULTILINE)
WARNING = re.compile(r"^Warning", re.MULTILINE)
# rustc's report of a lint name it does not hold, to its blank line:
# unknown (E0602, a name on the command line), renamed or removed.
UNHELD_NAME = re.compile(
    r"""
    ^(?:warning|error)
    (?:
        \[E0602\]:[ ]
      | :[ ](?=lint[ ]`[^`]+`[ ]has[ ]been[ ](?:renamed|removed))
    )
    (?P<said>.+)\n
    (?P<rest>(?:.+\n)*)
    """,
    re.MULTILINE | re.VERBOSE,
)
REQUESTED = "requested on the command line with `-"
CONF = (
    "clippy.toml",
    ".clippy.toml",
    "*/clippy.toml",
    "*/.clippy.toml",
    "rustfmt.toml",
    ".rustfmt.toml",
    "*/rustfmt.toml",
    "*/.rustfmt.toml",
)


def clippy_pass(argv: Sequence[str], env: Mapping[str, str]) -> tuple[int, list[str]]:
    """Run one clippy pass in `env`, its output on stdout as it comes and kept.

    Returns:
        clippy's status and every line it printed, either stream.

    """
    kept: list[str] = []
    with subprocess.Popen(
        argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as proc:
        for raw in proc.stdout or ():
            line = raw.decode(errors="backslashreplace")
            workflow_command.say(line.removesuffix("\n"))
            kept.append(line)
    return proc.returncode, kept


def local_config() -> list[str]:
    """Name the repo-local Rust tool configs the tree tracks.

    The knobs are org policy, so a repo-local clippy.toml is a silent
    lowering of them — the unexplained .gitleaks.toml ruling.

    ONE TREE TRACKS THESE NAMES LEGITIMATELY. The belt delivers
    mise/clippy.toml and mise/rustfmt.toml, and `*/clippy.toml` matches
    them, so on the canon this refusal named the canon's own delivered
    configs and told the maintainer to delete the files the belt runs on
    (#746). #691's way out was a rename — taplo-org.toml, biome-org.json
    — and for clippy it does not exist: CLIPPY_CONF_DIR names a
    DIRECTORY, and clippy reads `clippy.toml` or `.clippy.toml` inside
    it and nothing else. Measured, both ways: the same file under a -org
    name is not an error, it is SILENCE — clippy lints on at its own
    defaults, exit 0, every org knob gone and the gate green.

    So the exclusion is by IDENTITY, not by path: only a tree that
    tracks the canon's own identity declaration (#579) may hold these
    two exact paths, and a consumer that tracks its own mise/clippy.toml
    is refused exactly as before. An identity file assumes nothing about
    where the belt came from (#691).

    Returns:
        The tracked configs that are not the canon's delivered ones.

    """
    spec = list(CONF)
    if tracked.tracked("security/identity.toml"):
        spec += [":!mise/clippy.toml", ":!mise/rustfmt.toml"]
    return tracked.tracked(*spec)


def rustfmt_skips(sources: list[str]) -> list[str]:
    """Find formatting suppressions with no written decision.

    Held to the same standard as clippy's — except that rustfmt's
    attribute takes no reason and has no `#[expect]` analogue, so it can
    never retire itself. A whole-file `#![rustfmt::skip]` is refused
    outright, and a narrow one states why in the marker-comment idiom
    `lint:capability-boundary` already uses.

    Returns:
        `<file>(whole-file)` or `<file>(no marker)` for each.

    """
    skips: list[str] = []
    for name in sources:
        text = Path(name).read_bytes()
        if WHOLE_FILE.search(text):
            skips.append(f"{name}(whole-file)")
        elif NARROW.search(text) and b"rustfmt-skip:" not in text:
            skips.append(f"{name}(no marker)")
    return skips


def format_check(root: str) -> int:
    """Check one workspace is formatted as the org formats it.

    `cargo fmt` rather than a tracked-file list — the lint:go deviation
    with the argument running the other way. rustfmt walks each target's
    module tree, so a .rs file no crate references is never visited; but
    a file no crate references is not a build input either, and rustc
    cannot see it any more than rustfmt can. Feeding it the tracked list
    would also mean choosing an edition here, when Cargo.toml states it
    per crate and `cargo fmt` reads it from there.

    Returns:
        0 when clean, else the task's status.

    """
    done = subprocess.run(
        [
            pinned.toolchain("cargo"),
            "fmt",
            "--all",
            "--check",
            "--manifest-path",
            root,
            "--",
            "--config-path",
            str(MISE / "rustfmt.toml"),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    said = decoded.shown_text(done.stdout)
    # Both of rustfmt's config failure modes are WARNINGS that exit 0
    # (measured): an unknown key, and a nightly-only option on a stable
    # toolchain. Either formats to a weaker standard behind a green gate,
    # so the warnings are the check and the exit code is only half of it.
    # Both are read from the one run, and one run can hold both (#2500).
    found: list[str] = []
    if WARNING.search(said):
        found.append(
            "rustfmt warned — an ignored option means a weaker format, silently"
        )
    if done.returncode != 0:
        found.append("formatting differs from the org's — run 'mise run fix:rust'")
    if found:
        workflow_command.say_lines(said, stream=sys.stderr)
        for message in found:
            findings.finding(root, message)
        return 1
    workflow_command.say(f"{findings.task_name()}: {root}: formatting clean")
    return 0


def preflight(installed: list[str]) -> bool:
    """Check cargo is pinned and clippy is there, for the clippy passes.

    A repo with a Cargo.toml has rust pinned as a build input; with no
    pin it is red, since skipping would be the vacuous-success failure.
    clippy is a rustup COMPONENT of the repo's
    own pin, not a belt binary: the pin's `minimal` profile brings none
    (`profiles`), so a pin that does not name clippy has none and this
    task would lint nothing.
    Asserted with a remedy, never installed: a task-time rustup races
    every other task driving the toolchain (measured twice on the lab's
    v0.18.0 release PR, #117).

    Neither needs the other, so each one missing is said (#2500).

    Returns:
        Whether there is a cargo to run the cargo legs.

    """
    refused = pinned.missing("cargo", pinned.toolchain)
    for refusal in refused:
        refusal.write()
    if not has(installed, "clippy"):
        findings.finding(
            "",
            "clippy component missing — declare it with the rust pin in"
            " mise.rust.toml:",
            [PIN, "(installed with the toolchain, before tasks run — never mid-run)"],
        )
    return not refused


def profiles() -> None:
    """Hold every toolchain the repository pins to naming its rustup profile.

    mise installs rust through rustup, and an entry that names no
    profile takes the one the machine is set to. rustup's default adds
    the html docs: 923 MB and 66,025 files of one stable toolchain,
    which no task reads and every job that installs it would unpack
    (#2982). Every entry of a list is held: mise installs each.
    """
    for config in mise_config.tree_configs():
        for entry in caller_pins.entries_of(Path(config), "rust"):
            if entry.profile:
                continue
            findings.finding(
                config,
                f"rust '{entry.version}' names no profile — write its entry as:",
                [
                    toolchain_pin(entry.version),
                    (
                        "with every component a task runs named in it: minimal"
                        " brings no clippy and no rustfmt"
                    ),
                    (
                        "without a profile the machine decides, and rustup's default"
                        " adds the html docs, which no task reads"
                    ),
                ],
            )


def checks_before_clippy(installed: list[str], manifests: list[str]) -> None:
    """Run lint:rust's checks that read the tracked files, before any cargo.

    None reads another's result, and cargo reads none of theirs, so each
    runs and says what it found, and so does the clippy leg (#2500).
    """
    profiles()
    local = local_config()
    if local:
        findings.finding(
            "",
            "repo-local Rust tool configuration is not the org's:",
            [
                *local,
                (
                    "the knobs live in the canon's mise/clippy.toml"
                    " and mise/rustfmt.toml,"
                ),
                "delivered through CLIPPY_CONF_DIR and rustfmt's --config-path",
                (
                    "a setting this repo genuinely needs is argued into the canon,"
                    " not kept locally"
                ),
            ],
        )
    # rustfmt is a rustup component of the repo's own pin exactly like
    # clippy, asserted with a remedy and never installed; without it the
    # format check is not run (`lint_root`).
    if not has(installed, "rustfmt"):
        findings.finding(
            "",
            "rustfmt component missing — declare it with the rust pin in"
            " mise.rust.toml:",
            [PIN],
        )
    sources = tracked.files(":!vendor/**", "*.rs")
    skips = rustfmt_skips(sources)
    if skips:
        findings.finding(
            "",
            f"formatting suppressed without a written decision:{joined(skips)}",
            [
                "#![rustfmt::skip] exempts an entire file — never allowed",
                (
                    "#[rustfmt::skip] must carry a '// rustfmt-skip: <why>'"
                    " marker above it"
                ),
                (
                    "rustfmt has no #[expect] analogue, so the comment is the only"
                    " thing a reviewer sees"
                ),
            ],
        )
    # EVERY SUPPRESSION IS AN `expect`, and two checks make that true
    # together (#1857): restriction's allow_attributes refuses an outer
    # `#[allow]`, and rust_suppressions.py refuses the inner and manifest
    # forms it cannot see, over the same tracked files. Its docstring
    # carries the measurements.
    rust_suppressions.check([*manifests, *sources])


@dataclass
class Population:
    """What one workspace's clippy passes linted, and left to another task.

    `status` is the last red pass's; `output` every pass's lines.
    """

    linted: list[str] = field(default_factory=list)
    red: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    status: int = 0
    output: list[str] = field(default_factory=list)


def lint_members(root: str, crates: list[Crate], flags: list[str]) -> Population:
    """Lint every member as its own package, past a red one (#726).

    Under `-D warnings` a finding IS a compile error, so a red crate
    emits no metadata and every crate that depends on it is never
    linted at all — and the number this task prints then reads as a
    workspace total when it is one crate's. Measured on both Rust
    imports: clearing the last `iiif-core` finding moved iiif-server's
    count 24 -> 319 (#671); on edtf every total ever recorded was
    `edtf-core` alone with four crates unseen (#669).

    `--keep-going` is NOT enough: it builds SIBLINGS, never a DEPENDENT,
    which has nothing to compile against (measured at -j1 on a two-crate
    fixture). It is kept, per pass, because inside one pass it is what
    makes a red lib still report its own test target.

    `--no-deps` is what makes a per-crate pass work at all: a `-p` run
    otherwise includes path dependencies that are members, so the red
    dependency fails the pass before its dependent is reached. Every
    member is still primary in exactly one pass, so coverage equals the
    old single pass when nothing is red and is strictly larger when
    something is. Not fail-open through the build cache, measured in
    both orders.

    A pgrx extension is SKIPPED HERE and linted by `lint:pg-clippy` at
    the same level: its pgNN features are mutually exclusive, so
    `--all-features` is a hard error on it. Derived, never declared.

    Returns:
        The population, every pass's status and output.

    """
    seen = Population()
    words = features()
    for crate in crates:
        name = crate.name
        if crate.kind == "pgrx":
            seen.extensions.append(name)
            continue
        seen.linted.append(name)
        status, said = clippy_pass(
            [
                pinned.toolchain("cargo"),
                "clippy",
                "-p",
                crate.spec,
                "--no-deps",
                "--all-targets",
                *words,
                "--locked",
                "--keep-going",
                "--manifest-path",
                root,
                "--",
                *flags,
            ],
            built_as(crate),
        )
        seen.output += said
        if status != 0:
            seen.red.append(name)
            seen.status = status
    return seen


def joined(names: list[str]) -> str:
    """Join names as the bodies built their lists, each after a space.

    Returns:
        ` a b c`, or nothing for no names.

    """
    return "".join(f" {name}" for name in names)


def written_in(report: str) -> str:
    """Say where the lint name of one of rustc's reports is written.

    A manifest's `allow` is refused by belt/rust_suppressions.py, so the
    ladder is the one place that asks for a lint with `-A`. cargo passes
    a manifest's other levels on the command line too.

    Returns:
        The place, and the source position where it is an attribute.

    """
    if f"{REQUESTED}A " in report:
        return "the org's ladder, belt/clippy_ladder.py"
    if REQUESTED in report:
        return "a [lints] or [workspace.lints] table of this repository's"
    at = report.partition("\n")[0].strip().removeprefix("--> ")
    return f"the attribute at {at}"


def unheld_names(output: list[str]) -> list[tuple[str, str]]:
    """Find each lint name rustc says the toolchain does not hold (#3236).

    Every target and every crate repeats what it is passed, so a name is
    given once for each place it is written.

    Returns:
        (rustc's words, where the name is written), in the order said.

    """
    found: list[tuple[str, str]] = []
    for each in UNHELD_NAME.finditer(COLOUR.sub("", "".join(output))):
        said: str = each["said"]
        report: str = each["rest"]
        name = (said, written_in(report))
        if name not in found:
            found.append(name)
    return found


def verdict(seen: Population, root: str) -> int:
    """Say what one workspace's clippy passes found, the population first (#726).

    Returns:
        1 for a finding here, else the passes' status; the red crates
        stay in `seen` for the task's one `red:` finding.

    """
    # A bare `--features NAME` means different things to the two shapes:
    # cargo accepts a name held by ANY member when one pass covers the
    # workspace, and rejects it for a member that lacks it when each
    # crate gets its own pass (measured, both). Each finding below reads
    # the passes' output alone, so each is said (#2500).
    lacked = any("does not contain this feature" in line for line in seen.output)
    if lacked:
        findings.finding(
            root,
            "CLIPPY_FEATURES names a feature some crate in this workspace lacks",
            [
                (
                    "every crate is linted as its own package (#726),"
                    " so the value has to be one"
                ),
                "each member accepts — --all-features, or --no-default-features",
            ],
        )
    # A name that is no lint sets no level. rustc only warns of one in a
    # manifest's table, which cargo passes ahead of `-D warnings`, and
    # clippy exits 0, so this finding is what makes it red (#3236).
    unheld = unheld_names(seen.output)
    for said, where in unheld:
        findings.finding(
            root,
            f"a lint name this toolchain does not hold — {said}",
            [f"correct it or delete it in {where}"],
        )
    # The population, printed before the verdict and in BOTH directions,
    # so that no run of this task can read as a whole workspace when it
    # was not one (#726). Each line names its workspace (#2004).
    said = f"{findings.task_name()}: {root}:"
    workflow_command.say(
        f"{said} {len(seen.linted)} crate(s) linted:{joined(seen.linted)}"
    )
    if seen.extensions:
        named = joined(seen.extensions)
        workflow_command.say(
            f"{said} pgrx extension(s), linted by lint:pg-clippy:{named}"
        )
    return 1 if lacked or unheld else seen.status


def lint(manifests: list[str]) -> int:
    """Run lint:rust: the clippy passes, and every check that reads text.

    A check before the clippy leg says what it found and returns
    nothing: the launcher reds a task that wrote a finding (#2280).

    Returns:
        The cargo legs' status; 1 where there is no cargo to run them.

    """
    installed = installed_components()
    ready = preflight(installed)
    checks_before_clippy(installed, manifests)
    # Every cargo leg needs cargo; nothing before them does (#2500).
    return cargo_legs(installed, formats=has(installed, "rustfmt")) if ready else 1


def clippy() -> int:
    """Run lint-platform:rust: the clippy passes and nothing else (#3361).

    Returns:
        The cargo legs' status; 1 where there is no cargo to run them.

    """
    installed = installed_components()
    return cargo_legs(installed) if preflight(installed) else 1


def cargo_legs(installed: list[str], *, formats: bool = False) -> int:
    """Run the clippy passes, and with `formats` the format check, every workspace.

    Returns:
        The task's status.

    """
    # The canon's clippy.toml, delivered by directory: without it clippy
    # would lint at its own defaults, silently.
    os.environ["CLIPPY_CONF_DIR"] = str(MISE)
    flags = clippy_ladder.flags()
    trees = rust_workspaces.resolved()
    # EVERY WORKSPACE IN THE TREE, not the root's alone (#2004). A
    # tracked crate outside the root workspace was never formatted or
    # linted, and the population read as the whole tree. Each root is
    # run even when an earlier one is red, and the task exits with the
    # last red status.
    status = 0
    red: list[str] = []
    for root in trees:
        rooted, reds = lint_root(root, flags, installed, formats=formats)
        red += [f"{name} ({root})" for name in reds]
        status = rooted or status
    if red:
        findings.finding("", f"red:{joined(red)}")
    if status != 0:
        return status
    workflow_command.say(
        f"{findings.task_name()}: clean at {clippy_ladder.described()}"
    )
    return 0


def lint_root(
    root: str, flags: list[str], installed: list[str], *, formats: bool
) -> tuple[int, list[str]]:
    """Lint one workspace, its format checked where `formats` asks.

    clippy runs where it is installed; a missing one is preflight's
    finding.

    Returns:
        The workspace's status, and the crates that went red.

    """
    # Deterministic: the outcome is a function of the tree, the lock and
    # the pinned toolchain. `cargo fetch --locked` first, the lint:deny
    # precedent — fetching pinned inputs is the same category as fetching
    # the toolchain.
    fetched = run([
        pinned.toolchain("cargo"),
        "fetch",
        "--locked",
        "--manifest-path",
        root,
    ])
    # rustfmt reads the sources and not the graph (measured: `cargo fmt
    # --check` shows its diff where `cargo fetch` cannot resolve a
    # dependency), and clippy reads no verdict of rustfmt's: a failed
    # fetch or a red format leaves the other said (#2500).
    formatted = format_check(root) if formats else 0
    if fetched != 0:
        return fetched, []
    if not has(installed, "clippy"):
        return 1, []
    # Every root is linted past a red one, a root cargo cannot read or
    # with no member among them: its status, and the next root.
    try:
        listed = members(root)
    except findings.RefusedError as refused:
        refused.write()
        return refused.status, []
    seen = lint_members(root, listed, flags)
    return verdict(seen, root) or formatted, seen.red


def members(root: str) -> list[Crate]:
    """Read the crates one workspace's clippy passes lint.

    Returns:
        The compile surface's crates, at least one.

    Raises:
        findings.RefusedError: cargo cannot read the workspace, or it
            names no member.

    """
    listed = surface(("--manifest-path", root))
    if not listed:
        raise findings.RefusedError(
            "a Cargo.toml is tracked but cargo metadata names no workspace member",
            subject=root,
        )
    return listed


def fix_extensions(
    root: str, pairs: list[tuple[Crate, int]], majors: list[int], flags: list[str]
) -> int:
    """Fix each pgrx extension at its own highest major.

    Without this pass `mise run fix` could not touch a crate the gate
    lints, which is the asymmetry #691 named wearing a new hat: a
    finding a developer cannot ask the machine to fix is a finding they
    will fix by hand or not at all.

    Returns:
        The status: the first failure's, else 0.

    """
    status, prepared = register(majors)
    if status != 0:
        return status
    for crate, major in pairs:
        # --allow-dirty for the reason the workspace pass carries it, and
        # doubly so here: the workspace pass ran first and wrote.
        status = at_major(
            str(major),
            [
                pinned.toolchain("cargo"),
                "clippy",
                "--fix",
                "--allow-dirty",
                "-p",
                crate.name,
                "--no-deps",
                "--all-targets",
                "--locked",
                "--no-default-features",
                "--features",
                f"pg{major}",
                "--manifest-path",
                root,
                "--",
                *flags,
            ],
            prepared,
        )
        if status != 0:
            return status
    fixed = joined([f"{crate.name}(pg{major})" for crate, major in pairs])
    workflow_command.say(f"fix:rust: {root}: pgrx extension(s) fixed:{fixed}")
    return 0


def fix_harness(root: str, crate: Crate, flags: list[str]) -> int:
    """Fix one cargo-fuzz harness, built as cargo-fuzz builds it.

    Returns:
        cargo's status.

    """
    argv = [
        pinned.toolchain("cargo"),
        "clippy",
        "--fix",
        "--allow-dirty",
        "-p",
        crate.name,
        "--no-deps",
        "--all-targets",
        *features(),
        "--locked",
        "--manifest-path",
        root,
        "--",
        *flags,
    ]
    return run(argv, built_as(crate))


def fix() -> int:
    """Run fix:rust once cargo and its components are there.

    Returns:
        The task's status.

    Raises:
        findings.RefusedError: the first of cargo's components asked for
            is missing; a cargo the repository does not pin is
            belt/pinned.py's.

    """
    pinned.toolchain("cargo")
    installed = installed_components()
    for component in ("clippy", "rustfmt"):
        if not has(installed, component):
            raise findings.RefusedError(
                f"{component} component missing"
                " — declare it with the rust pin in mise.rust.toml:",
                [PIN],
            )
    return fix_leg()


def fix_leg() -> int:
    """Run fix:rust's fix passes and formatter, once cargo and its components are.

    Returns:
        The task's status.

    """
    os.environ["CLIPPY_CONF_DIR"] = str(MISE)
    flags = clippy_ladder.flags()
    trees = rust_workspaces.resolved()
    # Every workspace in the tree, as the gate leg (#2004); each root is
    # fixed even when an earlier one failed.
    status = 0
    for root in trees:
        status = fix_root(root, flags) or status
    if status != 0:
        return status
    workflow_command.say(
        "fix:rust: applied what is machine-applicable — the rest is judgement"
    )
    return 0


def fix_root(root: str, flags: list[str]) -> int:
    """Fix one workspace, then format it.

    Returns:
        The workspace's status: the fix passes' first, else the
        formatter's.

    """
    # The formatter is the last pass: clippy --fix writes its edits
    # unformatted, so a pass after `cargo fmt` hands the tree back
    # unformatted (measured: a range check rewritten into one
    # 133-column line, `cargo fmt --check` then exit 1). It runs
    # whatever the fix passes returned, because rustfmt needs only a
    # parse, and cargo has no status that separates "does not compile"
    # from "could not run" (#2496).
    status = fix_passes(root, flags)
    formatted = run([
        pinned.toolchain("cargo"),
        "fmt",
        "--all",
        "--manifest-path",
        root,
        "--",
        "--config-path",
        str(MISE / "rustfmt.toml"),
    ])
    if formatted == 0:
        workflow_command.say(f"fix:rust: {root}: formatted")
    return status or formatted


def fix_passes(root: str, flags: list[str]) -> int:
    """Fetch one workspace's dependencies and run its clippy fix passes.

    Returns:
        The first failing step's status, else the passes'.

    """
    status = run([
        pinned.toolchain("cargo"),
        "fetch",
        "--locked",
        "--manifest-path",
        root,
    ])
    if status != 0:
        return status
    # Same derivation as the gate leg, for the same reason: this leg's
    # mirror of #726 is the POPULATION, and a population computed twice
    # is two populations (#813).
    try:
        found = surface(("--manifest-path", root))
    except findings.RefusedError as refused:
        refused.write()
        return refused.status
    pairs, majors = pgrx_pairs(found)
    return fix_workspace(root, found, pairs, (majors, flags))


def fix_workspace(
    root: str,
    crates: list[Crate],
    pairs: list[tuple[Crate, int]],
    build: tuple[list[int], list[str]],
) -> int:
    """Fix the workspace in one pass, then each extension in its own.

    The POPULATION is declared here too (#726). `cargo clippy --fix`
    without `--workspace` selects the workspace's DEFAULT members, so a
    repo could drop a crate from the write-mode twin by editing a field
    nobody reads as a lint setting (measured on a two-crate fixture with
    `default-members = ["a"]`).

    What this leg does NOT need is the gate leg's per-crate iteration.
    `cargo fix` caps lint denials to warnings ("the `clippy::<lint>`
    lint ignores `-D warnings`"), so a red crate never stops the crates
    behind it: measured with b depending on a and both red, ONE `--fix`
    pass rewrote both and exited 0.

    The extensions are held out of the workspace pass and fixed in
    their own: their pgNN features contradict each other, so
    --all-features cannot compile one. So is a cargo-fuzz harness,
    because the flags it is built with reach every crate of the pass
    they are given to (#2930).

    Returns:
        The task's status.

    """
    majors, flags = build
    fixing = [crate.name for crate in crates if crate.kind != "pgrx"]
    harnesses = [crate for crate in crates if crate.harness]
    apart = [*(crate for crate, _ in pairs), *harnesses]
    excludes = [arg for crate in apart for arg in ("--exclude", crate.name)]
    argv = [
        pinned.toolchain("cargo"),
        "clippy",
        "--fix",
        "--allow-dirty",
        "--workspace",
        *excludes,
        *features(),
        "--locked",
        "--manifest-path",
        root,
        "--",
        *flags,
    ]
    status = run(argv, os.environ | NO_DEBUG)
    for crate in harnesses:
        status = status or fix_harness(root, crate, flags)
    if status != 0:
        return status
    workflow_command.say(
        f"fix:rust: {root}:{joined(fixing) or ' none'} rewritten where clippy could"
    )
    return fix_extensions(root, pairs, majors, flags) if pairs else 0


def manifests() -> list[str] | Skip:
    """List the tracked manifests, every mode's first step.

    The gate's plan asks it too, before any tool is installed (#3361).

    Returns:
        The manifests, or the skip where the tree tracks none.

    """
    return selections.selected("cargo-manifests") or Skip("no Cargo.toml tracked")


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str


def main(argv: list[str]) -> int:
    """Run one task's body, or its skip when no Cargo.toml is tracked.

    Returns:
        The task's status; 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt rust-lint", description="Lint or fix every Rust workspace"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("lint", help="clippy and rustfmt, read-only")
    modes.add_parser("clippy", help="clippy alone, read-only")
    modes.add_parser("fix", help="clippy and rustfmt, writing")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    found = manifests()
    if isinstance(found, Skip):
        return skipped(found.why)
    os.environ.update(offline.given(offline.CARGO))
    if args.mode == "lint":
        return lint(found)
    return clippy() if args.mode == "clippy" else fix()
