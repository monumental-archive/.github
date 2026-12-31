r"""Keep exactly one standing issue, and report a scheduled run (#1887).

Two halves. The first is the one implementation of "keep exactly one
issue", proved by the signer-identity watch (#1353) and moved here so
there is no second copy: one listing of every open issue, with its
title and labels, matched by exact title (never a search's ranking);
open the issue or replace its body in place, close it with one
comment. A listing that fails raises by name,
and the caller files nothing.

Every issue the belt opens is opened by `file_issue` (#3563): it refuses
one with no label, and opens none where an open issue has the title. A
scheduled check whose job is green when it finds something files its own
through it, labelled `red-check` too: a release a person has to remedy
(belt/release/security_release.py) and a certificate that did not
reconcile (belt/rekor_monitor/certificate_issues.py). Those issues are
theirs: the report below keeps the ones titled for a red job.

The second is the `report` job every scheduled workflow ends with. It
reads the run's own job list and keeps one issue per red job (#1966),
titled exactly `red: <job> (<workflow>)` and labelled `red-check`. A
job's name is its name in the list, a leading `<workflow> / ` dropped
(a reusable workflow's jobs are listed under their caller's job) and
one final ` (…)` dropped: jobs with the same name are one job's legs,
the form GitHub gives a matrix job by default. No job is named here;
the run's list is the only source.

  run not on the default branch   nothing changes; gh is never called.
  a leg failed, timed out or      a red job. No open issue with its
  ran out of time                 title: create it; one open: replace
                                  its body, keeping "Red since".
  every leg green or skipped      the job is green: its open issue
                                  labelled red-check is closed, naming
                                  the run.
  every leg skipped, in a run     neither: it may never have been asked.
  that went wrong                 Its issue is unchanged.
  a leg cancelled by a person,    neither: nothing was judged. Its open
  none red                        issue labelled red-check gains one
                                  `Cancelled since` line, naming the
                                  run; with none open, none is made.
  a leg cancelled by anything     neither: its issue is unchanged. The
  else, none red                  report's log names the leg, and what
                                  the forge wrote on it.
  otherwise (a leg not finished)  neither: its issue is unchanged.
  an open issue labelled          its job is not in the run (renamed
  red-check, `red: <x> (<wf>)`,   or removed): closed, saying so.
  and no job <x> in the list
  the same, in a run that went    neither: it may never have been asked.
  wrong, and a leg that did not   Its issue is unchanged.
  start could be hiding <x>

A run went wrong when a leg of any job in it is red or cancelled
(#3179). A job is `skipped` when its own `if:` says it does not apply,
and when a job it needs failed or was cancelled; the list does not tell
the two apart. Nor does it always give a job that never started the name
it has when it runs: a matrix job may keep its unexpanded template, and
a job that calls a reusable workflow is listed by its own name, with
none of the jobs inside. Those are the two ways a run hides a job
(#3297), each by a leg that was skipped, was cancelled or has not
finished: a name holding `${{` could be any job whose name begins with
the text before it, and any other name could hold any job whose name
begins with it and ` / `. A run that went wrong leaves the issue of a
job it could be hiding; a job it does not list and could not be hiding
was renamed or removed. In any other run every job that was needed ran:
a skip is the job's own `if:`, and a name not listed was renamed or
removed.

A run's end is read here, from the legs, and by no workflow's `if:`
(#3167). The step that runs this is `if: !cancelled()`, which stops it
only when the cancel lands while the report job runs: in a job that
starts after the cancel the condition is true, and this reads the
cancelled legs. The forge gives one conclusion, `cancelled`, to a leg a
person stopped, to one stopped at a time limit, its workflow's or the
forge's own, and to one whose run a newer one replaced. What tells them
apart is the annotation the forge writes on the leg, so each cancelled
leg's are read (#3180), which the job's `checks: read` allows. A leg
that says it exceeded its maximum execution time ran out of time, and is
red: its entry quotes that, and its log is not read. One that says who
cancelled the run was stopped by a person. Any other, and one with no
annotation, as a leg that never started has none, is neither. A read
that fails ends the report by the leg's name, and nothing is filed.

The job list is the run's latest attempt. The report job is itself
unfinished while it reads it, so one unfinished job is expected; more
than one means a job outside this workflow's `needs:` is still running
(a reusable workflow's report, with a sibling job in its caller), and a
later report in the same run has the last word: red jobs are still
kept, and nothing is closed. A run is counted once per issue, by its
URL, however many reports in it write the body.

Each red leg's entry carries its failing step's output, whole (#1925),
found from the runner's own markers: the step is the last `##[group]Run `
before the first `##[error]` line, its output runs from after that
group's first `##[endgroup]` (the command and its environment) to the
next `##[group]Run `, a `Post job cleanup.` line or the end of the log.
An `##[error]` line is kept without its marker; the runner's own
`Process completed with exit code <n>.` is dropped. The entry names the
step. Output over 200 lines or 12,000 characters shows its end, whole
lines, under a line counting the earlier lines not shown. A log with no
`##[error]` line, or none after a `##[group]Run ` line, shows its last
60 lines, at most 4,000 characters. Each line drops its timestamp and
its colour codes, and a byte that is not UTF-8 is its escape, `\xff`; a
NUL is U+FFFD in every field handed to gh. The log is the job-log
endpoint's own answer, read over HTTPS with GH_TOKEN and its redirect
followed, the token on an unredirected header so it never reaches the
blob host; no gh is in the log path (`gh run view --log` refuses while
the run, this job's own, is in progress, and `gh api` refuses a text
body carrying escapes). A log that cannot be read is named in its entry.
Legs with the same output, and findings of the same tasks, are listed
together over one excerpt. The excerpt is fenced so
no line in it can close the fence. The body stays under 60,000
characters: excerpts are dropped from the last one upwards, and the
body says so.

With `--findings DIR` the body is also written from the run's findings
(#1890, docs/findings.md): DIR holds one directory for each job that
recorded any, named for the job's id (#3178), and in it every `*.jsonl`,
one record per line as mise/findings.sh and belt/findings.py append them.
A line that is not a record is counted, and the body says how many and
lists each as `<id>/<file>:<line>: <reason>`, the reason its reader gave;
so is a file or a directory in DIR that is not a job's. `## Findings`
lists the findings this job's red legs wrote, and no other: a finding
whose leg is not red, or not in the job list, is in no issue. An earlier
attempt's findings are such, for a rerun gives a job a new id. The
section lists each task's findings, its name in order, those new in this
run apart from those still red: a finding is its task, subject and
message, and the body ends with a comment line carrying the first 16 hex
characters of the SHA-256 of each finding the body shows, which the next
run reads back. New means not listed in this issue's previous body: a finding the
limit cut is new when a later run first shows it. A red leg that
recorded a finding points at its findings by their tasks; any other says
"no finding was recorded". Its output is shown either way: a tool's own
report beside a finding is otherwise in no issue. Over the limit, step
outputs go first, then the reasons given for lines that are not records,
then detail blocks, then findings, each from the end of its list and said
with how many. Without the flag, or with no record and no unreadable line
in DIR, the body is as above.

Usage:
  belt standing-issue --workflow NAME --run-id ID --ref REF
                    [--default-branch BRANCH] [--findings DIR]

A workflow runs it through the canon action
.github/actions/standing-issue (#2224), never as a command line of its
own. The repository is GITHUB_REPOSITORY, the server GITHUB_SERVER_URL, the
API GITHUB_API_URL (https://api.github.com when unset).
Exit 0 when the issues were kept (or nothing was to change), 2 when no
repository was named or a read or write failed. Stdlib only, and `gh`
on PATH for every read but the logs.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import html
import json
import os
import re
import subprocess
import textwrap
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

from belt import (
    answers,
    decoded,
    finding_records,
    findings,
    inputs,
    pinned,
    typed_std,
    workflow_command,
)
from belt.colour import COLOUR

EXIT_ERROR = 2
LABEL = "red-check"

RED = frozenset({"failure", "timed_out"})
CANCELLED = "cancelled"
SKIPPED = "skipped"
GREEN = frozenset({"success", SKIPPED})
# How an expression opens in a name the forge never expanded.
TEMPLATE = "${{"
# How the forge's annotation on a cancelled leg opens, by what ended it.
OUT_OF_TIME = "The job has exceeded the maximum execution time"
BY_HAND = "The run was canceled by"
TAIL_LINES = 60
TAIL_CHARS = 4000
STEP_LINES = 200
STEP_CHARS = 12000
LOG_TIMEOUT = 60
BODY_LIMIT = 60000
ERROR_MARK = "##[error]"
STEP_MARK = "##[group]Run "
GROUP_END = "##[endgroup]"
CLEANUP = "Post job cleanup."

RED_SINCE = re.compile(r"^- Red since: (.+)$", re.MULTILINE)
LATEST = re.compile(r"^- Latest red run: (.+)$", re.MULTILINE)
# A longer run of digits is no count a report wrote, and is read as none.
RED_RUNS = re.compile(r"^- Red runs: (\d{1,9})$", re.MULTILINE)
# Where a cancelled run is said: under `Red runs`, over the last one said.
CANCELLED_SINCE = re.compile(
    r"^(- Red runs: \d+)(?:\n- Cancelled since: .+)?$", re.MULTILINE
)
TIMESTAMP = re.compile(r"^﻿?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?")
EXITED = re.compile(rf"^{re.escape(ERROR_MARK)}Process completed with exit code \d+\.$")
BACKTICKS = re.compile(r"`+")
# One final ` (…)` of a listed job name: a matrix leg's values (#1966).
LEG = re.compile(r" \([^()]*\)$")
# The last line of a body written from findings: each one's hash.
HASHES = re.compile(r"^<!-- findings: ([0-9a-f ]*) -->$", re.MULTILINE)
HASH_LENGTH = 16


class StandingIssueError(findings.RefusedError):
    """A read or write that could not complete; nothing more is filed.

    A kind of refusal (#2706): `read_tail` tells it apart, a log it
    could not read named in the body, and `main` ends on it.
    """


class UnansweredError(StandingIssueError):
    """gh exited non-zero. `words` is what it wrote of why."""

    def __init__(self, verb: str, code: int, words: str) -> None:
        """Say which command failed, how it ended and why."""
        super().__init__(f"gh {verb} failed (exit {code}): {words}")
        self.words = words


@dataclass(frozen=True)
class Issue:
    """An issue, as the forge lists it."""

    number: int
    body: str
    title: str = ""
    labels: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Job:
    """One job of the run, as the run's job list gives it.

    `annotations` is what the forge wrote on a leg the list says was
    cancelled, each message on one line; none is read for any other.
    """

    id: int
    name: str
    status: str
    conclusion: str | None
    url: str
    annotations: tuple[str, ...]


@dataclass(frozen=True)
class Excerpt:
    """What a red leg's entry shows of its log.

    `step` names the failing step; None when the log marks none, and
    the text is then the log's last lines.
    """

    text: str
    step: str | None = None


@dataclass(frozen=True)
class RanOut:
    """What a leg that ran out of time shows: the forge's own message."""

    message: str


@dataclass(frozen=True)
class Unread:
    """What a red leg shows when its log could not be read: why."""

    reason: str


Shown = Excerpt | RanOut | Unread


@dataclass(frozen=True)
class Entry:
    """A red leg as the issue shows it: its name and link, and what it shows."""

    job: Job
    shown: Shown


class Args(argparse.Namespace):
    """The command line, typed."""

    workflow: str
    run_id: str
    ref: str
    default_branch: str | None
    findings: str | None


def gh(*args: str, stdin: str = "") -> bytes:
    """Run gh, `stdin` on its standard input, and return its output.

    An issue's body goes that way (`--body-file -`): Linux holds one
    argument to 128 KiB, which a body of BODY_LIMIT characters can pass.

    Returns:
        gh's standard output, as it came.

    Raises:
        UnansweredError: gh exited non-zero.

    """
    proc = subprocess.run(
        [pinned.tool("gh"), *map(decoded.markdown_text, args)],
        input=decoded.markdown_text(stdin).encode(),
        capture_output=True,
    )
    if proc.returncode != 0:
        words = decoded.shown_text(proc.stderr).strip() or "no output"
        raise UnansweredError(" ".join(args[:2]), proc.returncode, words)
    return proc.stdout


def every_open(repo: str) -> list[Issue]:
    """List every open issue, with its title and labels.

    Returns:
        Each open issue the forge lists.

    Raises:
        StandingIssueError: the listing could not be read, or is not a
            list of issues.

    """
    out = gh(
        "issue",
        "list",
        "--repo",
        repo,
        "--state",
        "open",
        "--limit",
        "1000",
        "--json",
        "number,title,body,labels",
    )
    try:
        return [
            labelled(item, at)
            for at, item in enumerate(
                decoded.as_array(decoded.load_json(out), "the answer")
            )
        ]
    except decoded.UndecodableError as err:
        raise StandingIssueError(
            f"gh issue list answered something that is not a list of issues: {err}"
        ) from err


def labelled(item: object, at: int) -> Issue:
    """Decode one listed issue with its title and labels.

    Returns:
        The issue; a body the forge left empty is "", and one a browser
        saved with CRLF line ends reads as the report wrote it.

    """
    issue = decoded.as_object(item, f"issue {at}")
    number = decoded.as_int(issue.get("number"), f"issue {at}: number")
    title = decoded.as_str(issue.get("title"), f"issue {at}: title")
    text = issue.get("body")
    text = "" if text is None else decoded.as_str(text, f"issue {at}: body")
    names = frozenset(
        decoded.as_str(
            decoded.as_object(label, f"issue {at}: label").get("name"),
            f"issue {at}: label name",
        )
        for label in decoded.as_array(issue.get("labels", []), f"issue {at}: labels")
    )
    return Issue(number, text.replace("\r\n", "\n"), title, names)


def file_issue(
    repo: str, title: str, body: str, labels: tuple[str, ...]
) -> Issue | None:
    """Open an issue, unless an open one has exactly its title.

    Returns:
        The open issue that has the title, as it was found, or None when
        there was none and this opened it.

    Raises:
        StandingIssueError: no label was given: an issue nothing lists is
            an issue nobody acts on.

    """
    if not labels:
        raise StandingIssueError(f"no label was given for the issue {title!r}")
    # As the forge holds it.
    title = decoded.markdown_text(title)
    found = one(every_open(repo), title)
    if found is None:
        flags = [arg for label in labels for arg in ("--label", label)]
        into = ("--repo", repo, "--title", title, "--body-file", "-")
        gh("issue", "create", *into, *flags, stdin=body)
    return found


def replace(repo: str, number: int, body: str) -> None:
    """Replace the standing issue's body in place."""
    gh("issue", "edit", str(number), "--repo", repo, "--body-file", "-", stdin=body)


def close(repo: str, number: int, comment: str) -> None:
    """Close the standing issue with one comment."""
    gh("issue", "close", str(number), "--repo", repo, "--comment", comment)


def one(listed: list[Issue], title: str) -> Issue | None:
    """Take the one listed issue with exactly this title, if there is one.

    Returns:
        The issue, or None when none is open.

    Raises:
        StandingIssueError: more than one is open; which to keep is a
            person's call, and a third is never filed.

    """
    found = [issue for issue in listed if issue.title == title]
    if len(found) > 1:
        numbers = ", ".join(f"#{i.number}" for i in found)
        raise StandingIssueError(
            f"{len(found)} open issues are titled exactly {title!r} ({numbers}):"
            " close all but one"
        )
    return found[0] if found else None


def annotation(line: bytes, at: int) -> str:
    """Decode the message of one annotation.

    Returns:
        The message, on one line.

    """
    item = decoded.as_object(decoded.load_json(line), f"annotation {at}")
    message = decoded.as_str(item.get("message"), f"annotation {at}: message")
    return " ".join(message.split())


def written_on(repo: str, number: int, name: str) -> tuple[str, ...]:
    """Read what the forge wrote on a job: its id is its check run's.

    Returns:
        Each annotation's message, in the forge's order.

    Raises:
        StandingIssueError: the read was refused, failed or is not a list
            of annotations: what ended the job is not known.

    """
    unread = f"cannot read the annotations of {name}"
    try:
        out = gh(
            "api",
            "--paginate",
            "--jq",
            ".[]",
            f"repos/{repo}/check-runs/{number}/annotations?per_page=100",
        )
        return tuple(annotation(line, at) for at, line in enumerate(decoded.lines(out)))
    except UnansweredError as err:
        raise StandingIssueError(f"{unread}: {err.words}") from err
    except decoded.UndecodableError as err:
        raise StandingIssueError(f"{unread}: {err}") from err


def listed_job(repo: str, line: bytes, at: int) -> Job:
    """Decode one line of the run's job list, and read why a leg was cancelled.

    Returns:
        The job; one that has not ended has no conclusion.

    """
    item = decoded.as_object(decoded.load_json(line), f"job {at}")
    number = decoded.as_int(item.get("id"), f"job {at}: id")
    # As the forge will hold it in the title of the job's issue.
    name = decoded.markdown_text(decoded.as_str(item.get("name"), f"job {at}: name"))
    conclusion = item.get("conclusion")
    return Job(
        id=number,
        name=name,
        status=decoded.as_str(item.get("status"), f"job {at}: status"),
        conclusion=None
        if conclusion is None
        else decoded.as_str(conclusion, f"job {at}: conclusion"),
        url=decoded.as_str(item.get("html_url"), f"job {at}: html_url"),
        annotations=written_on(repo, number, name) if conclusion == CANCELLED else (),
    )


def jobs(repo: str, run_id: str) -> list[Job]:
    """Read the run's job list, its latest attempt.

    Returns:
        Every job, matrix legs and a reusable workflow's jobs included,
        a cancelled one with its annotations.

    Raises:
        StandingIssueError: the list could not be read or decoded.

    """
    out = gh(
        "api",
        "--paginate",
        "--jq",
        ".jobs[]",
        f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100",
    )
    try:
        return [
            listed_job(repo, line, at)
            for at, line in enumerate(decoded.lines(out))
            if line.strip()
        ]
    except decoded.UndecodableError as err:
        raise StandingIssueError(
            f"the run's job list is not a list of jobs: {err}"
        ) from err


def cleaned(line: str) -> str:
    """Read one log line down to what the step wrote.

    Returns:
        The line without its timestamp and colour codes.

    """
    return COLOUR.sub("", TIMESTAMP.sub("", line))


def last_lines(lines: list[str]) -> Excerpt:
    """Keep a log's last lines, when it marks no failing step.

    Returns:
        The last TAIL_LINES lines, at most TAIL_CHARS characters, whole
        lines kept.

    """
    text = "\n".join(lines[-TAIL_LINES:])
    if len(text) > TAIL_CHARS:
        text = text[-TAIL_CHARS:]
        # find answers -1 with no line break: the whole text is kept.
        text = text[text.find("\n") + 1 :]
    return Excerpt(text)


def step_output(lines: list[str]) -> list[str]:
    """Read a failing step's output as the step wrote it.

    Returns:
        Each line, an error line without its marker, the runner's own
        exit line dropped.

    """
    return [line.removeprefix(ERROR_MARK) for line in lines if not EXITED.match(line)]


def ending(lines: list[str]) -> str:
    """Keep a step's output whole, or its end under a count of the rest.

    Returns:
        Every line when within STEP_LINES lines and STEP_CHARS
        characters; else the last whole lines within both, under a line
        saying how many earlier lines are not shown.

    """
    kept: list[str] = []
    size = 0
    for line in reversed(lines):
        grown = size + len(line) + (1 if kept else 0)
        if len(kept) >= STEP_LINES or grown > STEP_CHARS:
            break
        kept.append(line)
        size = grown
    kept.reverse()
    hidden = len(lines) - len(kept)
    if not hidden:
        return "\n".join(kept)
    return "\n".join([f"({hidden} earlier lines not shown)", *kept])


def tail(log: str) -> Excerpt:
    """Cut a job's log to what the issue shows.

    Returns:
        The failing step's output and its name, found from the runner's
        markers; the log's last lines when it marks no failing step.

    """
    lines = [cleaned(line) for line in decoded.lines(log)]
    first = next(
        (at for at, line in enumerate(lines) if line.startswith(ERROR_MARK)), None
    )
    if first is None:
        return last_lines(lines)
    start = next(
        (at for at in reversed(range(first)) if lines[at].startswith(STEP_MARK)),
        None,
    )
    if start is None:
        return last_lines(lines)
    header_end = next(
        (at for at in range(start + 1, first) if lines[at].startswith(GROUP_END)),
        start,
    )
    stop = next(
        (
            at
            for at in range(first, len(lines))
            if lines[at].startswith(STEP_MARK) or lines[at] == CLEANUP
        ),
        None,
    )
    output = step_output(lines[header_end + 1 : stop])
    step = lines[start].removeprefix(STEP_MARK).strip()
    return Excerpt(ending(output), step)


def fenced(text: str) -> str:
    """Fence a log tail so no line in it can close the fence.

    Returns:
        The text in a backtick fence longer than any run inside it.

    """
    runs = (len(typed_std.required(run)) for run in BACKTICKS.finditer(text))
    fence = "`" * max([3, *(length + 1 for length in runs)])
    return f"{fence}text\n{text}\n{fence}"


def job_log(repo: str, job_id: int) -> str:
    """Read a job's log from the job-log endpoint, its redirect followed.

    Returns:
        The log text.

    Raises:
        StandingIssueError: no token, or the read failed.

    """
    token = os.environ.get("GH_TOKEN")
    api = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    path = f"repos/{repo}/actions/jobs/{job_id}/logs"
    if not token:
        raise StandingIssueError(f"GET {path}: GH_TOKEN is not set")
    try:
        request = answers.request(
            f"{api}/{path}",
            headers={
                "Accept": "application/vnd.github+json",  # pragma: no mutate -- urllib's add_header capitalises a header's name, so no request tells its case; the value is asserted by test_the_log_is_asked_of_the_api
                "X-GitHub-Api-Version": "2022-11-28",  # pragma: no mutate -- urllib's add_header capitalises a header's name, so no request tells its case; the value is asserted by test_the_log_is_asked_of_the_api
            },
        )
        # Unredirected: the token goes to the API, never to the blob host.
        request.add_unredirected_header(
            "Authorization",  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
            f"Bearer {token}",
        )
        answer = answers.answered(request, timeout=LOG_TIMEOUT)
    except answers.NotAResponseError as err:
        raise StandingIssueError(f"GET {path} failed: {err}") from err
    except answers.NoAnswerError as err:
        raise StandingIssueError(f"GET {path} failed: {err.reason}") from err
    if not answer.ok:
        raise StandingIssueError(f"GET {path} answered HTTP {answer.status}")
    return decoded.shown_text(answer.body)


def read_tail(repo: str, job: Job) -> Entry:
    """Fetch a red leg's log and cut its excerpt.

    Returns:
        The entry; a log that cannot be read is named, never fatal. One
        that ran out of time says so, and its log is not asked for.

    """
    late = out_of_time(job)
    if late is not None:
        return Entry(job, RanOut(late))
    try:
        log = job_log(repo, job.id)
    except StandingIssueError as err:
        return Entry(job, Unread(f"the log could not be read: {err}"))
    return Entry(job, tail(log))


def digest(found: finding_records.Finding) -> str:
    """Hash a finding's identity: its task, subject and message.

    Returns:
        The first HASH_LENGTH hex characters of its SHA-256.

    """
    fields: list[str] = [found.task, found.subject, found.message]
    identity = json.dumps(
        fields,
        ensure_ascii=False,  # pragma: no mutate -- None is as false
        separators=(
            ",",
            ":",  # pragma: no mutate -- a list has no key to separate
        ),
    )
    return hashlib.sha256(identity.encode()).hexdigest()[:HASH_LENGTH]


def seen_hashes(previous: Issue | None) -> frozenset[str]:
    """Read the hashes the previous body ended with.

    Returns:
        Each hash of its last findings line; none without a previous
        body or a findings line in it.

    """
    if previous is None:
        return frozenset()
    lines = [typed_std.required(line, 1) for line in HASHES.finditer(previous.body)]
    return frozenset(lines[-1].split() if lines else ())


@dataclass(frozen=True)
class Listed:
    """A finding as the body lists it: new in this run, or still red."""

    finding: finding_records.Finding
    new: bool


@dataclass(frozen=True)
class Listing:
    """A red job's findings in the order its body lists them.

    `tasks` gives, for each red leg's id, the tasks of the findings that
    leg wrote; `refused` is what the run's findings held that was not a
    record, each with its reason.
    """

    items: tuple[Listed, ...]
    tasks: dict[int, frozenset[str]]
    refused: tuple[str, ...]


def listing(
    recorded: finding_records.Findings | None,
    seen: frozenset[str],
    legs: frozenset[int],
) -> Listing | None:
    """Order the findings a red job's legs wrote.

    `legs` are the ids of the job's red legs. By task name, the new
    before those still red. A finding recorded twice (the same task,
    subject and message) is listed once.

    Returns:
        The listing, or None without findings files or with nothing in
        them, so the body is written without findings.

    """
    if recorded is None or not (recorded.records or recorded.refused):
        return None
    own = [found for found in recorded.records if found.leg in legs]
    unique: dict[str, finding_records.Finding] = {}
    for found in own:
        unique.setdefault(digest(found), found)
    items = [Listed(found, key not in seen) for key, found in unique.items()]
    items.sort(key=lambda i: (i.finding.task, not i.new))
    tasks = {leg: frozenset(f.task for f in own if f.leg == leg) for leg in legs}
    return Listing(tuple(items), tasks, recorded.refused)


def one_line(text: str) -> str:
    """Write a field of a record as one line of the body, HTML escaped.

    Returns:
        The text, each run of whitespace a space and `<`, `>`, `&` and
        quotes escaped, so it can open no comment, tag or line.

    """
    return html.escape(" ".join(text.split()))


def listed_finding(item: finding_records.Finding, *, detail: bool) -> str:
    """Write one finding as a list item, its detail collapsed under it.

    Returns:
        The item's lines.

    """
    said = one_line(item.message)
    line = f"- {one_line(item.subject)}: {said}" if item.subject else f"- {said}"
    if not (detail and item.detail):
        return f"{line}\n"
    block = f"<details><summary>detail</summary>\n\n{fenced('\n'.join(item.detail))}"
    # By default it leaves out what Python calls blank, a line of U+00A0 among
    # them: text to Markdown, which would end the item and its fence (#3789).
    inside = textwrap.indent(block, "  ", lambda each: each != "\n")
    return f"{line}\n\n{inside}\n\n  </details>\n"


def task_of(numbered: tuple[int, Listed]) -> str:
    """Key a numbered finding by its task.

    Returns:
        The task that recorded it.

    """
    return numbered[1].finding.task


def is_new(numbered: tuple[int, Listed]) -> bool:
    """Key a numbered finding by whether this run first showed it.

    Returns:
        True when the previous body did not list it.

    """
    return numbered[1].new


def findings_section(found: Listing, shown: int, details: int, reasons: int) -> str:
    """Write `## Findings`: each task's findings, new apart from still red.

    Returns:
        The section, listing the first `shown` findings, the first
        `details` of them with their detail, and under the count of
        lines that are not records the first `reasons` of their reasons.

    """
    counts = Counter(item.finding.task for item in found.items)
    parts = ["## Findings", ""]
    if found.refused:
        parts += [
            (
                f"{len(found.refused)} line(s) of the findings files were not a"
                " record and are not counted."
            ),
            "",
            *(f"- {one_line(reason)}" for reason in found.refused[:reasons]),
            "",
        ]
    if not found.items:
        parts += ["_This job's red legs recorded no finding._", ""]
    numbered = list(enumerate(found.items[:shown]))
    for task, of_task in groupby(numbered, key=task_of):
        parts += [f"### {one_line(task)} ({counts[task]})", ""]
        for new, group in groupby(of_task, key=is_new):
            parts += ["#### New in this run" if new else "#### Still red", ""]
            parts += [
                listed_finding(item.finding, detail=at < details) for at, item in group
            ]
    return "\n".join(parts)


@dataclass(frozen=True)
class Legs:
    """A red job's legs that show the same, listed together over it once.

    `tasks` are the tasks of the findings each of them wrote; None when
    the body is not written from findings.
    """

    legs: tuple[Job, ...]
    shown: Shown
    tasks: frozenset[str] | None


def grouped(entries: list[Entry], found: Listing | None) -> list[Legs]:
    """Gather red legs with the same output and findings of the same tasks.

    Returns:
        One group per output and tasks, in the order a leg first shows
        them.

    """
    groups: dict[tuple[Shown, frozenset[str] | None], list[Job]] = {}
    for item in entries:
        tasks = found.tasks[item.job.id] if found else None
        groups.setdefault((item.shown, tasks), []).append(item.job)
    return [Legs(tuple(legs), *shared) for shared, legs in groups.items()]


def legs_entry(group: Legs, *, drop: bool) -> str:
    """Write one group of red legs: each leg's link, then their excerpt.

    In a body written from findings, the legs point at their own by task,
    or say they recorded none; their output is shown either way. Legs
    that ran out of time have no output: the forge's message is quoted
    instead.

    Returns:
        The group's heading, links, pointer and collapsed output.

    """
    first = group.legs[0].name
    more = len(group.legs) - 1
    heading = f"### {first}"
    if more:
        heading += f" and {more} more leg{'s' if more != 1 else ''}"
    links = "\n".join(
        f"- [{leg.name}]({leg.url}): {leg.conclusion}" for leg in group.legs
    )
    head = f"{heading}\n\n{links}\n"
    if group.tasks:
        named = ", ".join(f"<code>{html.escape(t)}</code>" for t in sorted(group.tasks))
        whose = "Their" if more else "Its"
        head += f"\n{whose} findings are above, under {named}.\n"
    elif group.tasks is not None:
        head += "\n_No finding was recorded._\n"
    if isinstance(group.shown, RanOut):
        return f"{head}\nran out of time: {html.escape(group.shown.message)}\n"
    summary = "log tail"
    if drop:
        shown = f"_Log tail dropped: the body would pass {BODY_LIMIT:,} characters._"
    elif isinstance(group.shown, Unread):
        shown = f"_Log tail unknown: {group.shown.reason}_"
    elif group.shown.step is None:
        shown = fenced(group.shown.text or "(the log is empty)")
    else:
        summary = f"failing step: <code>{html.escape(group.shown.step)}</code>"
        shown = fenced(group.shown.text or "(the step printed nothing)")
    return f"{head}\n<details><summary>{summary}</summary>\n\n{shown}\n\n</details>\n"


@dataclass(frozen=True)
class Red:
    """What a red job's body says beside its legs.

    `legs` counts the job's legs in the run, red or not.
    """

    workflow: str
    job: str
    branch: str
    run_url: str
    since: str
    runs: int
    legs: int


@dataclass(frozen=True)
class Cut:
    """What a body leaves out to stay under BODY_LIMIT, each counted from the end."""

    tails: int = 0
    details: int = 0
    findings: int = 0
    reasons: int = 0


def compose(red: Red, entries: list[Entry], found: Listing | None, cut: Cut) -> str:
    """Write the body with what `cut` leaves out.

    Returns:
        The body.

    """
    groups = grouped(entries, found)
    keep = len(groups) - cut.tails
    parts = [legs_entry(g, drop=at >= keep) for at, g in enumerate(groups)]
    plural = "s" if red.legs != 1 else ""
    lines = [
        f"The job **{html.escape(red.job)}** of {red.workflow} on {red.branch} ended",
        f"its latest run with {len(entries)} of its {red.legs} leg{plural} red. Every",
        "red run replaces this body; the next run that finds this job green,",
        "renamed or removed closes this issue; a run that went wrong leaves it",
        "where this job may never have started.",
        "",
        f"- Latest red run: {red.run_url}",
        f"- Red since: {red.since}",
        f"- Red runs: {red.runs}",
        "",
    ]
    limit = f"the body would pass {BODY_LIMIT:,} characters."
    tails = sum(not isinstance(g.shown, RanOut) for g in groups[keep:])
    if tails:
        lines += [f"Log tails dropped for the last {tails} excerpt(s): {limit}", ""]
    if cut.details:
        lines += [f"Detail dropped for the last {cut.details} finding(s): {limit}", ""]
    if cut.findings:
        lines += [f"The last {cut.findings} finding(s) are not shown: {limit}", ""]
    if cut.reasons:
        lines += [
            (
                f"Reasons dropped for the last {cut.reasons} line(s) that are not"
                f" a record: {limit}"
            ),
            "",
        ]
    if found is None:
        return "\n".join([*lines, "## Red legs", "", *parts])
    shown = len(found.items) - cut.findings
    details = len(found.items) - cut.details
    hashes = " ".join(digest(i.finding) for i in found.items[:shown])
    return "\n".join([
        *lines,
        findings_section(found, shown, details, len(found.refused) - cut.reasons),
        "## Red legs",
        "",
        *parts,
        f"<!-- findings: {hashes} -->",
    ])


def least(fits: Callable[[int], bool], top: int) -> int:
    """Find the fewest left out, from 0 to `top`, that fits.

    `fits` holds from some count on: each one left out shortens the body.

    Returns:
        The least count below `top` that fits, else `top`.

    """
    return bisect.bisect_left(range(top), x=True, key=fits)


def body(
    red: Red,
    entries: list[Entry],
    recorded: finding_records.Findings | None = None,
    seen: frozenset[str] = frozenset(),
) -> str:
    """Write a red job's issue body, under BODY_LIMIT characters.

    `entries` are the job's red legs.

    Returns:
        The body; step outputs dropped from the last excerpt upwards,
        then the reasons given for lines that are not records, then
        detail blocks, then findings, each from the end of its list.

    """
    found = listing(recorded, seen, frozenset(e.job.id for e in entries))
    groups = len(grouped(entries, found))
    count = len(found.items) if found else 0
    refused = len(found.refused) if found else 0

    def text(cut: Cut) -> str:
        return compose(red, entries, found, cut)

    def fits(cut: Cut) -> bool:
        return len(text(cut)) < BODY_LIMIT

    # A dropped tail's line can be longer than a short tail, so the tails
    # are tried in order, never by halves.
    tails = next((n for n in range(groups) if fits(Cut(n))), groups)
    reasons = least(lambda n: fits(Cut(tails, reasons=n)), refused)
    details = least(lambda n: fits(Cut(tails, n, reasons=reasons)), count)
    dropped = least(lambda n: fits(Cut(tails, details, n, reasons)), count)
    return text(Cut(tails, details, dropped, reasons))


def field(line: re.Pattern[str], body: str) -> str | None:
    """Read one `- Name: value` line of an earlier body.

    Returns:
        The value, or None when the body has no such line.

    """
    match = line.search(body)
    return typed_std.required(match, 1) if match else None


def carried(previous: Issue | None, run_url: str) -> tuple[str, int]:
    """Carry "Red since" and the run count forward from the last body.

    Returns:
        Red since, and the count with this run counted once.

    """
    if previous is None:
        return run_url, 1
    since = field(RED_SINCE, previous.body) or "unknown: not in the previous body"
    counted = field(RED_RUNS, previous.body)
    runs = int(counted) if counted else 0
    if field(LATEST, previous.body) != run_url:
        runs += 1
    return since, max(runs, 1)


def job_name(listed: str, workflow: str) -> str:
    """Name the job a listed job is a leg of.

    Returns:
        The listed name without a leading `<workflow> / ` and without
        one final ` (…)`.

    """
    return LEG.sub("", listed.removeprefix(f"{workflow} / "))


def by_name(every: list[Job], workflow: str) -> dict[str, list[Job]]:
    """Gather the run's jobs into jobs and their legs.

    Returns:
        Each job's name and its legs, in the order the list gives them.

    """
    named: dict[str, list[Job]] = {}
    for item in every:
        named.setdefault(job_name(item.name, workflow), []).append(item)
    return named


def out_of_time(leg: Job) -> str | None:
    """Read whether a leg was stopped at a time limit, whoever set it.

    Returns:
        The forge's message saying so, or None when it wrote none.

    """
    return next((m for m in leg.annotations if m.startswith(OUT_OF_TIME)), None)


def is_stopped_by_hand(leg: Job) -> bool:
    """Say whether a person cancelled the run while the leg was in it.

    Returns:
        True when the forge's message says who.

    """
    return any(m.startswith(BY_HAND) for m in leg.annotations)


def is_red_leg(leg: Job) -> bool:
    """Say whether a leg failed, timed out or ran out of time.

    Returns:
        True when it did.

    """
    return leg.status == "completed" and (
        leg.conclusion in RED or out_of_time(leg) is not None
    )


def is_cut_short(legs: list[Job]) -> bool:
    """Say whether a person stopped a job with nothing judged red.

    Returns:
        True when a leg was stopped by hand and none is red.

    """
    return any(is_stopped_by_hand(leg) for leg in legs) and not any(
        is_red_leg(leg) for leg in legs
    )


def has_gone_wrong(every: list[Job]) -> bool:
    """Say whether a leg of any job in the run is red or cancelled.

    Returns:
        True when one is: a job that needs it may never have started.

    """
    return any(is_red_leg(leg) or leg.conclusion == CANCELLED for leg in every)


def judged_anything(legs: list[Job]) -> bool:
    """Say whether a job judged anything, by a leg that was not skipped.

    Returns:
        False when every leg was skipped.

    """
    return any(leg.conclusion != SKIPPED for leg in legs)


def is_green(legs: list[Job], *, went_wrong: bool) -> bool:
    """Say whether every leg of a job is success or skipped.

    `went_wrong` is whether the run did: a job it only skipped may never
    have been asked, and is not green.

    Returns:
        True when every leg is, and the job was asked.

    """
    return all(j.status == "completed" and j.conclusion in GREEN for j in legs) and (
        judged_anything(legs) or not went_wrong
    )


def did_not_start(leg: Job) -> bool:
    """Say whether a leg may never have started, so its name may hide others.

    Returns:
        True when it was skipped or cancelled, or has not finished.

    """
    return leg.status != "completed" or leg.conclusion in {SKIPPED, CANCELLED}


def could_be_hidden(job: str, named: dict[str, list[Job]]) -> bool:
    """Say whether the run could hold a job under another name (#3297).

    A leg that did not start may be listed by its unexpanded template, or
    by the name of the job that calls the workflow `job` is in.

    Returns:
        True when the name of a leg that did not start could be `job`'s.

    """
    for name, legs in named.items():
        before, template, _ = name.partition(TEMPLATE)
        opening = before if template else f"{name} / "
        if job.startswith(opening) and any(did_not_start(leg) for leg in legs):
            return True
    return False


def red_title(job: str, workflow: str) -> str:
    """Write a red job's issue title.

    Returns:
        `red: <job> (<workflow>)`.

    """
    return f"red: {job} ({workflow})"


def titled_job(title: str, workflow: str) -> str | None:
    """Read the job a `red: <job> (<workflow>)` title names.

    Returns:
        The job, or None when the title has another shape or workflow.

    """
    prefix, suffix = "red: ", f" ({workflow})"
    if len(title) <= len(prefix) + len(suffix):
        return None
    if not (title.startswith(prefix) and title.endswith(suffix)):
        return None
    return title[len(prefix) : -len(suffix)]


@dataclass(frozen=True)
class Run:
    """What every issue one report keeps shares."""

    repo: str
    workflow: str
    branch: str
    url: str
    went_wrong: bool


@dataclass(frozen=True)
class Write:
    """One red job's issue, decided before anything is written."""

    title: str
    found: Issue | None
    text: str
    runs: int


def keep_red(
    run: Run,
    named: dict[str, list[Job]],
    listed: list[Issue],
    recorded: finding_records.Findings | None = None,
) -> list[str]:
    """Create each red job's issue, or replace its body in place.

    Every body is written before any issue is: two open issues with one
    title raise before anything is filed. An issue another report opened
    since the listing has its body replaced, as one that was listed.

    Returns:
        What was done, for the run's log.

    """
    entries = {
        name: [read_tail(run.repo, leg) for leg in legs if is_red_leg(leg)]
        for name, legs in named.items()
        if any(is_red_leg(leg) for leg in legs)
    }
    writes: list[Write] = []
    for name, legs in entries.items():
        title = red_title(name, run.workflow)
        found = one(listed, title)
        since, runs = carried(found, run.url)
        red = Red(
            run.workflow, name, run.branch, run.url, since, runs, len(named[name])
        )
        text = body(red, legs, recorded, seen_hashes(found))
        writes.append(Write(title, found, text, runs))
    done: list[str] = []
    for write in writes:
        found = write.found or file_issue(run.repo, write.title, write.text, (LABEL,))
        if found is None:
            done.append(f"opened {write.title!r}")
        else:
            replace(run.repo, found.number, write.text)
            done.append(f"updated #{found.number} ({write.runs} red runs)")
    return done


def keep_rest(run: Run, named: dict[str, list[Job]], listed: list[Issue]) -> list[str]:
    """Keep each red-check issue whose job is not red in the run.

    One whose job is green, or not in the run, is closed; a run that went
    wrong closes none whose job it only skipped or could be hiding. One
    whose job a person cancelled says so under its `Red runs`, over the
    last cancelled run it named, and keeps every other line.

    Only an open issue labelled red-check with a `red: <job>
    (<workflow>)` title is read; any other is a person's, or the check's
    that filed it.

    Returns:
        What was done, for the run's log.

    """
    done: list[str] = []
    for issue in listed:
        name = titled_job(issue.title, run.workflow)
        if LABEL not in issue.labels or name is None:
            continue
        legs = named.get(name)
        if legs is None:
            if run.went_wrong and could_be_hidden(name, named):
                continue
            said = (
                f"Not in the run: {run.url} lists no job named `{name}`;"
                " it was renamed or removed."
            )
            close(run.repo, issue.number, said)
            done.append(f"not in the run: closed #{issue.number}")
        elif is_green(legs, went_wrong=run.went_wrong):
            said = f"Green: {run.url} ran every leg of this job green or skipped."
            close(run.repo, issue.number, said)
            done.append(f"green: closed #{issue.number}")
        elif is_cut_short(legs):
            said = (
                f"- Cancelled since: {run.url} was stopped before this job"
                " finished; nothing was judged. Rerun it."
            )
            literal = said.replace("\\", r"\\")
            text = CANCELLED_SINCE.sub(rf"\g<1>\n{literal}", issue.body, count=1)
            replace(run.repo, issue.number, text)
            done.append(f"cancelled: said in #{issue.number}")
    return done


def report(repo: str, args: Args, run_url: str) -> str:
    """Read the run's jobs and keep each red job's issue.

    Returns:
        What was done, for the run's log.

    """
    every = jobs(repo, args.run_id)
    named = by_name(every, args.workflow)
    red = any(is_red_leg(j) for j in every)
    unfinished = [j for j in every if j.status != "completed"]
    settled = len(unfinished) <= 1
    if not (red or settled):
        names = ", ".join(f"{j.name} ({j.status})" for j in unfinished)
        return f"neither red nor green yet, nothing changed: {names}"
    listed = every_open(repo)
    run = Run(
        repo,
        args.workflow,
        args.ref.removeprefix("refs/heads/"),
        run_url,
        has_gone_wrong(every),
    )
    recorded = (
        finding_records.read_findings(Path(args.findings)) if args.findings else None
    )
    done = keep_red(run, named, listed, recorded)
    if settled:
        done += keep_rest(run, named, listed)
    neither = [
        name
        for name, legs in named.items()
        if all(j.status == "completed" for j in legs)
        and not is_green(legs, went_wrong=run.went_wrong)
        and not any(is_red_leg(j) for j in legs)
    ]
    if neither:
        done.append(f"neither red nor green: {', '.join(neither)}")
    done += [
        f"cancelled by neither a person nor a time limit: {leg.name}"
        f" ({', '.join(leg.annotations) or 'no annotation'})"
        for leg in every
        if leg.conclusion == CANCELLED
        and not is_red_leg(leg)
        and not is_stopped_by_hand(leg)
    ]
    return "; ".join(done) or "nothing to change"


def default_branch(repo: str, given: str | None) -> str:
    """Name the repository's default branch.

    Returns:
        The branch the event named, or the repository's own answer.

    Raises:
        StandingIssueError: the answer is not UTF-8.

    """
    if given:
        return given
    answer = gh("api", f"repos/{repo}", "--jq", ".default_branch")
    try:
        return decoded.load_text(answer).strip()
    except decoded.UndecodableError as err:
        raise StandingIssueError(f"cannot read the default branch: {err}") from err


def main(argv: list[str]) -> int:
    """Report one scheduled run in an issue per red job.

    No repository named is the reader's refusal, at EXIT_ERROR.

    Returns:
        0 when kept or nothing was to change.

    Raises:
        findings.RefusedError: a read or write failed and nothing was
            filed, ending EXIT_ERROR.

    """
    parser = argparse.ArgumentParser(
        prog="belt standing-issue", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--default-branch")
    parser.add_argument("--findings")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- the namespace types the answer for mypy; argparse fills any namespace the same
    )
    repo = inputs.required("GITHUB_REPOSITORY", status=EXIT_ERROR)
    server = os.environ.get("GITHUB_SERVER_URL") or "https://github.com"
    run_url = f"{server}/{repo}/actions/runs/{args.run_id}"
    try:
        branch = default_branch(repo, args.default_branch)
        if args.ref != f"refs/heads/{branch}":
            where = f"{args.ref} is not the default branch ({branch})"
            workflow_command.say(f"red-check: {where}; nothing changed")
            return 0
        done = report(repo, args, run_url)
    except StandingIssueError as err:
        raise findings.RefusedError(
            f"{err}; nothing was filed", status=EXIT_ERROR
        ) from err
    workflow_command.say(f"red-check: {done}")
    return 0
