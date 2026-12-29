"""Run lychee and record each broken link (#1955).

`audit:links` used to show only lychee's human lines, so a dead link
never reached the red-check issue as a record (#1890). lychee already
holds each failure as data: its `--format json` report. This is the one
reader of it; belt/stele_findings.py is the shape it follows.

Usage:
  belt lychee-findings

reads the tracked markdown (belt/selections.py), skips clean, by name,
where there is none, and runs `lychee --format json --no-progress
--include-fragments --config <the delivered lychee.toml> <files>` once,
lychee's stderr passed through, and decodes the one document lychee
writes to stdout. Each
entry of its `error_map` goes through belt/findings.py: the subject is
the file the entry is about (the map's key), the message
`<url>: <status.text>`, the detail `line <span.line>`. The line is
never in the subject or the message, so an edit above a broken link
does not make it a new one. Then `<task>: lychee: <n> broken link(s)`
goes to stdout.

The exit status is lychee's own, always. A refusal is recorded as its own
finding and none of the report's (#1934): a lychee that cannot be started,
as every tool of the belt's that cannot (belt/tool_run.py), and output that
is not a report of the shape read here, with status 1 and lychee's in the
message. A lychee pin whose report moves
turns `audit:links` red until this moves with it. The other maps
(excluded, redirected, timed out) are not failures lychee's status
counts as broken links, so they are not recorded.
"""

import argparse
import subprocess
from dataclasses import dataclass

from belt import decoded, findings, selections, tool_run, workflow_command
from belt.skipped import Skip, skipped
from belt.tree import MISE

# lychee's arguments before the files: quiet, fragments checked, the
# delivered config.
OPTIONS = (
    "--no-progress",
    "--include-fragments",
    "--config",
    str(MISE / "lychee.toml"),
)


class NotAReportError(findings.RefusedError):
    """lychee's output is not a report this reader implements."""


@dataclass(frozen=True)
class Broken:
    """One entry of the report's `error_map`, as the writer records it."""

    subject: str
    message: str
    detail: tuple[str, ...]


def broken(subject: str, item: object, where: str) -> Broken:
    """Read one entry of a file's list in the report's `error_map`.

    Returns:
        The file; `<url>: <status.text>`; and `line <span.line>`.

    """
    entry = decoded.as_object(item, where)
    url = decoded.as_str(entry.get("url"), f"{where}: url")
    status = decoded.as_object(entry.get("status"), f"{where}: status")
    text = decoded.as_str(status.get("text"), f"{where}: status.text")
    span = decoded.as_object(entry.get("span"), f"{where}: span")
    line = decoded.as_int(span.get("line"), f"{where}: span.line")
    return Broken(subject, f"{url}: {text}", (f"line {line}",))


def decode(output: bytes) -> tuple[Broken, ...]:
    """Decode lychee's report, every entry of its `error_map` read.

    Returns:
        Each broken link, in the report's order.

    """
    doc = decoded.as_object(decoded.load_json(output), "the report")
    errors = decoded.as_object(doc.get("error_map"), "error_map")
    out: list[Broken] = []
    for subject, listed in errors.items():
        entries = decoded.as_array(listed, f"error_map[{subject}]")
        out.extend(
            broken(subject, e, f"error_map[{subject}][{at}]")
            for at, e in enumerate(entries)
        )
    return tuple(out)


def read_report(output: bytes) -> tuple[Broken, ...]:
    """Decode lychee's report, every entry read before any is recorded.

    Returns:
        Each broken link, in the report's order.

    Raises:
        NotAReportError: the output is not one report of the shape read
            here.

    """
    try:
        return decode(output)
    except decoded.UndecodableError as err:
        raise NotAReportError(f"the output is not lychee's report: {err}") from err


def markdown() -> list[str] | Skip:
    """List the tracked markdown files the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("markdown") or Skip("no markdown tracked")


def main(argv: list[str]) -> int:
    """Run lychee over the tracked markdown and record each link it found broken.

    Returns:
        0 on a skip; else lychee's exit status.

    Raises:
        findings.RefusedError: lychee's output is not a report of the
            shape read here. A lychee that cannot be started is
            `tool_run.unstarted`'s.

    """
    parser = argparse.ArgumentParser(
        prog="belt lychee-findings",
        description="Run lychee and record each link it found broken",
    )
    parser.parse_args(argv)
    task = findings.task_name()
    names = markdown()
    if isinstance(names, Skip):
        return skipped(names.why)
    try:
        ran = subprocess.run(
            ["lychee", "--format", "json", *OPTIONS, *names], stdout=subprocess.PIPE
        )
    except OSError as err:
        tool_run.unstarted(err, "lychee")
    try:
        report = read_report(ran.stdout)
    except NotAReportError as err:
        raise findings.RefusedError(f"lychee exited {ran.returncode}: {err}") from err
    for each in report:
        findings.finding(each.subject, each.message, each.detail)
    workflow_command.say(f"{task}: lychee: {len(report)} broken link(s)")
    return ran.returncode
