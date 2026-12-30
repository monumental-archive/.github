r"""Gather every gate row's measurement into one run directory (#2160).

    belt coverage-merge <rows-dir> <run-dir>

A split test leg measures each task, and each shard of a task, on a
runner of its own: every row keeps its run directory (`measured` wrote
into it, ORG_COVERAGE_RUN) as an artifact that holds it as
`coverage-run-<index>/`, and the gate's coverage job merges every one
flat into <rows-dir>, so each row is a directory of its own there for
one row or many (#2178). This
makes of them the one run directory coverage:check reads, so the floor
is judged once, over the data every row kept, as if one runner had run
the whole suite:

    python      every row's `python/.coverage*` data file, side by side
                (`parallel = true`; `coverage combine` reads them all),
                and the rows' one rc file. Every row measures at the
                same paths, so the rc files are the same file.
    go          every row's `go/` counter and meta files, side by side:
                `go tool covdata` merges them.
    typescript  every row's `typescript/<task>/lcov.info`, one
                directory per vitest task (#2407), merged task by task,
                line by line and branch by branch (a hit on any row is
                a hit), into the same `typescript/<task>/` with the
                summary computed from the merge as istanbul computes
                its own percentages: the shape one runner's run leaves,
                which coverage:check reads into one figure.
    rust        every row's `rust-lcov.info` (each row renders its own
                with `cargo llvm-cov report`, rust-export, because its
                profiles need its own binaries), merged the same way into
                `rust-lcov.info`, which the rust leg reads in place of a
                report of profiles. Each report names a file by its path
                from the workspace root, the same on every platform
                (coverage_run.py's switch, #3372): a checkout's own path
                differs by platform, and would make one file several.
                So would Windows' `\` in that path, which is read as `/`
                (#3303).
    plpgsql     every row's reports, side by side in one
                `plpgsql-coverage/` directory, one file per test
                database (#2163's shape, whose `totals` merges them):
                a row's own directory's files keep their names, and a
                row's single `plpgsql-coverage.json` goes in as
                `<row>.json`. Where one row wrote the single file and
                nothing else did, it is also kept as that file, for a
                reader of the single report; two such reports are never
                one file, so a reader of one reports nothing and the
                floor's record reds the leg that reported nothing.

A file that lands under a name already holding other bytes (other
than the merged ones) is red by name, saying what clashed: two rows,
one row twice, or a row and what the run directory already held.
Nothing is overwritten unseen.

stdlib only.
"""

import argparse
import filecmp
import json
import math
import re
import shutil
from pathlib import Path

from belt import decoded, findings, workflow_command

# Each vitest task's report in a row's run directory (#2407).
TS_REPORTS = "typescript/*/lcov.info"

# A total of lines, at most what a 64-bit counter prints.
COUNT = re.compile(r"\s*(\d{1,20})\s*")

# One source file's hits per line, and per branch (line, block, branch).
type Hits = tuple[dict[int, int], dict[tuple[int, str, str], int]]
type Lcov = dict[str, Hits]


def add_hits(hits: Hits, record: str, value: str) -> None:
    """Add one `DA` or `BRDA` record to its file's hits.

    A value that is not the record's is Python's own `ValueError`, or
    `OverflowError` for a count no integer is: `read_lcov` names both.
    """
    lines, branches = hits
    if record == "DA":
        line, count = value.split(",")[:2]
        lines[int(line)] = lines.get(int(line), 0) + int(float(count))
        return
    line, block, branch, taken = value.split(",")[:4]
    key = (int(line), block, branch)
    count_taken = 0 if taken == "-" else int(float(taken))
    branches[key] = branches.get(key, 0) + count_taken


def read_lcov(text: str) -> Lcov:
    r"""Read an lcov tracefile's line and branch records.

    A file is named with `/` whatever wrote the report: a Windows one
    writes `\`, and the same file on another platform is the same file.

    Returns:
        Per source file: hits per line, and hits per branch (line, block,
        branch); a branch never taken counts 0.

    Raises:
        decoded.UndecodableError: a line or branch record is not one, or a
            file's name ends in a carriage return, quoted: written again,
            that would be part of its line's end, and the name another
            file's.

    """
    out: Lcov = {}
    # The records of the file open, from its SF to its end_of_record.
    current: Hits | None = None
    for raw in decoded.lines(text):
        record, _, value = raw.partition(":")
        if record == "SF":
            if value.endswith("\r"):
                raise decoded.UndecodableError(f"{raw!r} is not an lcov SF record")
            current = out.setdefault(value.replace("\\", "/"), ({}, {}))
        elif current is None:
            continue
        elif record in {"DA", "BRDA"}:
            try:
                add_hits(current, record, value)
            except (ValueError, OverflowError) as err:
                raise decoded.UndecodableError(
                    f"{raw!r} is not an lcov {record} record"
                ) from err
        elif record == "end_of_record":
            current = None
    return out


