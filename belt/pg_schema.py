"""Compare or write a pgrx extension's SQL surface snapshot (#896).

The body of `lint:pg-schema` (`check`) and `fix:pg-schema` (`write`),
one command so the lint and its fixer generate the surface the same way
and cannot drift into judging one surface and writing another. It was
`mise/pg-schema.sh` until #2191 moved it here, and each task is this
one command (#2706): a tree with no Cargo.toml tracked skips here. The
judging and writing have table tests in `test_pg_schema.py`; the body's
branches, in `test_pg_schema_task.py`.

THE EXTENSION IS DERIVED, never declared, and so is its snapshot's
path, `schema.snapshot.sql` beside the extension's Cargo.toml, so a
repository configures nothing. Both come from belt/pg_snapshots.py, the
one answer to which files the belt owns (#1240). Only a tree with no
extension skips. `lint:sql` leaves every file of the name to this task and
asks cargo nothing, so `check` refuses a tracked one that is no
extension's (#3550), in a tree with no Cargo.toml too.

ONE MAJOR, THE HIGHEST DECLARED, `lint:pg-clippy`'s choice and reason:
the surface is one set of `#[pg_extern]`s, not one per major, and
`test:pgrx` compiles every major anyway. Each extension's `cargo pgrx
schema` runs with its own major's ICU headers and Postgres
(belt/rust_task.py's `at_major`, #1774, #1940), and makes no request
where the run is offline (belt/offline.py), its raw output under
`<target>/pg-schema/`, which cargo already ignores, so a reader can
open it after a red.

NORMALISED, never raw. pgrx annotates every item with its source
location (`-- src/lib.rs:33`), so an edit that only shifts a line number
would diff, and its own header states that item ordering is not stable —
it is driven by a dependency graph. A check that fires on unrelated
refactors is a check people learn to regenerate without reading. So
comments are stripped, whitespace is collapsed, and statements are
sorted one per line, which leaves exactly what is guarded: the set of
SQL objects and their signatures.

Ported from edtf's `.github/scripts/schema-snapshot.sh` unchanged in
effect, so edtf's tracked snapshot passes as it stands. The split on
`;` and the comment strip are lexical and know nothing of string
literals or dollar quoting; pgrx's generated surface carries neither in
a form that splits differently, and a snapshot that ever did would show
it as a diff, not hide it.

AN EXTENSION WITH NO SNAPSHOT IS RED, never a skip (ruled on #896). A
skip would let any extension leave its surface unguarded by tracking
nothing, which is the defect the check exists to end. TRACKED is what
counts, asked of git: a file written by `fix:pg-schema` and never
committed guards nothing in CI.

Usage:
    belt pg-schema check   (lint:pg-schema)
    belt pg-schema write   (fix:pg-schema)
"""

import argparse
import difflib
import os
import re
import shutil
from pathlib import Path

from belt import (
    decoded,
    findings,
    offline,
    pg_snapshots,
    pinned,
    rust_task,
    selections,
    tracked,
    workflow_command,
)
from belt.skipped import skipped

LINT = "lint:pg-schema"
FIX = "fix:pg-schema"
NO_CARGO_PGRX = "cargo-pgrx missing — a pgrx crate pins it as a build input"


def normalise(text: str) -> str:
    """Reduce generated SQL to its sorted statements, comments stripped.

    Returns:
        One statement per line, sorted, each ending in `;`, with a
        trailing newline; the empty string when nothing survives.

    """
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    text = re.sub(r"--[^\n]*", " ", text)
    statements = []
    for raw in text.split(";"):
        collapsed = " ".join(raw.split())
        if collapsed:
            statements.append(collapsed + ";")
    if not statements:
        return ""
    return "\n".join(sorted(statements)) + "\n"


def surface(raw: str) -> str:
    """Read and normalise the generated schema.

    Returns:
        The normalised surface.

    Raises:
        findings.RefusedError: it cannot be read, or normalises to
            nothing.

    """
    try:
        text = decoded.text_file(Path(raw))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"cannot read the generated schema: {err}", subject=raw
        ) from err
    generated = normalise(text)
    if not generated:
        raise findings.RefusedError(
            "the generated schema normalised to nothing",
            ["an extension with no SQL surface cannot be right"],
        )
    return generated


def recorded(snapshot: str) -> str:
    """Read the tracked snapshot: tracked, as the module says, asked of git.

    Returns:
        Its text.

    Raises:
        findings.RefusedError: it is not tracked, or cannot be read.

    """
    if not tracked.has(snapshot):
        raise findings.RefusedError(
            f"no snapshot tracked at {snapshot}",
            [f"run `mise run {FIX}` to write it, read it, and commit it"],
        )
    try:
        return decoded.text_file(Path(snapshot))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"cannot be read: {err}", subject=snapshot) from err


