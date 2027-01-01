"""The body of `lint:deny`, run by its task (#2009, #1926).

Usage:
  belt deny-lint

The gate half of the dependency track (docs/dependency-track.md). No
Cargo.lock tracked is the skip.

THE POLICY IS THE CANON'S, and a repository's deny.toml holds the lists
that describe its tree (#3861): belt/deny_config.py composes what
cargo-deny reads from the two, and refuses a key that is the org's.

Deterministic: the outcome is a function of each Cargo.lock, the
deny.toml committed beside it, the targets the repository's tracked files
name, and the policy of the canon's commit the gate pins. `cargo fetch
--locked` first (fetching pinned inputs is the same category as fetching
the toolchain), and cargo-deny itself is run offline. A check that reads
a moving feed is an audit's: advisories (RustSec) are audit:deny's
(belt/deny_audit.py), and the crates the standard library replaces, a
list cargo-deny clones while it runs, are audit:std-replacements'
(belt/std_replacements.py). The gate allows that list's one finding in
every call it makes, whatever copy of the list the machine holds (#3279).

EVERY WARNING IS RED (#3861). An allowance nothing uses (a skip of a
crate that is not in the graph or has one version there, a build script
or a file pattern no crate has) is a warning of cargo-deny's, which
exits 0 on it, and would let the crate through if one of that name came
back. `-D warnings` covers the next kind cargo-deny adds too.

A CRATE CARGO-HAKARI GENERATES IS JUDGED, BUT BY ONE RULE (#3949). Where
a workspace tracks that tool's config, the check runs on the whole graph
with the workspace-dependencies rule lifted, and a second call holds that
rule alone, over the graph without the generated crate. belt/deny_config.py
composes both. Both are run, past a red first one.

ONE RUN PER WORKSPACE (#2009). A second lockfile met no policy while
only the root was checked. Each root R from belt/rust_workspaces.py
(#2004) is checked with the lists BESIDE ITS MANIFEST: they are sized to
the root's graph, and cargo-deny's own upward search would let a root
that forgot its file silently take the parent's. `--config` goes before
`check`; cargo-deny refuses it after (measured). Every root is run past
a red one, a refusal written where it is met, and the task is red when
any was.

A `skip-tree` THAT HIDES NOTHING is the one dead exception cargo-deny
does not say: where its root is in the graph and hides no duplicate,
there is no warning (measured, 0.22.3). So its necessity is tested: each
is removed in turn (belt/deny_skips.py) and the check run again. One the
check passes without does nothing, and the gate names it.

Run in the repository's root, with cargo pinned and cargo-deny on
PATH; stdlib only.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    deny_config,
    deny_skips,
    findings,
    launcher,
    pinned,
    rust_workspaces,
    selections,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Callable

NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " checked by nothing"
)
# cargo-deny as `cargo deny` starts it: the plugin, then `deny`.
DENY = ("cargo-deny", "deny")
# What makes each check of the gate a function of the tree (#3279), no
# network and no finding from the list of replaced crates, and every other
# warning red (#3861).
GATE_CHECK = ("--offline", "check", "-D", "warnings", "-A", "replaced-in-std")


def run(*argv: str, quiet: bool = False) -> int:
    """Run one command, its output this process's unless quiet.

    Returns:
        Its exit status.

    """
    sink = subprocess.DEVNULL if quiet else None
    return subprocess.run(list(argv), stdout=sink, stderr=sink).returncode


def checked(manifest: str, config: Path, *checks: str, quiet: bool = False) -> bool:
    """Run cargo-deny's `checks` on one workspace, as the gate runs every one.

    Returns:
        True when they passed.

    """
    on = ("--manifest-path", manifest, "--config", str(config))
    return run(*DENY, *on, *GATE_CHECK, *checks, quiet=quiet) == 0


def walked(roots: list[str], check: Callable[[str], bool]) -> int:
    """Check every root, past a red one: the walk of each cargo-deny task.

    A root's refusals are written where they are met, and the walk goes on:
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
        except* findings.RefusedError as refused:
            for refusal in launcher.leaves(refused):
                refusal.write()
    return status


def lint_root(manifest: str, built: list[str]) -> bool:
    """Check one workspace against the policy, over the targets `built`.

    A file beside it that is not lists alone is `deny_config.repository`'s
    refusal, and a config of cargo-hakari's that names no generated crate
    `deny_config.workspace_rule`'s.

    Returns:
        True when the root is green; False when cargo or cargo-deny, whose
        words are above, made it red.

    Raises:
        findings.RefusedError: a skip-tree of it is no longer needed.

    """
    document = deny_config.repository(manifest, built)
    rule = deny_config.workspace_rule(manifest, built)
    lists = deny_config.beside(manifest, "deny.toml")
    if run(pinned.toolchain("cargo"), "fetch", "--locked", "--manifest-path", manifest):
        return False
    with tempfile.TemporaryDirectory() as scratch:
        config = deny_config.write(document, Path(scratch, lists))
        green = checked(manifest, config, "bans", "licenses", "sources")
        if rule is not None:
            alone = deny_config.write(rule, Path(scratch, f"{deny_config.RULE}.toml"))
            green = checked(manifest, alone, "bans") and green
        if not green:
            return False
        stale = [
            spec
            for spec, variant in deny_skips.variants(config, Path(scratch))
            if checked(manifest, variant, "bans", quiet=True)
        ]
    if stale:
        raise findings.RefusedError(
            f"skip-tree no longer needed: {' '.join(stale)}",
            [
                (
                    "the check passes without it, so the upstream lag it was"
                    " written for is over"
                ),
                (
                    f"delete the entry from {lists} — an exception that"
                    " outlives its cause is not a decision"
                ),
            ],
            subject=manifest.rpartition("/")[0],
        )
    return True


def workspaces() -> list[str]:
    """List the workspaces of a tree that tracks a Cargo.lock.

    Returns:
        Each root's manifest, never none.

    Raises:
        findings.RefusedError: no manifest is tracked.

    """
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
        description="Check each Rust workspace against the org's dependency policy",
    ).parse_args(argv)
    if not selections.selected("cargo-locks"):
        return skipped("no Cargo.lock tracked")
    roots, built = workspaces(), deny_config.targets()
    return walked(roots, lambda root: lint_root(root, built))
