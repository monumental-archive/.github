"""Package a workspace's crates and keep exactly what crates.io receives.

The rust-crate class's Package step (#1384 moved it here from the
workflow's shell, refusals unchanged). Run from the caller's workspace
root, with EXCLUDE_FLAGS as belt/release/exclude_flags.py prints it
(`--exclude a --exclude b`, or empty).

VERIFIED, THEN WITHOUT VERIFYING (#1273). `exclude` means only "this job
cannot compile it", so an excluded member is still packaged: the
verified `cargo package` leaves it out, and a second run, `--no-verify`,
writes its .crate without compiling it (its compile check is the class
that owns it, pgrx-extension). That run rewrites the
verified crates too, so each must come out byte-identical, or the bytes
hashed and published would not be the bytes that were verified.
Measured on a fixture workspace, cargo 1.97.1: the second run
reproduces the first byte for byte. No --allow-dirty anywhere: omitting
the flag is what refuses a dirty tree.

A FUZZ HARNESS IS IN NEITHER RUN (#2960). No class ships one, so
EXCLUDE_FLAGS names it for the verified run, and the second run leaves
it out by the same function, belt/release/exclude_flags.py's `left_out`.
Packaging it would also fail: a harness may depend on its crate by a
bare path, which `cargo package` refuses, verifying or not (measured,
cargo 1.97.1). The second run exists for the caller's own exclusions, so
a harness alone does not start it.

THE SUBJECT SET IS CRATES.IO'S (#1310). `cargo package` does not read
the `publish` key, so it writes a crate for a `publish = false` member
too, and every crate left in target/package is hashed, planned,
uploaded and fetched back from static.crates.io by the verifier, which
fails on one the registry never got. So a crate
belt/release/crates_io_members.py does not name is removed here, after
it was packaged, before anything hashes it; and a crate it names that
cargo did not write fails by name. That module is the one the
publisher reads, so the subjects and the uploads are one set.

Exit status: 0 packaged, 1 on a finding or a refusal, else cargo's own
failing status, its refusal naming the command that failed.
"""

import argparse
import hashlib
import subprocess
from pathlib import Path

from belt import cargo_workspace, decoded, findings, inputs
from belt.release import crates_io_members, exclude_flags

PACKAGE = Path("target") / "package"


def cargo(*args: str) -> None:
    """Run cargo, its output straight to the step's log.

    Raises:
        findings.RefusedError: cargo exited non-zero, having said why,
            with its status.

    """
    status = subprocess.run(["cargo", *args]).returncode
    if status != 0:
        raise findings.RefusedError(
            f"cargo {' '.join(args)} exited {status}", status=status
        )


def digests() -> dict[Path, str]:
    """Hash every crate cargo wrote.

    Returns:
        Each .crate in target/package to its sha256, in name order.

    """
    return {
        c: hashlib.sha256(c.read_bytes()).hexdigest()
        for c in sorted(PACKAGE.glob("*.crate"))
    }


def changed_unverified(verified: dict[Path, str]) -> list[str]:
    """Name each verified crate the --no-verify run rewrote differently.

    Returns:
        One line per crate whose bytes moved.

    """
    lines = []
    for crate, was in verified.items():
        now = hashlib.sha256(crate.read_bytes()).hexdigest()
        if now != was:
            lines.append(
                f"{crate.name} changed when packaged again"
                f" without verifying: {was} verified, {now} now"
            )
    return lines


def package(flags: str) -> list[str]:
    """Package, compare, and cut the set to what crates.io receives.

    A workspace cargo cannot describe ends the step at the launcher
    (#2444).

    Returns:
        The verdict's lines, the crates that changed or the crates not
        written; empty when the set is packaged and cut.

    Raises:
        findings.RefusedError: there is no crate to verify, or cargo's
            metadata does not decode; a cargo that failed is `cargo`'s.

    """
    left = flags.split()
    cargo("package", "--workspace", "--locked", *left)
    document = cargo_workspace.workspace()
    harnesses = exclude_flags.flags(exclude_flags.left_out(document, ""))
    if left != harnesses:
        verified = digests()
        if not verified:
            raise findings.RefusedError(
                "cargo package wrote no crate to verify", annotate=True
            )
        cargo("package", "--workspace", "--locked", "--no-verify", *harnesses)
        changed = changed_unverified(verified)
        if changed:
            return changed
    try:
        shipping = crates_io_members.members(document)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), annotate=True) from err
    ships = set()
    missing = []
    for name, version in shipping:
        crate = f"{name}-{version}.crate"
        ships.add(crate)
        if not (PACKAGE / crate).is_file():
            missing.append(
                f"{name} {version} publishes to crates.io,"
                f" but cargo package wrote no {crate}"
            )
    if missing:
        return missing
    for packed in sorted(PACKAGE.glob("*.crate")):
        if packed.name not in ships:
            packed.unlink()
            print(
                f"{packed.name} is not published to crates.io (publish key);"
                " not a release subject",
            )
    return []


def main(argv: list[str]) -> int:
    """Run the Package step.

    EXCLUDE_FLAGS not set, and a set that cannot be packaged, end it at
    the launcher (`inputs.stated`'s refusal, `package`'s).

    Returns:
        0 packaged, 1 when a crate changed or was not written.

    """
    argparse.ArgumentParser(
        prog="belt package-crates", description="Run the Package step"
    ).parse_args(argv)
    red = package(inputs.stated("EXCLUDE_FLAGS"))
    for line in red:
        findings.finding("", line, annotate=True)
    return 1 if red else 0
