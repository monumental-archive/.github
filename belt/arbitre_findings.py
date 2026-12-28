"""Run arbitre's online rules and record each finding (#1955, #3538, #3569).

`audit:actions` holds what lint:actions cannot see in the files alone:
what arbitre's online rules ask GitHub of each action a workflow uses. A
person's lines would never reach the red-check issue as records (#1890),
so arbitre writes a SARIF 2.1.0 log to stdout, and this is the one reader
of it; belt/stele_findings.py is the shape it follows.

Usage:
  belt arbitre-findings

reads the files belt/arbitre.py names, and with none says it skipped;
asks arbitre which of its rules are online, so a rule a bump adds is run
with the rest; then runs arbitre once over all the files, on the delivered
config, with those rules alone, and decodes the one log. The offline
rules are the gate's. `--online=strict`, because a lookup GitHub did not
answer would otherwise leave its action unjudged and the run green. The
names go on one command line, never split: a split list is two reports.
Each result of each run goes through belt/findings.py: the subject is
the result's artifact URI, the message `<ruleId>: <the file's line at
region.startLine, trimmed>` (the owner's ruling on #1955), read here
from that file, the detail its `message.text` and
`line <region.startLine>`. The line is never in the subject or the
message, so an edit above a finding does not make it a new one. Then
`<task>: arbitre: <n> finding(s)` goes to stdout.

The exit status is arbitre's own when it judged every action. The
refusals exit 1, each by name, written as its own finding (#1934): no
GH_TOKEN, without which arbitre asks as nobody, 60 times an hour (#310
finding 3); no arbitre on PATH; a list of rules not of the shape read
here; output that is not a SARIF VERSION log of the shape read here; a
result whose line cannot be read (no such file, or fewer lines); and,
after the findings it has, a run arbitre could not finish, its own words
on stderr. An arbitre pin whose report moves turns
`audit:actions` red until this moves with it.
"""

import argparse
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import arbitre, decoded, findings
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Sequence

VERSION = "2.1.0"
CATALOGUE = ("arbitre", "--list-rules", "--format=json")


class NotAReportError(findings.RefusedError):
    """arbitre's output is not a report this reader implements."""


@dataclass(frozen=True)
class Found:
    """One SARIF result, as the writer records it."""

    subject: str
    message: str
    detail: tuple[str, ...]


def message(rule: str, line: str) -> str:
    """Write a result's message (the owner's ruling on #1955).

    arbitre's text carries what GitHub answered, a tag's commit or how
    many days old a release is, so it is no identity: a day would make an
    old finding new. The source line it points at is.

    Returns:
        `<ruleId>: <the line, trimmed>`.

    """
    return f"{rule}: {line.strip()}"


def source(uri: str, line: int, where: str) -> str:
    """Read the line a result points at, from the file its URI names.

    Returns:
        The line, as the file holds it.

    Raises:
        UndecodableError: no such file, or no such line in it.

    """
    try:
        lines = decoded.text_file(Path(uri)).splitlines()
    except (OSError, decoded.UndecodableError) as err:
        raise decoded.UndecodableError(f"{where}: {err}", subject=uri) from err
    if not 1 <= line <= len(lines):
        raise decoded.UndecodableError(f"{where}: {uri} has no line {line}")
    return lines[line - 1]


def found(item: object, where: str) -> Found:
    """Read one SARIF result.

    Returns:
        Its first location's artifact URI; `<ruleId>: <the line it
        points at>`; and its `message.text` and `line <startLine>`.

    Raises:
        UndecodableError: the result is not of the shape read here.

    """
    result = decoded.as_object(item, where)
    said = decoded.as_object(result.get("message"), f"{where}: message")
    text = decoded.as_str(said.get("text"), f"{where}: message.text")
    locations = decoded.as_array(result.get("locations"), f"{where}: locations")
    if not locations:
        raise decoded.UndecodableError(f"{where}: locations is empty")
    at = f"{where}: locations[0]"
    location = decoded.as_object(locations[0], at)
    physical = decoded.as_object(
        location.get("physicalLocation"), f"{at}: physicalLocation"
    )
    artifact = decoded.as_object(
        physical.get("artifactLocation"), f"{at}: artifactLocation"
    )
    uri = decoded.as_str(artifact.get("uri"), f"{at}: artifactLocation.uri")
    region = decoded.as_object(physical.get("region"), f"{at}: region")
    line = decoded.as_int(region.get("startLine"), f"{at}: region.startLine")
    rule = decoded.as_str(result.get("ruleId"), f"{where}: ruleId")
    return Found(uri, message(rule, source(uri, line, at)), (text, f"line {line}"))


