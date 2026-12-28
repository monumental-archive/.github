"""Which pg-schema snapshots the belt owns (#1240).

`lint:pg-schema` and `fix:pg-schema` (belt/pg_schema.py) generate and
write these files, and `lint:sql` and `fix:sql` (belt/sql_lint.py) leave
them out of sqlfluff's file list: the belt wrote a snapshot and then
linted it red.

THE EXTENSIONS ARE DERIVED, never declared: belt/gate_surface.py calls a
member a pgrx extension when it depends on pgrx AND carries pgNN
features. The snapshot is `schema.snapshot.sql` beside that extension's
Cargo.toml.

THE NAME IS THE SNAPSHOT'S ALONE (#3550). To ask which crates are
extensions is to run the repository's cargo, and `lint:sql` starts nothing
but the belt's sqlfluff, so it leaves out every tracked file of the name.
`lint:pg-schema`, which does ask, refuses one that is no extension's
(`stray`), with or without a Cargo.toml: between the two no SQL file is
left unjudged. A `*.snapshot.*` file is a promise's record
(CONTRIBUTING.md), and a file that is not one is not given the name.

`derive` gives one Snapshot per extension: the snapshot's path, the
package's name, its highest declared major and the crate's directory.
None at all when no Cargo.toml is tracked or no member is an
extension; the caller says which of those it was. A derivation that
cannot be made raises (#2905): cargo missing, an extension with no
directory, and a failed `cargo metadata` or a document that names no
workspace, with its own status (#2444). It must never read as a
workspace with no extension.

Stdlib only.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import PurePosixPath

from belt import findings, rust_task, selections
from belt.rust_task import NO_CARGO

SNAPSHOT = "schema.snapshot.sql"


@dataclass(frozen=True)
class Snapshot:
    """One extension's snapshot, as the belt owns it."""

    path: str
    name: str
    major: int
    dir: str


def snapshot_path(directory: str) -> str:
    """Spell a crate's snapshot as git spells it.

    lint:sql compares the two as text, so a crate at the workspace root
    (`.`) owns `schema.snapshot.sql`, never `./schema.snapshot.sql`.

    Returns:
        The snapshot's path from the tree's top.

    """
    return SNAPSHOT if directory == "." else f"{directory}/{SNAPSHOT}"


def named(path: str) -> bool:
    """Say whether a tracked file has the snapshot's name.

    Returns:
        True for `schema.snapshot.sql` in any directory.

    """
    return PurePosixPath(path).name == SNAPSHOT


def stray(owned: list[Snapshot]) -> findings.RefusedError | None:
    """Refuse a tracked file of the name that is none of the snapshots owned.

    The files are `lint:sql`'s, which reads none of the name.

    Returns:
        The refusal, naming each; None where there is none.

    """
    paths = {each.path for each in owned}
    found = [
        file for file in selections.selected("sql") if named(file) and file not in paths
    ]
    if not found:
        return None
    return findings.RefusedError(
        f"a tracked {SNAPSHOT} is beside no pgrx extension's Cargo.toml:",
        [
            *found,
            "the name is the belt's record of an extension's SQL surface, which",
            "lint:sql does not read: rename the file",
        ],
    )


def derive() -> list[Snapshot]:
    """Derive the snapshots the belt owns in the working directory's tree.

    Returns:
        One Snapshot per extension; none when there is none.

    Raises:
        findings.RefusedError: cargo is missing, or it reports no
            directory for an extension; a failed `cargo metadata` is
            belt/cargo_workspace.py's.

    """
    if not selections.selected("cargo-manifests"):
        return []
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    owned: list[Snapshot] = []
    for crate in rust_task.surface():
        if crate.kind != "pgrx":
            continue
        if not crate.dir:
            raise findings.RefusedError(
                f"{crate.spec} is a pgrx extension cargo reports no directory for"
            )
        owned.append(
            Snapshot(
                path=snapshot_path(crate.dir),
                name=crate.name,
                major=crate.majors[-1],
                dir=crate.dir,
            )
        )
    return owned
