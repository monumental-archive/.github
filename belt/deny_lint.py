"""The body of `lint:deny`, run by its task (#2009, #1926).

Usage:
  belt deny-lint

The gate half of the dependency track (docs/dependency-track.md). The
task keeps its guard (a tracked Cargo.lock), its skip message and the
call; everything after the guard is here.

Deterministic: the outcome is a function of each Cargo.lock and its
committed deny.toml. `cargo fetch --locked` first — fetching pinned
inputs is the same category as fetching the toolchain. Advisories are
deliberately NOT here: RustSec is a moving feed, so they live in
audit:deny (belt/deny_audit.py).

ONE RUN PER WORKSPACE (#2009). A second lockfile (a cargo-fuzz crate's
fuzz/Cargo.lock) met no policy while only the root was checked. Each
root R from belt/rust_workspaces.py (#2004) is checked against the
deny.toml BESIDE ITS MANIFEST, passed by path: the policy is per
dependency graph, the root's allowances are sized to the root's graph,
and cargo-deny's own upward search would let a root that forgot its
file silently take the parent's. `--config` goes before `check`;
cargo-deny refuses it after (measured). Every root is run past a red
one, and the task is red when any was.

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

from belt import (
    deny_advisories,
    deny_skips,
    findings,
    rust_workspaces,
    tracked,
    typed_std,
)

NO_CARGO = "Cargo.lock present but cargo missing — pin rust in mise.toml"
NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " checked by nothing"
)
NO_POLICY = (
    "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon"
)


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
    return subprocess.run(
        list(argv),
        stdout=sink,
        stderr=sink,
        check=False,  # pragma: no mutate -- a None or absent check is False too
    ).returncode


def deny() -> tuple[str, str]:
    """Name cargo-deny as `cargo deny` runs it: the plugin, then `deny`.

    Returns:
        The argv's head.

    """
    return typed_std.on_path("cargo-deny"), "deny"


def lint_root(cargo_path: str, manifest: str) -> bool:
    """Check one workspace against its own policy.

    Returns:
        True when the root is green.

    """
    directory, config = policy(manifest)
    if not tracked.has(config):
        findings.finding(directory, NO_POLICY)
        return False
    if deny_advisories.refused(config) != 0:
        return False
    on = ("--manifest-path", manifest)
    checked = ("check", "bans", "licenses", "sources")
    if (
        run(cargo_path, "fetch", "--locked", *on) != 0
        or run(*deny(), *on, "--config", config, *checked) != 0
    ):
        return False
    with tempfile.TemporaryDirectory() as out:
        variants = deny_skips.variants(config, Path(out))
        if variants is None:
            return False
        stale = [
            spec
            for spec, variant in variants
            if run(
                *deny(),
                *on,
                "--config",
                str(variant),
                "check",
                "bans",
                quiet=True,
            )
            == 0
        ]
    if stale:
        findings.finding(
            directory,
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
        )
        return False
    return True


def main(argv: list[str]) -> int:
    """Check every workspace of the tree, past a red one.

    Returns:
        0 when every root is green, 1 when any is red.

    """
    argparse.ArgumentParser(
        prog="belt deny-lint",
        description="Check each Rust workspace against its own deny.toml",
    ).parse_args(argv)
    # A repo with a lock has rust pinned as a build input; cargo absent
    # is a broken toolchain, and skipping would be the vacuous-success
    # failure.
    cargo_path = shutil.which("cargo")
    if cargo_path is None:
        findings.finding("", NO_CARGO)
        return 1
    roots = rust_workspaces.resolved()
    if roots is None:
        return 1
    if not roots:
        findings.finding("", NO_MANIFEST)
        return 1
    status = 0
    for root in roots:
        if not lint_root(cargo_path, root):
            status = 1
    return status
