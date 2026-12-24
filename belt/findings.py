r"""The Python writer of findings (#1890).

mise/findings.sh is the shell writer; docs/findings.md is the rule both
serve. A finding is printed for the person reading the log, and
recorded for the report that reads the run (belt/standing_issue.py):
one JSON object on one line,

    {"v": 1, "task": …, "subject": …, "message": …, "detail": […]}

a `Record` at `VERSION`, which belt/finding_records.py reads back,
appended to the file the writer names (#1976): `ORG_FINDINGS` when it
is set and not empty; unset on a runner (`RUNNER_TEMP` and `GITHUB_JOB`
both set), `${RUNNER_TEMP}/findings/${GITHUB_JOB}-<16 lowercase
hex>.jsonl`, the hex drawn once per process on its first record. Empty,
or unset off a runner, nothing is recorded.

`finding(subject, message, detail)` prints to stderr `<task>: <subject>:
<message>` (or `<task>: <message>` with an empty subject), then each
detail line indented two spaces. With `annotate=True` the first line is
an error annotation instead, through belt/workflow_command.py. The
record is the same.

`task` is `MISE_TASK_NAME`, which a Python child of a mise task
inherits. Where mise named none, it is `GITHUB_JOB` when the running
script is a workflow step's own (a file directly under `RUNNER_TEMP`),
else the running script's file name.

A character UTF-8 cannot carry (a lone surrogate, as `os.fsdecode`
makes of a file name that is not UTF-8) is printed and recorded as its
backslash escape, `\udcff`: the line and the record are the same text,
and the append cannot fail on an encoding (#1984).

A record that cannot be appended is said in one more stderr line and
raises nothing: the finding was printed, and the report falls back to
the step's output.

Each finding is also counted, apart from the records file: `written()`
is how many this process has written, and the launcher's `ended` reads
it before and after each command, so a command that wrote a finding
never exits 0 (#2280, #2690). A message that is
not a defect, with nothing to fix, is printed, not a finding.

A failure carries its finding (#2675): the code that finds one raises
`RefusedError` holding its words, and they are written once, by its
`write`: the launcher's, or that of a caller that catches it and goes on.
Nothing relies on a finding having been written before a raise. The
task it is written under is the one named where it was raised (#2690).
Its `said` is the same lines as text, for a fixer that prints what its
lint will report (#2496, #2706); one formatter lays out both.

A check that judges the tree calls `finding` and goes on, or ends its
walk with its own status. `RefusedError` is for code that cannot go on:
an input not set, a tool missing or too old, a file or an answer it
cannot read.

Every belt module reaches it the one way, `from belt import findings`
(#2177).
"""

import json
import os
import random
import sys
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from belt import workflow_command

if TYPE_CHECKING:
    from collections.abc import Iterable

VERSION = 1


class Record(TypedDict):
    """One finding's record: its keys, every one of them required."""

    v: int
    task: str
    subject: str
    message: str
    detail: list[str]


# This process's suffix of the job's findings file, drawn on its first
# record: two processes of one job never share a file (#1976).
_drawn: list[str] = []

# How many findings this process has written, whether or not each was
# recorded: the launcher's red (#2280).
_count: list[int] = [0]


def written() -> int:
    """Count the findings this process has written.

    Returns:
        How many times `finding` has been called in this process.

    """
    return _count[0]


def task_name() -> str:
    """Name the task a finding belongs to.

    Returns:
        `MISE_TASK_NAME`; where mise named none, `GITHUB_JOB` when the
        running script is a workflow step's own (a file directly under
        `RUNNER_TEMP`, named by a guid, #1934); else the running
        script's file name.

    """
    named = os.environ.get("MISE_TASK_NAME")
    if named:
        return named
    script = Path(sys.argv[0])
    job = os.environ.get("GITHUB_JOB")
    temp = os.environ.get("RUNNER_TEMP")
    if job and temp and script.parent == Path(temp):
        return job
    return script.name


def record(task: str, subject: str, message: str, detail: Iterable[str]) -> str:
    """Encode one finding's record.

    Returns:
        The record: one JSON object, one line.

    """
    fields: Record = {
        "v": VERSION,
        "task": task,
        "subject": subject,
        "message": message,
        "detail": list(detail),
    }
    return json.dumps(
        fields,
        ensure_ascii=False,  # pragma: no mutate -- None is as false
    )


def _text(s: str) -> str:
    """Write each character UTF-8 cannot carry as its backslash escape.

    The text stderr prints (its error handler is `backslashreplace`),
    so the log line and the record are the same text (#1984).

    Returns:
        The text, every character encodable as UTF-8.

    """
    return s.encode(errors="backslashreplace").decode()


