"""The body of `audit:deny`, run by its task (#1926, #2009).

Usage:
  belt deny-audit

The Rust lock's advisories, judged against the canon's decisions. The
task keeps its guard (a tracked Cargo.lock), its skip message and the
call; everything after the guard is here.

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
red one, and the task is red when any was.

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
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import findings, rust_workspaces, stele_findings, tracked
from belt.deny_lint import NO_CARGO, NO_POLICY, deny, policy
from belt.tree import ROOT

SCAN = ("--format", "json", "check", "advisories")
NO_MANIFEST = (
    "Cargo.lock tracked but no Cargo.toml — a lock with no manifest is"
    " scanned by nothing"
)


def vex_dir() -> Path:
    """Name the canon's decisions: security/vex/ in ORG_CANON_DIR.

    Returns:
        The directory; under the package's own tree where ORG_CANON_DIR
        is unset or empty.

    """
    return Path(os.environ.get("ORG_CANON_DIR") or ROOT) / "security" / "vex"


def audit_root(cargo: str, manifest: str, vex: Path, scan: Path) -> bool:
    """Scan one workspace and have stele judge the scan.

    Returns:
        True when stele judged the root clean; False when it did not, or
        the root could not be scanned.

    """
    directory, config = policy(manifest)
    if not tracked.has(config):
        findings.finding(directory, NO_POLICY)
        return False
    on = ("--manifest-path", manifest)
    fetched = subprocess.run([cargo, "fetch", "--locked", "--quiet", *on]).returncode
    if fetched != 0:
        return False
    # The status is 1 for a finding and a failure alike, so it is no
    # verdict; stele judges the scan, an unfinished one CANNOT_JUDGE.
    with scan.open("wb") as err:
        subprocess.run([*deny(), *on, "--config", config, *SCAN], stderr=err)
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


def main(argv: list[str]) -> int:
    """Scan every workspace of the tree, past a red one.

    Returns:
        0 when every root is judged clean, 1 when any is red.

    """
    argparse.ArgumentParser(
        prog="belt deny-audit",
        description="Judge each Rust workspace's advisories against the canon's VEX",
    ).parse_args(argv)
    # The scan needs cargo, stele and the canon's decisions, and none
    # needs another, so every one missing is said before the scan is
    # refused (#2500); only the roots need cargo.
    red = False
    cargo = shutil.which("cargo")
    if cargo is None:
        findings.finding("", NO_CARGO)
        red = True
    if shutil.which("stele") is None:
        findings.finding("", "stele missing from the belt")
        red = True
    vex = vex_dir()
    if not vex.is_dir():
        findings.finding(
            "",
            f"{vex} is not a directory, so the org's triage decisions cannot be read",
            [
                (
                    "the org belt did not arrive: CI sets MISE_GLOBAL_CONFIG_FILE,"
                    " locally run: lefthook run post-checkout"
                )
            ],
        )
        red = True
    if cargo is None:
        return 1
    roots = rust_workspaces.resolved()
    if roots == []:
        findings.finding("", NO_MANIFEST)
    if red or not roots:
        return 1
    status = 0
    with tempfile.TemporaryDirectory() as scratch:
        scan = Path(scratch) / "scan.json"  # pragma: no mutate -- only stele reads it
        for root in roots:
            if not audit_root(cargo, root, vex, scan):
                status = 1
    return status
