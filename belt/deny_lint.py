"""The body of `lint:deny`, run by its task (#2009, #1926).

Usage:
  belt deny-lint

The gate half of the dependency track (docs/dependency-track.md). No
Cargo.lock tracked is the skip.

Deterministic: the outcome is a function of each Cargo.lock and its
committed deny.toml. `cargo fetch --locked` first — fetching pinned
inputs is the same category as fetching the toolchain — and cargo-deny
itself is run offline. A check that reads a moving feed is an audit's:
advisories (RustSec) are audit:deny's (belt/deny_audit.py), and the
crates the standard library replaces, a list cargo-deny clones while it
runs, are audit:std-replacements' (belt/std_replacements.py). The gate
allows that list's one finding in every call it makes, so a
`[bans.std-replacements]` table in a deny.toml decides nothing here,
whatever copy of the list the machine holds (#3279).

ONE RUN PER WORKSPACE (#2009). A second lockfile met no policy while
only the root was checked. Each root R from belt/rust_workspaces.py
(#2004) is checked against the deny.toml BESIDE ITS MANIFEST, passed by
path: the policy is per dependency graph, the root's allowances are
sized to the root's graph, and cargo-deny's own upward search would let
a root that forgot its file silently take the parent's. `--config` goes
before `check`; cargo-deny refuses it after (measured). Every root is
run past a red one, a refusal written where it is met, and the task is
red when any was.

A REPOSITORY KEEPS NO ADVISORY IGNORE (#1926): belt/deny_advisories.py
refuses one. The decision is written once, in the canon's
security/vex/, and audit:deny has stele judge the scan against it.

An exception that outlives its cause is the failure `#[expect]` was
chosen to prevent everywhere else, and cargo-deny does not have that
property: a `skip`/`skip-tree` entry matching nothing is silent
(measured). So necessity is tested rather than assumed — each declared
skip is removed in turn (belt/deny_skips.py) and the check re-run. A
variant that still passes proves its entry does nothing, and the gate
names it.

Run in the repository's root, with cargo and cargo-deny on PATH; stdlib
only.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    deny_advisories,
    deny_skips,
    findings,
    rust_workspaces,
    selections,
    tracked,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Callable

NO_CARGO = "Cargo.lock present but cargo missing — pin rust in mise.rust.toml"
NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " checked by nothing"
)
NO_POLICY = (
    "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon"
)
# cargo-deny as `cargo deny` starts it: the plugin, then `deny`.
DENY = ("cargo-deny", "deny")
# What makes each check of the gate a function of the tree (#3279): no
# network, and no finding from the list of replaced crates.
GATE_CHECK = ("--offline", "check", "-A", "replaced-in-std")


def policy(manifest: str) -> tuple[str, str]:
    """Name the root's directory and the deny.toml beside its manifest.

    Returns:
        The directory (empty for the top) and the config's path.

    """
    directory = manifest.rpartition("/")[0]
    return directory, f"{directory}/deny.toml" if directory else "deny.toml"


def run(*argv: str, quiet: bool = False) -> int:
    """Run one command, its output this process's unless quiet.

    Returns:
        Its exit status.

    """
    sink = subprocess.DEVNULL if quiet else None
    return subprocess.run(list(argv), stdout=sink, stderr=sink).returncode


def checked(manifest: str, config: str, *checks: str, quiet: bool = False) -> bool:
    """Run cargo-deny's `checks` on one workspace, as the gate runs every one.

    Returns:
        True when they passed.

    """
    on = ("--manifest-path", manifest, "--config", config)
    return run(*DENY, *on, *GATE_CHECK, *checks, quiet=quiet) == 0


def walked(roots: list[str], check: Callable[[str], bool]) -> int:
    """Check every root, past a red one: the walk of each cargo-deny task.

    A root's refusal is written where it is met, and the walk goes on:
    the launcher reds a task that wrote a finding (#2280).

    Returns:
        1 when a check said a root is red, whose words are a tool's and
        no finding of the belt's; else 0.

    """
    status = 0
    for root in roots:
        try:
            if not check(root):
                status = 1
        except findings.RefusedError as refused:
            refused.write()
    return status


def lint_root(manifest: str) -> bool:
    """Check one workspace against its own policy.

    Returns:
        True when the root is green; False when cargo or cargo-deny,
        whose words are above, or an advisory ignore made it red.

    Raises:
        findings.RefusedError: the root has no policy, a skip of it
            cannot be tested, or a skip is no longer needed.

    """
    directory, config = policy(manifest)
    if not tracked.has(config):
        raise findings.RefusedError(NO_POLICY, subject=directory)
    # An advisory ignore is refused, and the policy check still runs:
    # it reads no advisory, so the root says both (#2500).
    refused = deny_advisories.refusals(config)
    for refusal in refused:
        refusal.write()
    fetched = run("cargo", "fetch", "--locked", "--manifest-path", manifest) == 0
    if not fetched or not checked(manifest, config, "bans", "licenses", "sources"):
        return False
    with tempfile.TemporaryDirectory() as out:
        variants = deny_skips.variants(config, Path(out))
        stale = [
            spec
            for spec, variant in variants
            if checked(manifest, str(variant), "bans", quiet=True)
        ]
    if stale:
        raise findings.RefusedError(
            f"duplicate-version skip no longer needed: {' '.join(stale)}",
            [
                (
                    "the check passes without it, so the upstream lag it was"
                    " written for is over"
                ),
                (
                    f"delete the entry from {config} — an exception that"
                    " outlives its cause is not a decision"
                ),
            ],
            subject=directory,
        )
    return not refused


def workspaces() -> list[str]:
    """List the workspaces of a tree that tracks a Cargo.lock.

    Returns:
        Each root's manifest, never none.

    Raises:
        findings.RefusedError: cargo is missing, or no manifest is
            tracked.

    """
    # A repo with a lock has rust pinned as a build input; cargo absent
    # is a broken toolchain, and skipping would be the vacuous-success
    # failure.
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    roots = rust_workspaces.resolved()
    if not roots:
        raise findings.RefusedError(NO_MANIFEST)
    return roots


def main(argv: list[str]) -> int:
    """Check every workspace of the tree, past a red one.

    Returns:
        `walked`'s status, 0 when no Cargo.lock is tracked.

    """
    argparse.ArgumentParser(
        prog="belt deny-lint",
        description="Check each Rust workspace against its own deny.toml",
    ).parse_args(argv)
    if not selections.selected("cargo-locks"):
        return skipped("no Cargo.lock tracked")
    return walked(workspaces(), lint_root)
