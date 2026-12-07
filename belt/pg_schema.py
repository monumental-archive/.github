"""Compare or write a pgrx extension's SQL surface snapshot (#896).

The body of `lint:pg-schema` (`check`) and `fix:pg-schema` (`write`),
one command so the lint and its fixer generate the surface the same way
and cannot drift into judging one surface and writing another. It was
`mise/pg-schema.sh` until #2191 moved it here. The judging and writing
have table tests in `test_pg_schema.py`; the body's branches, in
`test_pg_schema_task.py`.

THE EXTENSION IS DERIVED, never declared, and so is its snapshot's
path, `schema.snapshot.sql` beside the extension's Cargo.toml, so a
repository configures nothing. Both come from belt/pg_snapshots.py, the
one answer lint:sql also takes to leave these files to this task
(#1240): the two cannot disagree about which files the belt owns. Only
a tree with no extension skips.

ONE MAJOR, THE HIGHEST DECLARED, `lint:pg-clippy`'s choice and reason:
the surface is one set of `#[pg_extern]`s, not one per major, and
`test:pgrx` compiles every major anyway. Each extension's `cargo pgrx
schema` runs with its own major's ICU headers and Postgres
(belt/rust_task.py's `at_major`, #1774, #1940), its raw output under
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
import sys
from pathlib import Path

from belt import decoded, findings, pg_snapshots, rust_task, tracked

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


def surface(raw: str) -> str | None:
    """Read and normalise the generated schema, or say why it cannot be.

    Returns:
        The normalised surface, or None after printing the reason.

    """
    try:
        text = decoded.load_text(Path(raw).read_bytes())
    except (OSError, decoded.UndecodableError) as err:
        findings.finding("", f"cannot read the generated schema: {raw}: {err}")
        return None
    generated = normalise(text)
    if not generated:
        findings.finding(
            "",
            "the generated schema normalised to nothing",
            ["an extension with no SQL surface cannot be right"],
        )
        return None
    return generated


def check(raw: str, snapshot: str) -> int:
    """Hold the generated surface to the tracked snapshot.

    The snapshot and the generation are two inputs, each said when
    unusable, so one red names both (#2500); only the comparison needs
    the two.

    Returns:
        0 when they match; 1 when the snapshot is untracked, unreadable
        or different, or the generation is unusable.

    """
    recorded = None
    if tracked.has(snapshot):
        try:
            recorded = decoded.load_text(Path(snapshot).read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            findings.finding("", f"cannot read {snapshot}: {err}")
    else:
        findings.finding(
            "",
            f"no snapshot tracked at {snapshot}",
            [f"run `mise run {FIX}` to write it, read it, and commit it"],
        )
    generated = surface(raw)
    if recorded is None or generated is None:
        return 1
    if recorded == generated:
        return 0
    sys.stdout.writelines(
        difflib.unified_diff(
            recorded.splitlines(keepends=True),
            generated.splitlines(keepends=True),
            fromfile=snapshot,
            tofile="generated",
        ),
    )
    findings.finding(
        "",
        f"the SQL surface differs from {snapshot}",
        [
            "read the diff above first: it is the surface change this commit makes",
            f"if it is intended, run `mise run {FIX}` and commit the snapshot with",
            "the upgrade script it implies (sql/<ext>--<previous>--<this>.sql)",
        ],
    )
    return 1


def write(raw: str, snapshot: str) -> int:
    """Write the normalised generated surface to the snapshot path.

    Returns:
        0 once written; 1 when the generation is unusable or the path
        cannot be written.

    """
    generated = surface(raw)
    if generated is None:
        return 1
    try:
        Path(snapshot).write_text(generated)
    except OSError as err:
        findings.finding("", f"cannot write {snapshot}: {err}")
        return 1
    print(f"{FIX}: wrote {snapshot}")
    return 0


def generate(each: pg_snapshots.Snapshot, out: Path, prepared: dict[str, str]) -> int:
    """Run `cargo pgrx schema` for one extension at its own major.

    Returns:
        The compile's status; 1 when the major could not be provisioned.

    """
    major = each.major
    return rust_task.at_major(
        str(major),
        [
            "cargo",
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
        derivation's or the registration's red status; 1 on a finding.

    """
    label = LINT if mode == "check" else FIX
    status, owned = pg_snapshots.derive()
    if status != 0:
        return status
    if not owned:
        print(f"{label}: no pgrx extension tracked, skipped")
        return 0
    if shutil.which("cargo-pgrx") is None:
        findings.finding("", NO_CARGO_PGRX)
        return 1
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
    failed compile leaves only its own extension unjudged.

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
            status = judged(str(out / f"{each.name}.raw.sql"), each.path)
        if status == 0:
            done += f" {each.name}(pg{each.major})"
        elif red is None:
            red = status
    if red is not None:
        return red
    if mode == "check":
        print(f"{LINT}: SQL surface matches the snapshot:{done}")
    else:
        print(f"{FIX}: snapshot written — read the diff before committing it:{done}")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str


def main(argv: list[str]) -> int:
    """Run `check` (lint:pg-schema) or `write` (fix:pg-schema).

    Returns:
        The body's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt pg-schema", description="Check or write the schema snapshot"
    )
    parser.add_argument("mode", choices=("check", "write"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    return body(args.mode)
