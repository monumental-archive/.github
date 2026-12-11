"""The body of `lint:deny`, run by its task (#2009, #1926).

Usage:
  belt deny-lint

The gate half of the dependency track (docs/dependency-track.md). No
Cargo.lock tracked is the skip.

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
one, a refusal written where it is met, and the task is red when any
was.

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

NO_CARGO = "Cargo.lock present but cargo missing — pin rust in mise.toml"
NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " checked by nothing"
)
NO_POLICY = (
    "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon"
)
# cargo-deny as `cargo deny` starts it: the plugin, then `deny`.
DENY = ("cargo-deny", "deny")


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


def walked(roots: list[str], check: Callable[[str], bool]) -> int:
    """Check every root, past a red one: lint:deny's walk and audit:deny's.

    A root's refusal is written where it is met, and the walk goes on.

    Returns:
        0 when every root is green, 1 when any is red.

    """
    status = 0
    for root in roots:
        try:
            if not check(root):
                status = 1
        except findings.RefusedError as refused:
            refused.write()
            status = 1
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
    on = ("--manifest-path", manifest)
    checked = ("check", "bans", "licenses", "sources")
    if (
        run("cargo", "fetch", "--locked", *on) != 0
        or run(*DENY, *on, "--config", config, *checked) != 0
    ):
        return False
    with tempfile.TemporaryDirectory() as out:
        variants = deny_skips.variants(config, Path(out))
        stale = [
            spec
            for spec, variant in variants
            if run(
                *DENY,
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


def main(argv: list[str]) -> int:
    """Check every workspace of the tree, past a red one.

    Returns:
        0 when every root is green or no Cargo.lock is tracked, 1 when
        any root is red.

    Raises:
        findings.RefusedError: cargo is missing, or no manifest is.

    """
    argparse.ArgumentParser(
        prog="belt deny-lint",
        description="Check each Rust workspace against its own deny.toml",
    ).parse_args(argv)
    if not selections.selected("cargo-locks"):
        return skipped("no Cargo.lock tracked")
    # A repo with a lock has rust pinned as a build input; cargo absent
    # is a broken toolchain, and skipping would be the vacuous-success
    # failure.
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    roots = rust_workspaces.resolved()
    if roots is None:
        return 1
    if not roots:
        raise findings.RefusedError(NO_MANIFEST)
    return walked(roots, lint_root)
