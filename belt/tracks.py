"""fix:tracks and lint:tracks: the four SLSA track tables (#349 S2).

The tables other repos conform to — docs/direction.md's track table and
the three per-track mappings — are rendered from slsa/levels.toml and
slsa/requirements.toml, between the `<!-- tracks:<marker>:begin -->`
and `<!-- tracks:<marker>:end -->` lines of each document. The TOML is
the source; the table cells are render output. One render serves both
halves, run in this process, so neither half runs the other (#82,
#764). The tasks' comments in mise/config.toml have the history.

  belt tracks fix: no tracked slsa/levels.toml or
  slsa/requirements.toml, a skip; otherwise every table rendered in
  place, relative to the working directory. A render that fails is
  said with why, at status 0: lint:tracks reds it, and a fixer leaves
  what it cannot write to its lint (#2496).

  belt tracks lint: canon-only, on the identity guard (#738, #858): no
  tracked security/identity.toml, a skip; an input the render reads
  untracked, red by name, never a skip; a render that fails, red; a
  document that differs from its render, its unified diff on stdout
  and red. Each red is a `findings.RefusedError`, written by the
  launcher (#2706).

A table is an array of tables; a cell is its row's field, a string as
written, any other value as compact JSON, a missing one `null`.
Between the markers the render writes an empty line, the header, the
rows and an empty line; a document with no begin marker is left as it
is, and one with a begin marker and no end loses what follows it.

Usage:
  belt tracks {fix,lint}

Exit 0 on a skip, a render or no drift, 1 on a finding, 2 on a usage
error. Stdlib only, through belt/decoded.py.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings, tracked
from belt.skipped import skipped

# The canon's identity: the tree that tracks it is the canon (#738).
IDENTITY = "security/identity.toml"
LEVELS = "slsa/levels.toml"
REQUIREMENTS = "slsa/requirements.toml"


class Table(NamedTuple):
    """One rendered table: where it goes and what it reads."""

    doc: str
    marker: str
    source: str
    key: str
    columns: tuple[str, ...]
    fields: tuple[str, ...]


TABLES = (
    Table(
        "docs/direction.md",
        "direction",
        LEVELS,
        "track",
        ("Track", "Ceiling", "Status", "Enforced by"),
        ("name", "ceiling", "status", "enforced"),
    ),
    Table(
        "docs/source-track.md",
        "source",
        REQUIREMENTS,
        "source",
        ("Requirement", "Level", "Enforcement"),
        ("requirement", "level", "enforcement"),
    ),
    Table(
        "docs/build-track.md",
        "build",
        REQUIREMENTS,
        "build",
        ("Requirement", "Discharged by"),
        ("requirement", "discharged_by"),
    ),
    Table(
        "docs/dependency-track.md",
        "dependency",
        REQUIREMENTS,
        "dependency",
        ("Level", "Demands", "Standing"),
        ("level", "demands", "standing"),
    ),
)
INPUTS = (LEVELS, REQUIREMENTS, *(table.doc for table in TABLES))


class RenderError(findings.RefusedError):
    """The data cannot be rendered: unreadable, not TOML, or misshapen.

    Its subject is the file the render read. A kind of refusal of its
    own (#2706), because the fixer catches it and says it at 0, and the
    lint catches it and says only that the render failed.
    """


def cell(value: object) -> str:
    """Write one field as its table cell.

    Returns:
        A string as written; any other value as compact JSON, a missing
        one (None) `null`.

    """
    if isinstance(value, str):
        return value
    return json.dumps(value, separators=(",", ":"), default=str)


def row(values: list[str]) -> str:
    """Join cells into one markdown table row.

    Returns:
        The row.

    """
    return "| " + " | ".join(values) + " |"


def rows(table: Table, data: dict[str, object]) -> list[str]:
    """Render a table's header and its rows from its source's data.

    Returns:
        The header, its rule and one line per entry.

    Raises:
        RenderError: the table is not an array of tables.

    """
    entries = data.get(table.key)
    if not isinstance(entries, list):
        raise RenderError(
            f"[[{table.key}]] is not an array of tables", subject=table.source
        )
    lines = [row(list(table.columns)), row(["---"] * len(table.columns))]
    for entry in entries:
        if not isinstance(entry, dict):
            raise RenderError(
                f"a {table.key} entry is not a table", subject=table.source
            )
        lines.append(row([cell(entry.get(field)) for field in table.fields]))
    return lines


def spliced(text: str, marker: str, table: list[str]) -> str:
    """Put a rendered table between a document's markers.

    Returns:
        The document, every line ending in a newline.

    """
    begin = f"<!-- tracks:{marker}:begin -->"
    end = f"<!-- tracks:{marker}:end -->"
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()
    out: list[str] = []
    skip = False  # pragma: no mutate -- only `not skip` reads it, and None is as false
    for line in lines:
        if line == begin:
            out.extend([line, "", *table])
            skip = True
            continue
        if line == end:
            out.append("")
            skip = False  # pragma: no mutate -- only `not skip` reads it, and None is as false
        if not skip:
            out.append(line)
    return "".join(f"{line}\n" for line in out)


def read(path: str) -> bytes:
    """Read one input's bytes.

    Returns:
        Its bytes.

    Raises:
        RenderError: it cannot be read.

    """
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise RenderError(str(error), subject=path) from error


def document(path: str) -> str:
    """Read one document the tables are rendered into.

    Returns:
        Its text.

    Raises:
        RenderError: it cannot be read, or it is not UTF-8.

    """
    try:
        return decoded.load_text(read(path))
    except decoded.UndecodableError as error:
        raise RenderError(str(error), subject=path) from error


def render() -> dict[str, str]:
    """Render every table into its document, in memory.

    Returns:
        Each document's path, to its rendered text.

    Raises:
        RenderError: a source is unreadable, not TOML, or misshapen.

    """
    data: dict[str, dict[str, object]] = {}
    for source in (LEVELS, REQUIREMENTS):
        try:
            data[source] = decoded.toml_file(Path(source))
        except (OSError, decoded.UndecodableError) as error:
            raise RenderError(str(error), subject=source) from error
    out: dict[str, str] = {}
    for table in TABLES:
        out[table.doc] = spliced(
            document(table.doc), table.marker, rows(table, data[table.source])
        )
    return out


def fix() -> int:
    """Render every table in place.

    Returns:
        0 on a skip, a render or a render that failed, said.

    """
    if not (tracked.has(LEVELS) and tracked.has(REQUIREMENTS)):
        return skipped("no track data")
    try:
        rendered = render()
    except RenderError as error:
        print(
            f"fix:tracks: the render failed, nothing written: {error.subject}: {error}"
        )
        return 0
    for doc, text in rendered.items():
        Path(doc).write_text(text)
    print("fix:tracks: four tables rendered")
    return 0


def lint() -> int:
    """Compare every document with its render, on the canon only.

    Returns:
        0 on a skip or no drift.

    Raises:
        findings.RefusedError: an input is missing, the render failed,
            or a table drifted.

    """
    if not tracked.has(IDENTITY):
        return skipped(f"no tracked {IDENTITY}, not the canon")
    missing = "".join(f" {each}" for each in INPUTS if not tracked.has(each))
    if missing:
        raise findings.RefusedError(
            f"on the canon, and input(s) this render reads are missing:{missing}",
            ["a canon-only check reds on a missing input, never skips (#738)."],
        )
    try:
        rendered = render()
    except RenderError as error:
        raise findings.RefusedError(
            "the render itself failed — run fix:tracks for the error"
        ) from error
    diff = [
        line
        for doc, text in rendered.items()
        for line in difflib.unified_diff(
            document(doc).splitlines(keepends=True),
            text.splitlines(keepends=True),
            fromfile=doc,
            tofile=f"{doc} (rendered)",
        )
    ]
    # The diff, then the finding after it, when both streams are one.
    sys.stdout.writelines(diff)
    sys.stdout.flush()
    if diff:
        raise findings.RefusedError(
            "a rendered table drifted from slsa/*.toml — edit the",
            ["data and run fix:tracks; the table cells are render output (#349 S2)"],
        )
    print("lint:tracks: ok")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    half: str


def main(argv: list[str]) -> int:
    """Render the track tables, or check the rendered ones.

    Returns:
        The half's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt tracks",
        description="Render the four SLSA track tables, or check them",
    )
    parser.add_argument("half", choices=("fix", "lint"), metavar="{fix,lint}")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    return fix() if args.half == "fix" else lint()
