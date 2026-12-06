"""Judge one leg of the signer-identity watch (#1339).

Each leg of rekor-monitor.yml runs `stele assert signer-certificates`
once, files the report's findings (certificate_issues.py) and saves the checkpoint
only when they are filed. This says whether the leg is green, from
stele's exit status, its report and whether the checkpoint was saved.
A leg is red only for its own failure (#1967): whether the run gained
on the log is judged once, after the last leg (gain.py), and reported
there, never once per leg.

  0, saved      judged to the head: green.
  1, saved      a certificate did not reconcile (each has its issue): red.
  4, saved      a range is outstanding: green whether or not the leg
                judged anything, stele's `stopped` fact printed either
                way. A finding in the report is red whatever the exit
                code: a certificate that does not reconcile is what this
                watch exists to raise.
  anything else red: stele did not finish, exited otherwise, the
                checkpoint was not saved (no report was written, or a
                finding could not be filed), or the report could not be
                read here (its findings cannot be counted).

Usage:
  belt verdict --exit-code N --report FILE --saved true|false

Stdlib only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, findings

TARGET = "assert signer-certificates"
EXIT_RED = 1
SAVED = ("true", "false")
KILLED = (
    "stele did not finish: no exit status was recorded"
    " (a step before it failed, or the leg was cancelled or timed out)"
)


class Args(argparse.Namespace):
    """The command line, typed."""

    exit_code: str
    report: Path
    saved: str


@dataclass(frozen=True)
class Report:
    """What this tool reads of stele's report."""

    facts: dict[str, str]
    findings: int


NO_REPORT = "stele wrote no report"
UNREADABLE = "the report could not be read"


def read_report(path: Path) -> Report | str:
    """Read stele's report file.

    Returns:
        Its facts and finding count, or why it could not be read.

    """
    return report_of(path.read_bytes() if path.is_file() else b"")


def report_of(raw: bytes) -> Report | str:
    """Read stele's report from its file's bytes.

    Every way the file is not stele's report shape is one refusal: not
    strict JSON (nested past the parser's depth was a traceback until
    prop_verdict.py, #1557), or a field of the wrong kind.

    Returns:
        Its facts and finding count, or why it could not be read.

    """
    if not raw:
        return NO_REPORT
    try:
        doc = decoded.load_json(raw)
    except decoded.UndecodableError:
        return UNREADABLE
    if not decoded.is_object(doc):
        return UNREADABLE
    if doc.get("target") != TARGET:
        return f"the report is not stele's {TARGET} report"
    facts = read_facts(doc.get("facts"))
    findings = doc.get("findings")
    if findings is None:
        findings = []
    if facts is None or not decoded.is_array(findings):
        return UNREADABLE
    return Report(facts, len(findings))


def read_facts(value: object) -> dict[str, str] | None:
    """Read stele's facts: name and value, both strings.

    Returns:
        Each fact's value by its name; none when there are none; None
        when they are not a list of that shape.

    """
    if value is None:
        return {}
    if not decoded.is_array(value):
        return None
    facts: dict[str, str] = {}
    for item in value:
        match item:
            case {"name": str(name), "value": str(text)}:
                facts[name] = text
            case _:
                return None
    return facts


def judge(code: str, report: Report | str, *, saved: bool) -> tuple[bool, str]:
    """Decide the leg.

    Returns:
        Whether the leg is red, and why.

    """
    if not code.isdecimal():
        return True, KILLED
    if isinstance(report, str) or not saved:
        # Saved, yet unreadable here, is red too: its findings cannot be
        # counted, and a finding is red whatever the exit code. Facts that
        # were not stele's shape hid a finding, green on exit 0, until #1557.
        lost = report if isinstance(report, str) else "a finding could not be filed"
        state = (
            "its report could not be judged"
            if saved
            else "the checkpoint was not saved"
        )
        return True, f"stele exited {code} and {state}: {lost}"
    if report.findings:
        return True, (
            f"{report.findings} finding(s): a certificate did not reconcile;"
            " each has its issue"
        )
    if code == "0":
        return False, "judged to the head of the log"
    if code != "4":
        return True, f"stele exited {code}"
    return outstanding(report)


def outstanding(report: Report) -> tuple[bool, str]:
    """Decide a saved leg that ended with a range outstanding (exit 4).

    Returns:
        Green whether or not it judged anything (gain.py judges the
        run's gain once); stele's reason for stopping either way.

    """
    stopped = report.facts.get("stopped", "no reason given")
    if report.facts.get("judged", "none") == "none":
        return False, f"stele judged nothing ({stopped})"
    left = report.facts.get("outstanding", "unknown")
    return False, f"advanced; outstanding {left} ({stopped})"


def main(argv: list[str]) -> int:
    """Judge one leg.

    Returns:
        0 green, EXIT_RED red.

    """
    parser = argparse.ArgumentParser(
        prog="belt verdict", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--exit-code", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--saved", choices=SAVED, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    report = read_report(args.report)
    red, why = judge(args.exit_code, report, saved=args.saved == "true")
    if red:
        findings.finding("", why, annotate=True)
        return EXIT_RED
    print(f"verdict: green: {why}")
    return 0