def _plain(text: str) -> str:
    """Write one line as a plain log line, as mise/workflow-command.sh's org_say.

    The runner reads a line whose first non-blank characters are `::`,
    and `##[` anywhere, as a command; CR and LF would begin a new line.
    So CR and LF are written as a backslash and `r` or `n`, a leading
    `::` gets a backslash before it, and `##[` gets one before its `[`.

    Returns:
        The line as it is printed.

    """
    text = text.replace("\r", "\\r").replace("\n", "\\n").replace("##[", "##\\[")
    body = text.lstrip()
    if body.startswith("::"):
        text = f"{text[: len(text) - len(body)]}\\{body}"
    return text


def _say(text: str) -> None:
    """Print one plain log line to stderr."""
    print(_plain(text), file=sys.stderr)


def records_file() -> Path | None:
    """Name the file this process's records are appended to (#1976).

    Returns:
        `ORG_FINDINGS` when it is set and not empty; unset on a runner,
        `<RUNNER_TEMP>/findings/<GITHUB_JOB>-<16 hex>.jsonl`, the hex
        drawn once per process; else None, and nothing is recorded.

    """
    named = os.environ.get("ORG_FINDINGS")
    if named is not None:
        return Path(named) if named else None
    temp = os.environ.get("RUNNER_TEMP")
    job = os.environ.get("GITHUB_JOB")
    if not (temp and job):
        return None
    if not _drawn:
        _drawn.append(f"{random.getrandbits(64):016x}")
    return Path(temp) / "findings" / f"{job}-{_drawn[0]}.jsonl"


def _append(task: str, line: str) -> None:
    """Append a record to the writer's file, saying on stderr when it cannot."""
    path = records_file()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as out:
            out.write(f"{line}\n")
    except OSError as err:
        _say(f"{task}: the finding was not recorded in {path}: {err}")


def leg(label: str) -> str:
    """Name what a caller's label adds to its task's name, as a subject.

    `audit:mutants: python` under `audit:mutants` is the python leg. A
    label that is the task's own name, or a helper's own name (`measured`),
    adds nothing: the finding begins with the task's name (#1934).

    Returns:
        The rest of the label after the task's name, or "".

    """
    task = task_name()
    head, colon, rest = label.partition(": ")
    return rest if colon and head == task else ""


class RefusedError(Exception):
    """A refusal carrying its finding, written by the launcher (#2675).

    `str()` is the message; `subject` is the file it concerns, empty
    when there is none; `detail` its lines; `status` the exit status;
    `annotate` writes its first line as an error annotation. `task` is
    `task_name()` where it is raised, and the finding is written under
    it, wherever it is written (#2690).
    """

    def __init__(
        self,
        message: str,
        detail: Iterable[str] = (),
        *,
        subject: str = "",
        status: int = 1,
        annotate: bool = False,
    ) -> None:
        """Keep the finding's words and the status it ends with."""
        super().__init__(message)
        self.subject = subject
        self.detail = tuple(detail)
        self.status = status
        self.annotate = annotate
        self.task = task_name()

    def said(self) -> str:
        """Say the finding it carries as the writer prints it, recording nothing.

        For a fixer, which ends 0 and prints what its lint will report
        (#2496). An annotated head is said plain.

        Returns:
            The head line, then each detail line indented two spaces.

        """
        laid = _lines(*_escaped(self.task, self.subject, str(self), self.detail))
        return "\n".join(_plain(line) for line in laid)

    def write(self) -> None:
        """Write the finding it carries: the launcher's, or a catcher's that goes on."""
        _write(self.task, self.subject, str(self), self.detail, annotate=self.annotate)


def finding(
    subject: str,
    message: str,
    detail: Iterable[str] = (),
    *,
    annotate: bool = False,
) -> None:
    """Print one finding, record it, and count it."""
    _write(task_name(), subject, message, detail, annotate=annotate)


def _write(
    task: str,
    subject: str,
    message: str,
    detail: Iterable[str],
    *,
    annotate: bool,
) -> None:
    """Print one finding under `task`, record it, and count it."""
    _count[0] += 1
    task, subject, message, lines = _escaped(task, subject, message, detail)
    head, *indented = _lines(task, subject, message, lines)
    if annotate:
        workflow_command.error(head, stream=sys.stderr)
    else:
        _say(head)
    for line in indented:
        _say(line)
    _append(task, record(task, subject, message, lines))


def _escaped(
    task: str, subject: str, message: str, detail: Iterable[str]
) -> tuple[str, str, str, list[str]]:
    """Write each character UTF-8 cannot carry, in every field, as its escape.

    Returns:
        The task, subject, message and detail lines, escaped.

    """
    return _text(task), _text(subject), _text(message), [_text(d) for d in detail]


def _lines(task: str, subject: str, message: str, detail: list[str]) -> list[str]:
    """Lay out one finding: the one formatter of a finding's lines.

    Returns:
        `<task>: <subject>: <message>` (or `<task>: <message>` with an
        empty subject), then each detail line indented two spaces.

    """
    head = f"{task}: {subject}: {message}" if subject else f"{task}: {message}"
    return [head, *(f"  {line}" for line in detail)]