def merge_lcov(into: Lcov, more: Lcov) -> None:
    """Add one tracefile's hits to another's: a hit on either is a hit."""
    for source, (lines, branches) in more.items():
        have_lines, have_branches = into.setdefault(source, ({}, {}))
        for number, hits in lines.items():
            have_lines[number] = have_lines.get(number, 0) + hits
        for key, hits in branches.items():
            have_branches[key] = have_branches.get(key, 0) + hits


def write_lcov(data: Lcov) -> str:
    """Write a tracefile, its LF/LH/BRF/BRH counted from its records.

    Returns:
        The tracefile's text.

    """
    out: list[str] = []
    for source in sorted(data):
        lines, branches = data[source]
        ordered = sorted(branches.items())
        out.extend([
            f"SF:{source}",
            *(f"BRDA:{ln},{block},{br},{hits}" for (ln, block, br), hits in ordered),
            f"BRF:{len(branches)}",
            f"BRH:{sum(1 for h in branches.values() if h)}",
            *(f"DA:{n},{lines[n]}" for n in sorted(lines)),
            f"LF:{len(lines)}",
            f"LH:{sum(1 for h in lines.values() if h)}",
            "end_of_record",
        ])
    return "".join(f"{line}\n" for line in out)


def lines_percent(report: Path) -> str:
    """Read the share of lines hit of those found, over every file of a report.

    The report's own totals, LH over LF: cargo-llvm-cov's json summary gives
    the same two counts (measured on a two-member workspace, 7/17 whole and
    5/11 with one member excluded).

    Returns:
        The percentage as `%.16g` prints it; "" for a report that is not
        there, or that found no line.

    Raises:
        decoded.UndecodableError: a total is no number, quoted; the subject
            is the report. Left out, its file's lines would be missing from
            one count and not the other.

    """
    try:
        text = decoded.text_file(report)
    except decoded.UnreadableError:
        return ""
    totals = {"LF": 0, "LH": 0}
    for line in decoded.lines(text):
        record, _, value = line.partition(":")
        if record not in totals:
            continue
        count = COUNT.fullmatch(value)
        if count is None:
            raise decoded.UndecodableError(
                f"{line!r} is not an lcov {record} record", subject=str(report)
            )
        totals[record] += int(count[1])
    found, hit = totals["LF"], totals["LH"]
    return f"{hit * 100 / found:.16g}" if found > 0 else ""


def percent(covered: int, total: int) -> float:
    """Compute a percentage as istanbul does: floored to two places.

    Returns:
        100 for an empty total, else covered/total floored at 0.01.

    """
    if total == 0:
        return 100.0
    return math.floor(10000 * covered / total) / 100


def summary(data: Lcov) -> dict[str, object]:
    """Total a merged tracefile as vitest's json-summary totals one.

    Returns:
        `{"total": {"lines": …, "branches": …}}` with counts and pct.

    """
    found = sum(len(lines) for lines, _ in data.values())
    hit = sum(1 for lines, _ in data.values() for h in lines.values() if h)
    branches = sum(len(b) for _, b in data.values())
    taken = sum(1 for _, b in data.values() for h in b.values() if h)
    return {
        "total": {
            "lines": {"total": found, "covered": hit, "pct": percent(hit, found)},
            "branches": {
                "total": branches,
                "covered": taken,
                "pct": percent(taken, branches),
            },
        }
    }


class Gathering:
    """The files placed so far, each by the row that wrote it, and the defects."""

    def __init__(self) -> None:
        """Start with nothing placed and nothing red."""
        self.red: list[str] = []
        self.wrote: dict[Path, str] = {}

    def place(self, source: Path, target: Path, row: str) -> None:
        """Copy one of `row`'s files in, unless its name holds other bytes."""
        if target.exists():
            if not filecmp.cmp(
                source,
                target,
                shallow=False,  # pragma: no mutate -- filecmp reads it only for its truth, and None is false
            ):
                self.red.append(f"{target.name}: {self.clash(target, row)}")
            return
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, target)
        self.wrote[target] = row

    def clash(self, target: Path, row: str) -> str:
        """Say what wrote `target` before `row`.

        Returns:
            The clash, in words.

        """
        if target not in self.wrote:
            return f"the run directory already held it, and row {row} wrote other bytes"
        if self.wrote[target] == row:
            return f"row {row} wrote it twice, with different contents"
        return f"rows {self.wrote[target]} and {row} wrote it with different contents"


