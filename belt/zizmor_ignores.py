"""Find the zizmor ignores that suppress nothing (#2370).

The org's rule is that a suppression must be able to go stale loudly
(#1857 for Rust, #2137 for biome). zizmor honours a `# zizmor:
ignore[<audit>]` comment without checking that it ignores anything:
measured on zizmor 1.33.1, a step that writes no environment file and
carries `# zizmor: ignore[github-env]` passes with no word about it. So
when an ignore's reason goes, the comment stays and hides the next real
finding of that audit on that line.

`lint:zizmor` is this command:

    belt zizmor-ignores

It reads the action files (belt/selections.py), and with none says it
skipped. It runs zizmor itself over them first, `--offline
--persona=auditor`, its output passed through, in as many invocations
as the argument limit needs (belt/tool_run.py); a status zizmor ends
with that is not 0 is the command's, and the ignores are not judged.
Then it reads each file for `# zizmor: ignore[a,b]` comments, matched as
zizmor matches them (its pattern, its comma list), runs zizmor once
more over the same files with every ignore switched off and JSON out,
and reports each audit a comment names that has no finding of that
audit in that file with a location whose rows span the comment's line.
zizmor's exit status is not read: it is non-zero whenever anything is
found. A run that prints no report this reads (no JSON document, or
one not of zizmor's shape) is red with the reason, then zizmor's
stderr.

An ignore set in a zizmor configuration file has no line to be checked
against, and the canon delivers none, so a tracked one is refused by
name: every name zizmor discovers one by (`zizmor.yml`, `zizmor.yaml`,
and both under `.github/`, measured from the 1.33.1 binary).

Exit 0 clean; 1 on any finding; zizmor's own status when its run is
red; 2 when zizmor is not on PATH, before either run.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from belt import decoded, findings, selections, tool_run, typed_std
from belt.skipped import skipped
from belt.tracked import has

EXIT_RED = 1
EXIT_ERROR = 2
# zizmor's own pattern (IGNORE_EXPR in the 1.33.1 binary), searched
# on each line: the comment may close a line of YAML.
IGNORE = re.compile(r"# zizmor: ignore\[(.+)\](?:\s+.*)?$")
CONFIGS = (".github/zizmor.yml", ".github/zizmor.yaml", "zizmor.yml", "zizmor.yaml")
# The lint's own run: the tool's maximum that reads only the files.
LINT = ("zizmor", "--offline", "--persona=auditor")
# The run that reads the findings, every ignore off.
COMMAND = (
    "--offline",
    "--persona=auditor",
    "--no-progress",
    "--no-ignores",
    "--format=json",
)

# (path, 0-based row) -> the audits with a finding spanning that row.
Spans = dict[tuple[str, int], set[str]]


def ignores(text: str) -> list[tuple[int, str]]:
    """Find every audit an ignore comment names.

    Returns:
        (line from 1, audit) for each, in order.

    """
    found: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        named = IGNORE.search(line)
        if named:
            listed = typed_std.required(named, 1)
            audits = (audit.strip() for audit in listed.split(","))
            found.extend((number, audit) for audit in audits if audit)
    return found


def spans(report: object) -> Spans:
    """Index zizmor's findings by the rows their locations span.

    Returns:
        For each (path, row), the audits with a location over it.

    """
    covered: Spans = {}
    for entry in decoded.as_array(report, "report"):
        item = decoded.as_object(entry, "finding")
        ident = decoded.as_str(item.get("ident"), "ident")
        for place in decoded.as_array(item.get("locations"), "locations"):
            location = decoded.as_object(place, "location")
            symbolic = decoded.as_object(location.get("symbolic"), "symbolic")
            key = decoded.as_object(symbolic.get("key"), "key")
            local = key.get("Local")
            if local is None:
                continue
            path = decoded.as_str(
                decoded.as_object(local, "Local").get("verbatim_path"), "verbatim_path"
            )
            concrete = decoded.as_object(location.get("concrete"), "concrete")
            rows = decoded.as_object(concrete.get("location"), "concrete.location")
            start = decoded.as_object(rows.get("start_point"), "start_point")
            end = decoded.as_object(rows.get("end_point"), "end_point")
            first = decoded.as_int(start.get("row"), "start_point.row")
            last = decoded.as_int(end.get("row"), "end_point.row")
            for row in range(first, last + 1):
                covered.setdefault((path, row), set()).add(ident)
    return covered


def dead(files: list[str], covered: Spans) -> list[tuple[str, int, str]]:
    """Find every audit an ignore names that no finding of it spans.

    Returns:
        (path, line from 1, audit) for each, file by file in order.

    """
    found: list[tuple[str, int, str]] = []
    for name in files:
        text = decoded.load_text(Path(name).read_bytes())
        for line, audit in ignores(text):
            if audit not in covered.get((name, line - 1), set()):
                found.append((name, line, audit))
    return found


def configs() -> list[str]:
    """Name every zizmor configuration file git tracks.

    Returns:
        Each tracked name zizmor would discover one by.

    """
    return [name for name in CONFIGS if has(name)]


def report(files: list[str]) -> Spans:
    """Run zizmor over the files with every ignore switched off.

    Returns:
        Its findings indexed by the rows they span.

    Raises:
        findings.RefusedError: what it printed is no report; the
            refusal carries zizmor's status and its stderr.

    """
    done = subprocess.run(["zizmor", *COMMAND, *files], capture_output=True)
    try:
        return spans(decoded.load_json(done.stdout))
    except decoded.UndecodableError as refused:
        raise findings.RefusedError(
            f"zizmor printed no report (exit {done.returncode}): {refused}",
            done.stderr.decode().splitlines(),
            status=EXIT_RED,
        ) from refused


def main(argv: list[str]) -> int:
    """Run zizmor, then report every ignore that suppresses nothing.

    Returns:
        0 clean, or no action file; EXIT_RED on any finding; zizmor's
        status when its run is red.

    Raises:
        findings.RefusedError: zizmor is not on PATH (EXIT_ERROR), or
            printed no report.

    """
    parser = argparse.ArgumentParser(
        prog="belt zizmor-ignores",
        description="Run zizmor, then report every ignore that suppresses nothing",
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    if shutil.which("zizmor") is None:
        raise findings.RefusedError("zizmor is not on PATH", status=EXIT_ERROR)
    linted = tool_run.over(list(LINT), files)
    if linted:
        return linted
    refused = configs()
    for name in refused:
        findings.finding(
            name,
            "a zizmor configuration file — an ignore there has no line to be"
            " checked against; write `# zizmor: ignore[<audit>]` on the line",
        )
    unused = dead(files, report(files))
    for name, line, audit in unused:
        findings.finding(
            f"{name}:{line}",
            f"`# zizmor: ignore[{audit}]` suppresses nothing — delete it",
        )
    return EXIT_RED if refused or unused else 0
