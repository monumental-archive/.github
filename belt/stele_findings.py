"""Run a stele assertion and record its findings (#1935).

A belt task that runs `stele assert <target>` used to show only stele's
human lines, so its findings never reached the red-check issue as
records (#1890). stele already holds each finding as data: its report,
`--json`, is its published contract (stele's docs/report-schema.md).
This is the one reader of it.

Usage:
  belt stele-findings assert <target> [<stele's arguments>...]

runs `stele assert <target> --json <arguments>`, stele's stderr passed
through, and decodes the one document stele writes to stdout. Each
entry of its `findings` goes through belt/findings.py: the subject is
the entry's, the message `<assertion>: <detail>` (the assertion alone
without a detail), the detail lines `expected: ...` and `actual: ...`
for those present. A verdict other than PASS with no findings is one
finding, the document's subject and the verdict. Then
`<task>: stele: <verdict>` goes to stdout.

The status is stele's own, the verdict alone. A run stele could not
judge raises (#2905), a refusal with status 1 and none of the report's
findings recorded (#1934): no stele on PATH (NO_STELE); a schema other
than SCHEMA (a consumer reading a schema it does not implement refuses,
as the report schema requires; a stele pin whose report moves turns
these tasks red until this moves with it); and output that is not one
JSON document, the message carrying stele's status. `excused`,
`staleExceptions` and `facts` do not move the verdict, so they are not
recorded.
"""

import argparse
import subprocess
from dataclasses import dataclass

from belt import decoded, findings

# stele's epoch, the one statement of it: the schema of every document
# the belt reads from stele, moved with the stele pin.
SCHEMA = 10
# The org's one policy document, by its path in the canon tree.
POLICY = "slsa/policy.json"
# The one verdict that is not a finding.
SOUND = frozenset({"PASS"})
# The one statement of it: every command that needs stele says this.
NO_STELE = "stele missing from the belt"


class NotAReportError(findings.RefusedError):
    """stele's output is not a report this reader implements."""


@dataclass(frozen=True)
class Found:
    """One of the report's findings, as the writer records it."""

    subject: str
    message: str
    detail: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    """What this reads of stele's report."""

    subject: str
    verdict: str
    findings: tuple[Found, ...]


def optional(entry: dict[str, object], key: str, where: str) -> str | None:
    """Read an entry's optional text field.

    Returns:
        The text, or None when the entry has no such field.

    """
    value = entry.get(key)
    return None if value is None else decoded.as_str(value, f"{where}: {key}")


def found(item: object, where: str) -> Found:
    """Read one entry of the report's `findings`.

    Returns:
        Its subject; `<assertion>: <detail>`, or the assertion alone;
        and `expected: ...` and `actual: ...` for those present.

    """
    entry = decoded.as_object(item, where)
    subject = decoded.as_str(entry.get("subject"), f"{where}: subject")
    assertion = decoded.as_str(entry.get("assertion"), f"{where}: assertion")
    said = optional(entry, "detail", where)
    detail: list[str] = []
    for key in ("expected", "actual"):
        value = optional(entry, key, where)
        if value is not None:
            detail.append(f"{key}: {value}")
    return Found(subject, f"{assertion}: {said}" if said else assertion, tuple(detail))


def decode(output: bytes) -> Report:
    """Decode stele's report, every finding in it read.

    Returns:
        The report's subject, verdict and findings.

    Raises:
        NotAReportError: the report is not of SCHEMA.

    """
    doc = decoded.as_object(decoded.load_json(output), "the report")
    schema = decoded.as_int(doc.get("schema"), "schema")
    if schema != SCHEMA:
        raise NotAReportError(
            f"the report is schema {schema}; this adapter reads schema {SCHEMA}"
        )
    listed = doc.get("findings")
    entries = [] if listed is None else decoded.as_array(listed, "findings")
    return Report(
        decoded.as_str(doc.get("subject"), "subject"),
        decoded.as_str(doc.get("verdict"), "verdict"),
        tuple(found(e, f"findings[{at}]") for at, e in enumerate(entries)),
    )


def read_report(output: bytes) -> Report:
    """Decode stele's report, every finding in it read before any is recorded.

    Returns:
        The report's subject, verdict and findings.

    Raises:
        NotAReportError: the output is not one JSON document of SCHEMA.

    """
    try:
        return decode(output)
    except decoded.UndecodableError as err:
        raise NotAReportError(f"the output is not stele's report: {err}") from err


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str
    target: str
    rest: list[str]


def main(argv: list[str]) -> int:
    """Run stele's assertion and record what it found.

    Returns:
        stele's exit status; argparse's 2 when the arguments name no
        assertion.

    Raises:
        findings.RefusedError: there is no stele on PATH, or its output is
            not a report of SCHEMA.

    """
    task = findings.task_name()
    parser = argparse.ArgumentParser(
        prog="belt stele-findings", description="Run a stele assertion as findings"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    asserting = modes.add_parser("assert", help="run stele assert TARGET")
    asserting.add_argument("target", metavar="TARGET")
    asserting.add_argument(
        "rest", nargs="*", metavar="ARGUMENT", help="after --: stele's own arguments"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    target, rest = args.target, args.rest
    named = f"stele assert {target}"
    try:
        ran = subprocess.run(
            ["stele", "assert", target, "--json", *rest], stdout=subprocess.PIPE
        )
    except FileNotFoundError as err:
        raise findings.RefusedError(NO_STELE, subject=named) from err
    try:
        report = read_report(ran.stdout)
    except NotAReportError as err:
        raise findings.RefusedError(f"{named} exited {ran.returncode}: {err}") from err
    for each in report.findings:
        findings.finding(each.subject, each.message, each.detail)
    if report.verdict not in SOUND and not report.findings:
        findings.finding(report.subject, report.verdict)
    print(f"{task}: stele: {report.verdict}", flush=True)
    return ran.returncode
