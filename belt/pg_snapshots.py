"""Which pg-schema snapshots the belt owns (#1240).

One derivation, three consumers: `lint:pg-schema` and `fix:pg-schema`
(belt/pg_schema.py) generate and write these files, and
`lint:sql` and `fix:sql` (belt/sql_lint.py) leave exactly these files
out of sqlfluff's file list. Two copies of the answer would let a task
lint a file the other owns, which is the defect: the belt wrote a
snapshot and then linted it red.

THE EXTENSIONS ARE DERIVED, never declared: belt/gate_surface.py calls a
member a pgrx extension when it depends on pgrx AND carries pgNN
features. The snapshot is `schema.snapshot.sql` beside that extension's
Cargo.toml. Never a filename match: a hand-written `schema.snapshot.sql`
anywhere else is the repository's own SQL and stays linted.

`belt pg-snapshots` prints one record per extension, tab-separated, no
field ever empty:

    <snapshot path> <package name> <highest declared major> <crate dir>

Nothing at all when no Cargo.toml is tracked or no member is an
extension; the caller says which of those it was. Exit 1 on a finding
(cargo missing, an extension with no directory, a document that names
no workspace), cargo's status when `cargo metadata` fails: a red
derivation must never read as a workspace with no extension.

Stdlib only.
"""

from __future__ import annotations

import argparse
import shutil
from dataclasses import dataclass

from belt import findings, rust_task, selections
from belt.rust_task import NO_CARGO

EXIT_RED = 1
SNAPSHOT = "schema.snapshot.sql"


@dataclass(frozen=True)
class Snapshot:
    """One extension's snapshot, as the belt owns it."""

    path: str
    name: str
    major: str
    dir: str


def snapshot_path(directory: str) -> str:
    """Spell a crate's snapshot as `org_tracked` spells it.

    lint:sql compares the two as text, so a crate at the workspace root
    (`.`) owns `schema.snapshot.sql`, never `./schema.snapshot.sql`.

    Returns:
        The snapshot's path from the tree's top.

    """
    return SNAPSHOT if directory == "." else f"{directory}/{SNAPSHOT}"


def derive() -> tuple[int, list[Snapshot]]:
    """Derive the snapshots the belt owns in the working directory's tree.

    Returns:
        The status, and one Snapshot per extension; none on a red.

    """
    if not selections.selected("cargo-manifests"):
        return 0, []
    cargo = shutil.which("cargo")
    if cargo is None:
        findings.finding("", NO_CARGO)
        return EXIT_RED, []
    # A failed cargo is its own status, never an empty document read as
    # a workspace with no extension.
    status, surface = rust_task.surface(cargo)
    if status != 0:
        return status, []
    owned: list[Snapshot] = []
    for crate in surface:
        if crate.kind != "pgrx":
            continue
        if not crate.dir:
            findings.finding(
                "", f"{crate.spec} is a pgrx extension cargo reports no directory for"
            )
            return EXIT_RED, []
        owned.append(
            Snapshot(
                path=snapshot_path(crate.dir),
                name=crate.name,
                major=str(crate.majors[-1]),
                dir=crate.dir,
            )
        )
    return 0, owned


def main(argv: list[str]) -> int:
    """Print the snapshots the belt owns, one record each.

    Returns:
        0, or the derivation's red status.

    """
    argparse.ArgumentParser(
        prog="belt pg-snapshots",
        description="the pg-schema snapshots the belt owns",
    ).parse_args(argv)
    status, owned = derive()
    for each in owned:
        print(f"{each.path}\t{each.name}\t{each.major}\t{each.dir}")
    return status