def gather(row: Path, run: Path, gathering: Gathering) -> None:
    """Copy one row's side-by-side files in: the rc file, Python and Go data."""
    if (row / "coverage.rc").is_file():
        gathering.place(row / "coverage.rc", run / "coverage.rc", row.name)
    for sub in ("python", "go"):
        for file in (f for f in sorted((row / sub).glob("*")) if f.is_file()):
            gathering.place(file, run / sub / file.name, row.name)
    if (row / "rust").is_dir():
        (run / "rust").mkdir(exist_ok=True)


def merged(rows: list[Path], report: str) -> Lcov | None:
    """Merge every row's tracefile at one path.

    Returns:
        The merged tracefile, or None when no row wrote one.

    """
    found = [row / report for row in rows if (row / report).is_file()]
    return merged_files(found) if found else None


def merged_files(paths: list[Path]) -> Lcov:
    """Merge tracefiles: a hit in any is a hit.

    Returns:
        The merged tracefile.

    Raises:
        decoded.UndecodableError: one is not a tracefile; the subject is
            the file.

    """
    data: Lcov = {}
    for path in paths:
        text = decoded.text_file(path)
        try:
            merge_lcov(data, read_lcov(text))
        except decoded.UndecodableError as err:
            raise decoded.UndecodableError(str(err), subject=str(path)) from err
    return data


def plpgsql(rows: list[Path], run: Path, gathering: Gathering) -> None:
    """Gather every row's PL/pgSQL reports into one directory."""
    singles = [row / "plpgsql-coverage.json" for row in rows]
    singles = [p for p in singles if p.is_file()]
    into = run / "plpgsql-coverage"
    for row in rows:
        mine = row / "plpgsql-coverage"
        for file in sorted(mine.iterdir()) if mine.is_dir() else []:
            if file.is_file():
                gathering.place(file, into / file.name, row.name)
    for single in singles:
        name = single.parent.name
        gathering.place(single, into / f"{name}.json", name)
    if len(singles) == 1 and not any(
        (row / "plpgsql-coverage").is_dir() for row in rows
    ):
        gathering.place(
            singles[0], run / "plpgsql-coverage.json", singles[0].parent.name
        )


def merge(rows: list[Path], run: Path) -> list[str]:
    """Gather the rows' run directories into one.

    Returns:
        One line per defect; empty when the run directory is whole.

    """
    gathering = Gathering()
    run.mkdir(parents=True, exist_ok=True)
    for row in rows:
        gather(row, run, gathering)
    tasks = sorted({p.parent.name for row in rows for p in row.glob(TS_REPORTS)})
    for task in tasks:
        reports = [row / "typescript" / task / "lcov.info" for row in rows]
        typescript = merged_files([path for path in reports if path.is_file()])
        into = run / "typescript" / task
        into.mkdir(parents=True, exist_ok=True)
        (into / "lcov.info").write_text(write_lcov(typescript))
        (into / "coverage-summary.json").write_text(
            json.dumps(summary(typescript), sort_keys=True)
        )
    rust = merged(rows, "rust-lcov.info")
    if rust is not None:
        (run / "rust").mkdir(exist_ok=True)
        (run / "rust-lcov.info").write_text(write_lcov(rust))
    plpgsql(rows, run, gathering)
    return gathering.red


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    rows: str
    run: str


def main(argv: list[str]) -> int:
    """Gather the rows.

    Returns:
        0, 1 after naming each defect, 2 for a malformed command line.

    """
    parser = argparse.ArgumentParser(
        prog="belt coverage-merge", description="Gather the rows"
    )
    parser.add_argument("rows", metavar="ROWS_DIR")
    parser.add_argument("run", metavar="RUN_DIR")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    rows_dir, run = Path(args.rows), Path(args.run)
    rows = (
        sorted(p for p in rows_dir.iterdir() if p.is_dir()) if rows_dir.is_dir() else []
    )
    red = merge(rows, run)
    for line in red:
        findings.finding("", line)
    if red:
        return 1
    workflow_command.say(f"coverage_merge: {len(rows)} row(s) gathered into {run}")
    return 0