def decode(output: bytes) -> tuple[Found, ...]:
    """Decode arbitre's SARIF log, every result in it read.

    Returns:
        Each result, in the log's order.

    Raises:
        NotAReportError: the log is not SARIF VERSION.

    """
    doc = decoded.as_object(decoded.load_json(output), "the report")
    version = decoded.as_str(doc.get("version"), "version")
    if version != VERSION:
        raise NotAReportError(
            f"the report is SARIF {version}; this adapter reads SARIF {VERSION}"
        )
    out: list[Found] = []
    for at, run in enumerate(decoded.as_array(doc.get("runs"), "runs")):
        where = f"runs[{at}]"
        listed = decoded.as_object(run, where).get("results")
        results = decoded.as_array(listed, f"{where}: results")
        out.extend(found(r, f"{where}.results[{n}]") for n, r in enumerate(results))
    return tuple(out)


def read_report(output: bytes) -> tuple[Found, ...]:
    """Decode arbitre's log, every result read before any is recorded.

    Returns:
        Each result, in the log's order.

    Raises:
        NotAReportError: the output is not one SARIF VERSION log of the
            shape read here.

    """
    try:
        return decode(output)
    except decoded.UndecodableError as err:
        raise NotAReportError(
            f"the output is not arbitre's report: {err}", subject=err.subject
        ) from err


def started(command: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    """Run arbitre to its end, its stderr passed through.

    Returns:
        Its status and stdout.

    Raises:
        findings.RefusedError: arbitre is not on PATH.

    """
    try:
        return subprocess.run(
            command, stdout=subprocess.PIPE, env=arbitre.environment()
        )
    except FileNotFoundError as err:
        raise findings.RefusedError("arbitre is not on PATH") from err


def online_rules(catalogue: bytes) -> list[str]:
    """Read the rules arbitre marks online from its own list of rules.

    A list of another shape ends in the reader's UndecodableError, naming
    the place that is not.

    Returns:
        Their IDs, in the list's order.

    """
    listed = decoded.as_array(decoded.load_json(catalogue), "arbitre's rules")
    out: list[str] = []
    for at, item in enumerate(listed):
        where = f"arbitre's rules[{at}]"
        rule = decoded.as_object(item, where)
        if decoded.as_bool(rule.get("online"), f"{where}: online"):
            out.append(decoded.as_str(rule.get("id"), f"{where}: id"))
    return out


def online(rules: list[str]) -> list[str]:
    """Write the command that asks GitHub: these rules, SARIF out, nothing fixed.

    Returns:
        The command, to be followed by the files.

    """
    return [
        *arbitre.COMMAND,
        "--online=strict",
        "--online-token-env=GH_TOKEN",
        f"--select={','.join(rules)}",
        "--format=sarif",
    ]


def recorded(command: list[str]) -> int:
    """Run an arbitre command that writes SARIF, and record each result.

    Returns:
        arbitre's exit status, 0 or `arbitre.REPORTED`.

    Raises:
        findings.RefusedError: arbitre is not on PATH, its output is not
            a SARIF VERSION log of the shape read here, or it could not
            finish.

    """
    task = findings.task_name()
    try:
        ran = subprocess.run(command, stdout=subprocess.PIPE)
    except FileNotFoundError as err:
        raise findings.RefusedError("arbitre is not on PATH") from err
    try:
        report = read_report(ran.stdout)
    except NotAReportError as err:
        raise findings.RefusedError(
            f"arbitre exited {ran.returncode}: {err}", subject=err.subject
        ) from err
    for each in report:
        findings.finding(each.subject, each.message, each.detail)
    print(f"{task}: arbitre: {len(report)} finding(s)")
    if ran.returncode not in {0, arbitre.REPORTED}:
        raise findings.RefusedError(
            f"arbitre exited {ran.returncode}: not every action was judged"
        )
    return ran.returncode


def main(argv: list[str]) -> int:
    """Run arbitre over the tracked files and record each result of its log.

    Returns:
        arbitre's exit status, as `recorded` gives it; 0 when there is no
        file.

    Raises:
        findings.RefusedError: GH_TOKEN is unset.

    """
    parser = argparse.ArgumentParser(
        prog="belt arbitre-findings",
        description="Run arbitre's online rules and record each result",
    )
    parser.parse_args(argv)
    files = arbitre.files()
    if isinstance(files, Skip):
        return skipped(files.why)
    if not os.environ.get("GH_TOKEN"):
        raise findings.RefusedError(
            "GH_TOKEN is unset — GitHub answers 60 requests an hour without one,",
            ["too few to judge every action; refusing to start"],
        )
    rules = online_rules(started(CATALOGUE).stdout)
    return recorded([*online(rules), *files])
