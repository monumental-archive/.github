"""The body of `audit:deny`, run by its task (#1926, #2009).

Usage:
  belt deny-audit

The Rust lock's advisories, judged against the canon's decisions. No
Cargo.lock tracked is the skip.

audit:*, not lint:*: a new advisory fails unrelated work, which is a
property of the feed, not the diff.

THE EXIT IS A WRITTEN DECISION, NEVER AN OVERRIDE, and it is written
once (#1926): the canon's security/vex/, joined on the exact
(advisory, package, version) triple by `stele assert advisories`, as
audit:go-vulns has done since #640. A repository keeps no advisory
`ignore` — lint:deny refuses one — because an ignore is keyed by the
advisory alone, excuses it at every version, and was a second copy of
a decision the canon already holds.

cargo-deny writes its JSON to STDERR (probed: stdout is empty), and its
exit status is NOT the verdict and is not read: it is 1 for a finding
and for a failure alike. A scan that did not finish is stele's
CANNOT_JUDGE. The fetch is quiet because its download progress buried
a red job's verdict (250 of 304 lines, measured).

ONE SCAN PER WORKSPACE (#2009), lint:deny's loop: each root from
belt/rust_workspaces.py (#2004), against the deny.toml beside its
manifest, passed by path before `check`. Every root is scanned past a
red one, a refusal written where it is met, and the task is red when
any was.

The subject is the root's lock, `Cargo.lock` for the top and
`<dir>/Cargo.lock` for another: what the scan covers. It is a label;
stele joins a decision on the package version, not on the subject. The
judgment, and every rule of it, is stele's (stele's docs/vex-join.md),
run through belt/stele_findings.py in this process.

Run in the repository's root, with cargo, cargo-deny and stele on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import findings, rust_workspaces, selections, stele_findings, tracked
from belt.deny_lint import DENY, NO_CARGO, NO_POLICY, policy, walked
from belt.skipped import Skip, skipped
from belt.tree import ROOT

SCAN = ("--format", "json", "check", "advisories")
NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " scanned by nothing"
)


def vex_dir() -> Path:
    """Name the canon's decisions: security/vex/ in the belt's own tree.

    Returns:
        The directory.

    """
    return ROOT / "security" / "vex"


def audit_root(manifest: str, vex: Path, scan: Path) -> bool:
    """Scan one workspace and have stele judge the scan.

    Returns:
        True when stele judged the root clean; False when it did not, or
        cargo could not fetch the root, its words above.

    Raises:
        findings.RefusedError: the root has no policy.

    """
    directory, config = policy(manifest)
    if not tracked.has(config):
        raise findings.RefusedError(NO_POLICY, subject=directory)
    on = ("--manifest-path", manifest)
    fetched = subprocess.run(["cargo", "fetch", "--locked", "--quiet", *on]).returncode
    if fetched != 0:
        return False
    # The status is 1 for a finding and a failure alike, so it is no
    # verdict; stele judges the scan, an unfinished one CANNOT_JUDGE.
    with scan.open("wb") as err:
        subprocess.run([*DENY, *on, "--config", config, *SCAN], stderr=err)
    lock = f"{directory}/Cargo.lock" if directory else "Cargo.lock"
    return (
        stele_findings.main([
            "assert",
            "advisories",
            "--",
            "--scanner",
            "cargo-deny",
            "--scan",
            str(scan),
            "--vex",
            str(vex),
            "--subject",
            lock,
        ])
        == 0
    )


def locks() -> list[str] | Skip:
    """List the tracked Cargo.locks the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("cargo-locks") or Skip("no Cargo.lock tracked")


def main(argv: list[str]) -> int:
    """Scan every workspace of the tree, past a red one.

    Returns:
        0 when every root is judged clean or no Cargo.lock is tracked, 1
        when any root is red.

    Raises:
        ExceptionGroup: cargo, stele or a manifest is missing, one
            `findings.RefusedError` for each.

    """
    argparse.ArgumentParser(
        prog="belt deny-audit",
        description="Judge each Rust workspace's advisories against the canon's VEX",
    ).parse_args(argv)
    found = locks()
    if isinstance(found, Skip):
        return skipped(found.why)
    # The scan needs cargo and stele, and neither needs the other, so
    # each one missing is refused together (#2500); only the roots need
    # cargo, so they are asked once it is there.
    missing: list[findings.RefusedError] = []
    cargo = shutil.which("cargo")
    if cargo is None:
        missing.append(findings.RefusedError(NO_CARGO))
    if shutil.which("stele") is None:
        missing.append(findings.RefusedError("stele missing from the belt"))
    roots = [] if cargo is None else rust_workspaces.resolved()
    if cargo is not None and not roots:
        missing.append(findings.RefusedError(NO_MANIFEST))
    if missing:
        raise ExceptionGroup("audit:deny cannot scan", missing)
    vex = vex_dir()
    with tempfile.TemporaryDirectory() as scratch:
        scan = Path(scratch) / "scan.json"  # pragma: no mutate -- only stele reads it
        return walked(roots, lambda root: audit_root(root, vex, scan))