def check(raw: str, snapshot: str) -> list[findings.RefusedError]:
    """Hold the generated surface to the tracked snapshot.

    The snapshot and the generation are two inputs, each refused when
    unusable, so one red names both (#2500); only the comparison needs
    the two. A difference is printed as a diff before it is refused.

    Returns:
        The judgement's refusals, for the walk to write: none when the
        two match; the snapshot's, then the generation's; or that they
        differ.

    """
    read: list[str] = []
    refusals: list[findings.RefusedError] = []
    for reader, source in ((recorded, snapshot), (surface, raw)):
        try:
            read.append(reader(source))
        except findings.RefusedError as refused:
            refusals.append(refused)
    if refusals:
        return refusals
    want, generated = read
    if want == generated:
        return []
    for line in difflib.unified_diff(
        decoded.ended_lines(want),
        decoded.ended_lines(generated),
        fromfile=snapshot,
        tofile="generated",
    ):
        workflow_command.say(line.removesuffix("\n"))
    return [
        findings.RefusedError(
            f"the SQL surface differs from {snapshot}",
            [
                "read the diff above first: it is the surface change this commit makes",
                f"if it is intended, run `mise run {FIX}` and commit the snapshot with",
                "the upgrade script it implies (sql/<ext>--<previous>--<this>.sql)",
            ],
        )
    ]


def write(raw: str, snapshot: str) -> list[findings.RefusedError]:
    """Write the normalised generated surface to the snapshot path.

    Returns:
        The judgement's refusals, for the walk to write: none once
        written; the generation's, or that the path cannot be written.

    """
    try:
        generated = surface(raw)
        Path(snapshot).write_text(generated)
    except findings.RefusedError as refused:
        return [refused]
    except OSError as err:
        return [findings.RefusedError(f"cannot write {snapshot}: {err}")]
    workflow_command.say(f"{FIX}: wrote {snapshot}")
    return []


def generate(each: pg_snapshots.Snapshot, out: Path, prepared: dict[str, str]) -> int:
    """Run `cargo pgrx schema` for one extension at its own major.

    Returns:
        The compile's status; 1 when the major could not be provisioned.

    """
    major = each.major
    return rust_task.at_major(
        str(major),
        [
            pinned.toolchain("cargo"),
            "pgrx",
            "schema",
            f"pg{major}",
            "--package",
            each.name,
            "--manifest-path",
            f"{each.dir}/Cargo.toml",
            "--no-default-features",
            "--features",
            f"pg{major}",
            "--out",
            str(out / f"{each.name}.raw.sql"),
        ],
        prepared,
    )


def body(mode: str) -> int:
    """Derive the extensions and ready this machine, then generate each.

    Returns:
        `generated`'s status; 0 when there is no extension; the
        registration's red status.

    Raises:
        findings.RefusedError: there is an extension and no cargo-pgrx, or
            none and a snapshot of none; a derivation that cannot be made
            is belt/pg_snapshots.py's.

    """
    owned = pg_snapshots.derive()
    stray = pg_snapshots.stray(owned) if mode == "check" else None
    if not owned:
        if stray is not None:
            raise stray
        return skipped("no pgrx extension tracked")
    if stray is not None:
        # Written, so the run is red, and the extensions are judged beside it.
        stray.write()
    if shutil.which("cargo-pgrx") is None:
        raise findings.RefusedError(NO_CARGO_PGRX)
    status, prepared = rust_task.register([each.major for each in owned])
    if status != 0:
        return status
    return generated(mode, owned, prepared)


def generated(
    mode: str, owned: list[pg_snapshots.Snapshot], prepared: dict[str, str]
) -> int:
    """Generate each extension's surface, then hold or write its snapshot.

    Every extension is compiled and judged, so one red names every
    snapshot that differs and every compile that fails (#2500); a
    failed compile leaves only its own extension unjudged. A judgement's
    refusals are written here, and the walk goes on.

    Returns:
        0 when every snapshot matched or was written; otherwise the
        first red's status, a compile's own or 1 for a snapshot.

    """
    out = Path(os.environ.get("CARGO_TARGET_DIR") or "target") / "pg-schema"
    out.mkdir(parents=True, exist_ok=True)
    judged = check if mode == "check" else write
    red: int | None = None
    done = ""
    for each in owned:
        status = generate(each, out, prepared)
        if status == 0:
            for refused in judged(str(out / f"{each.name}.raw.sql"), each.path):
                refused.write()
                status = refused.status
        if status == 0:
            done += f" {each.name}(pg{each.major})"
        elif red is None:
            red = status
    if red is not None:
        return red
    if mode == "check":
        workflow_command.say(f"{LINT}: SQL surface matches the snapshot:{done}")
    else:
        workflow_command.say(
            f"{FIX}: snapshot written — read the diff before committing it:{done}"
        )
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str


def main(argv: list[str]) -> int:
    """Run `check` (lint:pg-schema) or `write` (fix:pg-schema).

    Returns:
        0 on a skip, else the body's status; argparse's 2 on a usage
        error. A snapshot in a tree with no Cargo.toml is
        `pg_snapshots.stray`'s refusal, raised by `check`.

    """
    parser = argparse.ArgumentParser(
        prog="belt pg-schema", description="Check or write the schema snapshot"
    )
    parser.add_argument("mode", choices=("check", "write"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if not selections.selected("cargo-manifests"):
        stray = pg_snapshots.stray([]) if args.mode == "check" else None
        if stray is not None:
            raise stray
        return skipped("no Cargo.toml tracked")
    os.environ.update(offline.given(offline.CARGO))
    return body(args.mode)
