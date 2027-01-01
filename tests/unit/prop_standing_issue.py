"""standing_issue.py, on runs, issues, logs and findings nobody wrote (#3668).

The run's jobs and what the forge wrote on them, the open issues, a job's
log, the findings a job recorded and how each read ends are other
parties'. All are drawn.

- V: the module's table holds for any run: each red job has one issue,
  opened or replaced, each red-check issue whose job is green or gone is
  closed, one a person cancelled says so, and nothing else is written.
- T: what a body says is read back by the next run: since when, how many
  runs, and which findings it showed; an earlier body of any text is read.
- V: an excerpt is the failing step's own output, whole or its end under
  a count, and no text can close its fence or leave a finding's item.
- R: whatever `gh` and the log host answer, the report ends 0, or 2 by
  name, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import re
import tempfile
from dataclasses import dataclass, field
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, finding_records, findings, launcher
from belt import standing_issue as standing
from tests.support import answering, hosting, prop_gh, prop_http
from tests.support import shared as support
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "standing-issue"
REPO = "example-owner/example"
WORKFLOW = "slsa"
RUN = f"https://github.com/{REPO}/actions/runs/200"
BEFORE = f"https://github.com/{REPO}/actions/runs/100"


def ends_as_written(line: str) -> bool:
    r"""Say whether a newline after a line leaves it whole: `\r\n` is one end.

    Returns:
        True for a line with no carriage return last.

    """
    return not line.endswith("\r")


# A line of text: what a name, a message or a step's output line can hold, each
# character that ends a line to some other reader among it. No escape, which
# opens a colour code.
LINE_TEXT = st.text(
    st.characters(exclude_categories=["Cs"], exclude_characters="\n\x1b"), max_size=12
).filter(ends_as_written)


# How a job's leg ended: its status, its conclusion, what the forge wrote.
class Ending(NamedTuple):
    """How a leg ended, as the forge lists it."""

    status: str
    conclusion: str | None
    said: str | None = None

    @property
    def red(self) -> bool:
        """Whether the leg failed or ran out of time."""
        return self.conclusion in {"failure", "timed_out"} or self.late

    @property
    def late(self) -> bool:
        """Whether the forge stopped it at a time limit."""
        return self.said is not None and self.said.startswith("The job has exceeded")

    @property
    def by_hand(self) -> bool:
        """Whether a person stopped it."""
        return self.said is not None and self.said.startswith("The run was canceled")

    @property
    def unstarted(self) -> bool:
        """Whether it may never have started."""
        return self.conclusion in {None, "skipped", "cancelled"}


SUCCESS = Ending("completed", "success")
SKIPPED = Ending("completed", "skipped")
RUNNING = Ending("in_progress", None)
ENDING = st.sampled_from([
    SUCCESS,
    SUCCESS,
    SKIPPED,
    Ending("completed", "failure"),
    Ending("completed", "timed_out"),
    Ending("completed", "neutral"),
    Ending("completed", "cancelled"),
    Ending("completed", "cancelled", "Canceling since a higher priority request"),
    Ending("completed", "cancelled", "The run was canceled by @someone."),
    Ending(
        "completed",
        "cancelled",
        "The job has exceeded the maximum execution time of 30m0s",
    ),
    RUNNING,
])
# The jobs a run can hold, one nested in another's workflow and one a
# matrix never expanded; `gone` is only ever an issue's.
JOB = st.sampled_from(["a", "b", "a / c", "b-${{ matrix.x }}", "${{ matrix.y }}"])
ISSUE_JOB = st.sampled_from(["a", "b", "a / c", "b / d", "b-1", "gone"])


class Leg(NamedTuple):
    """One listed job: the job it is a leg of, its listed name, its ending."""

    job: str
    listed: str
    ending: Ending


def a_leg(job: str, prefix: str, values: str, ending: Ending) -> Leg:
    """List a leg as the forge names it.

    Returns:
        The leg.

    """
    return Leg(job, f"{prefix}{job}{values}", ending)


LEG = st.builds(
    a_leg,
    JOB,
    st.sampled_from(["", f"{WORKFLOW} / "]),
    st.sampled_from(["", " (1)", " (2, x)"]),
    ENDING,
)


class Open(NamedTuple):
    """An open issue: the job its title names, its labels and its last count."""

    job: str
    labelled: bool
    latest: str
    runs: int


OPEN = st.builds(
    Open,
    ISSUE_JOB,
    st.sampled_from([True, True, False]),
    st.sampled_from([BEFORE, RUN]),
    st.integers(0, 9),
)


def job_of(issue: Open) -> str:
    """Key an issue by the job its title names.

    Returns:
        The job.

    """
    return issue.job


def last_body(issue: Open) -> str:
    """Write the body an earlier run left.

    Returns:
        Its text.

    """
    return (
        f"...\n\n- Latest red run: {issue.latest}\n- Red since: {BEFORE}\n"
        f"- Red runs: {issue.runs}\n\nmore\n"
    )


@dataclass
class World:
    """The forge as one run finds it, and what the report wrote to it."""

    legs: list[Leg]
    issues: list[Open]
    # Each write: the title or the number of the issue, and its new text.
    opened: dict[str, str] = field(default_factory=dict[str, str])
    replaced: dict[int, str] = field(default_factory=dict[int, str])
    closed: list[int] = field(default_factory=list[int])

    def listing(self) -> list[object]:
        """List the open issues as gh prints them, numbered from 1.

        Returns:
            One object an issue.

        """
        return [
            {
                "number": at,
                "title": f"red: {issue.job} ({WORKFLOW})",
                "body": last_body(issue),
                "labels": [{"name": "red-check" if issue.labelled else "bug"}],
            }
            for at, issue in enumerate(self.issues, start=1)
        ]

    def jobs(self) -> list[object]:
        """List the run's jobs as the forge does, numbered from 1.

        Returns:
            One object a leg.

        """
        return [
            {
                "id": at,
                "name": leg.listed,
                "status": leg.ending.status,
                "conclusion": leg.ending.conclusion,
                "html_url": f"{RUN}/job/{at}",
            }
            for at, leg in enumerate(self.legs, start=1)
        ]

    def __call__(self, call: answering.Call) -> answering.Answer:
        """Answer one gh command, keeping what it wrote.

        Returns:
            What gh would give.

        """
        match call.argv[1:4]:
            case ["issue", "list", _]:
                return answering.Answer(out=json.dumps(self.listing()).encode())
            case ["issue", "create", _]:
                assert call.after("--label") == "red-check"
                assert isinstance(call.stdin, bytes)
                self.opened[call.after("--title")] = call.stdin.decode()
            case ["issue", "edit", number]:
                assert isinstance(call.stdin, bytes)
                self.replaced[int(number)] = call.stdin.decode()
            case ["issue", "close", number]:
                assert RUN in call.after("--comment")
                self.closed.append(int(number))
            case ["api", _, "--jq"] if call.argv[-1] == ".default_branch":
                return answering.Answer(out=b"main\n")
            case _:
                path = call.argv[-1].split("/")
                if "check-runs" not in path:
                    lines = self.jobs()
                else:
                    said = self.legs[int(path[4]) - 1].ending.said
                    lines = [] if said is None else [{"message": said}]
                return answering.Answer(
                    out="".join(f"{json.dumps(x)}\n" for x in lines).encode()
                )
        return answering.Answer()

    def endings(self, job: str) -> list[Ending]:
        """Give how each leg of a job ended.

        Returns:
            One ending a leg; none for a job the run does not list.

        """
        return [leg.ending for leg in self.legs if leg.job == job]

    def hides(self, job: str) -> bool:
        """Say whether a leg that did not start could be a job's, unnamed.

        Returns:
            True under an unexpanded name, or in a workflow it calls.

        """
        return any(
            leg.ending.unstarted
            and job.startswith(
                leg.job.partition("${{")[0] if "${{" in leg.job else f"{leg.job} / "
            )
            for leg in self.legs
        )

    def owed(self) -> tuple[set[str], set[int], set[int], set[int]]:
        """Read the module's table for this run.

        Returns:
            The jobs to open an issue for; the numbers of the issues to
            replace as red, to say a cancel in, and to close.

        """
        numbers = {issue.job: at for at, issue in enumerate(self.issues, start=1)}
        red = {leg.job for leg in self.legs if leg.ending.red}
        opened = red - {*numbers}
        replaced = {at for job, at in numbers.items() if job in red}
        said: set[int] = set()
        closed: set[int] = set()
        if sum(leg.ending is RUNNING for leg in self.legs) > 1:
            return opened, replaced, said, closed
        wrong = any(
            leg.ending.red or leg.ending.conclusion == "cancelled" for leg in self.legs
        )
        for at, issue in enumerate(self.issues, start=1):
            endings = self.endings(issue.job)
            if not issue.labelled or issue.job in red:
                continue
            if not endings:
                if not (wrong and self.hides(issue.job)):
                    closed.add(at)
            elif {*endings} <= {SUCCESS, SKIPPED}:
                if SUCCESS in endings or not wrong:
                    closed.add(at)
            elif any(ending.by_hand for ending in endings):
                said.add(at)
        return opened, replaced, said, closed


ARGV = ["--workflow", WORKFLOW, "--run-id", "200", "--ref", "refs/heads/main"]
BODY: st.SearchStrategy[bytes] = st.sampled_from([
    b"",
    b"##[group]Run x\n##[endgroup]\nout\0\xff\n##[error]no\n",
    b"plain\n",
]) | st.binary(max_size=20)
# What the log's host sends: the log, one cut short, a refusal, nothing at all.
# A redirect is `answers.answered`'s to follow or refuse, and its property's
# to draw (#3651).
LOG: st.SearchStrategy[bytes] = st.one_of(
    prop_http.served(BODY),
    prop_http.short(BODY),
    st.builds(hosting.respond, st.sampled_from([403, 410, 500]), BODY),
    st.just(b""),
)
GONE = hosting.respond(410)


def reported(
    answer: Callable[[answering.Call], answering.Answer],
    log: bytes,
    argv: list[str],
    **env: str,
) -> tuple[int, str, str]:
    """Run the report, each log's host sending `log`.

    Returns:
        Its status, stdout and stderr.

    """
    given_env = {
        "GH_TOKEN": support.FAKE_CREDENTIAL,
        "GITHUB_REPOSITORY": REPO,
        "MISE_TASK_NAME": TASK,
        "ORG_FINDINGS": "",
    } | env
    with (
        answering.answering(answer, **given_env) as tools,
        hosting.hosting(lambda _: log),
    ):
        status = launcher.ended(lambda: standing.main(argv))
    return status, tools.out, tools.err


# The module's table, on any run.
@given(
    st.lists(LEG, max_size=6),
    st.lists(OPEN, max_size=4, unique_by=job_of),
    LOG,
    st.sampled_from([support.FAKE_CREDENTIAL, ""]),
    st.sampled_from(["", "https://api.example/", "ftp://nowhere"]),
)
@example(
    [Leg("a", "a", Ending("completed", "failure"))],
    [],
    GONE,
    support.FAKE_CREDENTIAL,
    "",
)
def test_each_job_s_issue_is_kept(
    legs: list[Leg],
    issues: list[Open],
    log: bytes,
    token: str,
    api: str,
) -> None:
    """Opened, replaced, said in and closed as the table says, and no more."""
    world = World(legs, issues)
    status, _, err = reported(
        world,
        log,
        [*ARGV, "--default-branch", "main"],
        GH_TOKEN=token,
        GITHUB_API_URL=api,
    )
    assert (status, err) == (0, "")
    opened, replaced, said, closed = world.owed()
    assert {*world.opened} == {f"red: {job} ({WORKFLOW})" for job in opened}
    assert {*world.replaced} == replaced | said
    assert sorted(world.closed) == sorted(closed)
    for text in world.opened.values():
        assert standing.carried(standing.Issue(1, text), RUN) == (RUN, 1)
        assert "\0" not in text
    for at in replaced:
        issue = issues[at - 1]
        runs = max(issue.runs + (issue.latest != RUN), 1)
        text = world.replaced[at]
        assert standing.carried(standing.Issue(1, text), RUN) == (BEFORE, runs)
        red = [
            f"]({RUN}/job/{n}): "
            for n, leg in enumerate(legs, start=1)
            if leg.job == issue.job and leg.ending.red
        ]
        assert all(text.count(link) == 1 for link in red)
    for at in said:
        line = f"- Cancelled since: {RUN} was stopped before this job"
        assert world.replaced[at].count(line) == 1
        kept = decoded.lines(world.replaced[at])
        assert [x for x in kept if not x.startswith(line)] == (
            decoded.lines(last_body(issues[at - 1]))
        )


@given(ISSUE_JOB, ENDING, st.lists(st.booleans(), min_size=2, max_size=3))
def test_two_open_issues_of_one_job_are_a_person_s_to_settle(
    job: str, ending: Ending, labels: list[bool]
) -> None:
    """Red, the report stops by name with nothing written."""
    issues = [Open(job, labelled, BEFORE, 1) for labelled in labels]
    world = World([Leg(job, job, ending)], issues)
    status, _, err = reported(world, GONE, [*ARGV, "--default-branch", "main"])
    if not ending.red:
        assert (status, err) == (0, "")
        return
    assert status == standing.EXIT_ERROR
    assert f"{len(labels)} open issues are titled exactly" in err
    assert not (world.opened)
    assert not (world.replaced)
    assert not (world.closed)


@given(default=st.sampled_from(["main", "x"]), asked=st.booleans(), leg=LEG)
def test_only_the_default_branch_is_reported(
    *, default: str, asked: bool, leg: Leg
) -> None:
    """Named by the event, or by the repository: any other changes nothing."""
    world = World([leg], [])

    def answer(call: answering.Call) -> answering.Answer:
        if call.argv[-1] == ".default_branch":
            return answering.Answer(out=f"{default}\n".encode())
        return world(call)

    named = [] if asked else ["--default-branch", default]
    status, out, err = reported(answer, GONE, [*ARGV, *named])
    assert (status, err) == (0, "")
    assert bool(world.opened) == (default == "main" and leg.ending.red)
    assert out.endswith("; nothing changed\n") == (default != "main")


# Whatever each read and write answers.
SHAPE: st.SearchStrategy[object] = st.one_of(
    JSON,
    st.fixed_dictionaries(
        {"id": st.integers(1, 3), "name": LINE_TEXT | st.text(max_size=3)},
        optional={
            "status": st.just("completed") | JSON,
            "conclusion": st.sampled_from(["failure", "cancelled", "success"]) | JSON,
            "html_url": st.just(RUN) | JSON,
        },
    ),
    st.fixed_dictionaries(
        {"number": st.integers(1, 3), "title": LINE_TEXT},
        optional={"body": JSON, "labels": st.lists(JSON, max_size=2) | JSON},
    ),
    st.fixed_dictionaries({"message": st.text(max_size=5) | JSON}),
)
PRINTED = prop_gh.single(SHAPE | st.lists(SHAPE, max_size=3))


@given(st.lists(LEG, max_size=3), st.integers(0, 3), prop_gh.answers(PRINTED), LOG)
# A default branch that is not UTF-8.
@example([], 0, answering.Answer(0, b"\xff", b""), GONE)
def test_any_answer_is_reported_or_refused(
    legs: list[Leg],
    garbled: int,
    drawn: answering.Answer,
    log: bytes,
) -> None:
    """One call's answer is anything: 0, or 2 saying nothing was filed."""
    world = World([Leg("a", "a", Ending("completed", "cancelled")), *legs], [])
    calls = iter(range(100))

    def answer(call: answering.Call) -> answering.Answer:
        if next(calls) == garbled:
            return answering.Answer(drawn.status, drawn.out, drawn.err)
        return world(call)

    argv = [*ARGV, "--default-branch", "main"] if garbled % 2 else ARGV
    status, out, err = reported(answer, log, argv)
    assert status in {0, standing.EXIT_ERROR}
    if status:
        assert (out, err.count(f"{TASK}: ")) == ("", 1)
        assert err.endswith("; nothing was filed\n")
    else:
        assert (out.startswith("red-check: "), err) == (True, "")


LISTED_JOB: st.SearchStrategy[object] = st.fixed_dictionaries({
    "id": st.integers(1, 3),
    "name": LINE_TEXT,
    "status": st.just("completed"),
    "conclusion": st.sampled_from(["failure", "success", None]) | JSON,
    "html_url": st.just(RUN) | JSON,
})


@given(st.lists(prop_gh.single(LISTED_JOB), max_size=3))
def test_a_job_list_is_its_jobs_or_a_refusal(lines: list[bytes]) -> None:
    """A job a line, or the refusal naming the first field that is not one."""
    listed = [decoded.as_object(decoded.load_json(line), "a job") for line in lines]
    wrong = [
        at
        for at, job in enumerate(listed)
        if not isinstance(job["html_url"], str)
        or not isinstance(job["conclusion"], str | None)
    ]
    listing = b"\n".join(lines)
    with answering.answering(lambda _: answering.Answer(out=listing)):
        if not wrong:
            jobs = standing.jobs(REPO, "200")
            assert [job.id for job in jobs] == [job["id"] for job in listed]
            return
        with pytest.raises(standing.StandingIssueError) as refused:
            standing.jobs(REPO, "200")
    said = f"the run's job list is not a list of jobs: job {wrong[0]}: "
    assert str(refused.value).startswith(said)


# A body, written and read back.
FINDING = st.builds(
    finding_records.Finding,
    st.integers(1, 3),
    LINE_TEXT,
    st.text(max_size=5),
    st.text(max_size=8),
    st.lists(st.text(max_size=5), max_size=2).map(tuple),
)
SHOWN: st.SearchStrategy[standing.Shown] = st.one_of(
    st.builds(standing.Excerpt, st.text(max_size=20), st.none() | LINE_TEXT),
    st.builds(standing.RanOut, LINE_TEXT),
    st.builds(standing.Unread, LINE_TEXT),
)


def entry(number: int, shown: standing.Shown) -> standing.Entry:
    """Make a red leg's entry.

    Returns:
        The entry.

    """
    url = f"{RUN}/job/{number}"
    job = standing.Job(number, f"x ({number})", "completed", "failure", url, ())
    return standing.Entry(job, shown)


@given(
    st.lists(SHOWN, min_size=1, max_size=3),
    st.lists(FINDING, max_size=4),
    st.lists(LINE_TEXT, max_size=2),
    st.integers(1, 10**8),
    st.sampled_from([1, 1, 9000]),
)
def test_a_body_is_read_back(
    shown: list[standing.Shown],
    recorded: list[finding_records.Finding],
    refused: list[str],
    runs: int,
    times: int,
) -> None:
    """Since, the count and the findings shown; and it is under the limit."""
    entries = list(starmap(entry, enumerate(shown, start=1)))
    red = standing.Red(WORKFLOW, "x", "main", RUN, BEFORE, runs, len(entries))
    grown = [
        finding_records.Finding(f.leg, f.task, f.subject, f.message * times, f.detail)
        for f in recorded
    ]
    held = finding_records.Findings(tuple(grown), tuple(refused))
    text = standing.body(red, entries, held)
    assert len(text) < standing.BODY_LIMIT
    issue = standing.Issue(1, text)
    assert standing.carried(issue, RUN) == (BEFORE, runs)
    assert standing.carried(issue, "elsewhere") == (BEFORE, runs + 1)
    own = {standing.digest(f) for f in grown if f.leg <= len(entries)}
    seen = standing.seen_hashes(issue)
    assert seen <= own
    if times == 1:
        assert seen == own


NUMBER = st.text(st.characters(categories=["N"]), min_size=1, max_size=12)
EARLIER = st.one_of(
    st.text(max_size=30),
    st.builds("- Red runs: {}\n- Red since: {}\n".format, NUMBER, st.text(max_size=5)),
    st.builds("<!-- findings: {} -->".format, st.text("0af ", max_size=9)),
)


@given(EARLIER)
@example(f"- Red runs: {'9' * 4301}")
def test_any_earlier_body_is_carried(text: str) -> None:
    """A line it does not have is said or counted as none."""
    issue = standing.Issue(1, text)
    since, runs = standing.carried(issue, RUN)
    assert since
    assert runs >= 1
    assert all(re.fullmatch(r"[0-9a-f]+", each) for each in standing.seen_hashes(issue))


# A log, and the excerpt cut from it.
STAMP = st.sampled_from(["", "2026-11-20T07:00:00.1234567Z ", "﻿2026-11-20T07:00:00Z "])


def is_output(line: str) -> bool:
    """Say whether a line is a step's own, no marker of the runner's.

    Returns:
        True for a line that opens with none.

    """
    return not line.startswith(("##[", "Post job cleanup."))


def widened(lines: list[str], times: int) -> list[str]:
    """Write each line's text over again, so a few pass a limit in characters.

    Returns:
        The lines.

    """
    return [line * times for line in lines]


OUTPUT = st.builds(
    widened,
    st.lists(LINE_TEXT.filter(is_output), max_size=4),
    st.sampled_from([1, 1, 90, 400]),
)
# Lines one of which can pass a step's limit in characters alone.
WIDE = st.builds(
    widened, st.lists(LINE_TEXT, max_size=4), st.sampled_from([1, 90, 1500])
)
MANY = st.sampled_from([1, 1, 90, 1500])
EXIT = "##[error]Process completed with exit code 1."


def logged(lines: list[str], stamp: str, colour: str) -> str:
    """Write lines as the runner does.

    Returns:
        The log.

    """
    return "".join(f"{stamp}{colour}{line}\n" for line in lines)


COLOUR = st.sampled_from(["", "\x1b[36;1m"])


def longest_end(lines: list[str], most: int, size: int) -> tuple[int, str]:
    """Try each run of last lines, the longest first, for one that fits.

    Returns:
        How many lines are not whole in it, and its text: the last line's
        end where no run fits.

    """
    hidden = next(
        (
            at
            for at in range(max(len(lines) - most, 0), len(lines))
            if sum(map(len, lines[at:])) + len(lines[at + 1 :]) <= size
        ),
        len(lines),
    )
    return hidden, "\n".join(lines[hidden:]) or "".join(lines[-1:])[-size:]


def counted_end(output: list[str]) -> str:
    """Write a step's output as its issue shows it.

    Returns:
        The output, or its longest end under the count of the rest.

    """
    hidden, text = longest_end(output, standing.STEP_LINES, standing.STEP_CHARS)
    return f"({hidden} earlier lines not shown)\n{text}" if hidden else text


class StepLog(NamedTuple):
    """A failing step's log: what is around it, its command and its output."""

    before: list[str]
    header: list[str]
    command: str
    printed: list[str]
    times: int
    after: str

    @property
    def output(self) -> list[str]:
        """What the step printed."""
        return self.printed * self.times

    def lines(self) -> list[str]:
        """Lay the log out as the runner does.

        Returns:
            Its lines, neither stamped nor coloured.

        """
        opened = ["##[group]Run earlier", "##[endgroup]", *self.before]
        step = [f"##[group]Run {self.command}", *self.header, "##[endgroup]"]
        return [*opened, *step, *self.output, "##[error]why", EXIT, self.after, "x"]


STEP_LOG = st.builds(
    StepLog,
    OUTPUT,
    OUTPUT,
    LINE_TEXT,
    OUTPUT,
    MANY,
    st.sampled_from(["Post job cleanup.", "##[group]Run later"]),
)


@given(STEP_LOG, STAMP, COLOUR)
def test_the_failing_step_s_output_is_shown(
    log: StepLog, stamp: str, colour: str
) -> None:
    """Its own lines and its errors, whole, or their end under the count."""
    excerpt = standing.tail(logged(log.lines(), stamp, colour))
    shown = counted_end([*log.output, "why"])
    assert excerpt == standing.Excerpt(shown, log.command.strip())


@given(WIDE, MANY)
@example(["1" * 50, "2" * 1000, "3" * 10999], 1)
@example(["0" * 12001], 1)
def test_a_step_s_output_shows_its_end(printed: list[str], times: int) -> None:
    """Whole, or its longest end under the count, its last line of any length."""
    output = printed * times
    assert standing.ending(output) == counted_end(output)


@given(printed=OUTPUT, times=MANY, stamp=STAMP, marked=st.booleans())
@example(printed=["0" * 4400], times=1, stamp="", marked=False)
@example(printed=["1" * 50, "2" * 1000, "3" * 2999], times=1, stamp="", marked=False)
def test_a_log_that_marks_no_step_shows_its_end(
    *, printed: list[str], times: int, stamp: str, marked: bool
) -> None:
    """Its longest end that fits, and no step."""
    lines = [*(["##[error]why"] if marked else []), *printed * times]
    _, shown = longest_end(lines, standing.TAIL_LINES, standing.TAIL_CHARS)
    assert standing.tail(logged(lines, stamp, "")) == standing.Excerpt(shown)


@given(st.text(st.sampled_from(["`", "~", " ", "\n", "\r", "a"]), max_size=20))
def test_no_text_closes_its_fence(text: str) -> None:
    """No line of it is a fence as long as the one it stands in."""
    opening, rest = standing.fenced(text).split("\n", 1)
    fence = opening.removesuffix("text")
    assert rest == f"{text}\n{fence}"
    closes = re.compile(rf" {{0,3}}`{{{len(fence)},}}[ \t]*")
    assert not any(closes.fullmatch(line) for line in re.split(r"[\r\n]", text))


@given(found=FINDING, detail=st.booleans())
@example(found=finding_records.Finding(1, "", "", "", (" ",)), detail=True)
@example(found=finding_records.Finding(1, "", "", "", ("\u00a0",)), detail=True)
def test_a_finding_stays_in_its_item(
    *, found: finding_records.Finding, detail: bool
) -> None:
    """One item, no tag of its own, every other line indented under it."""
    first, *rest = standing.listed_finding(found, detail=detail).split("\n")
    assert first.startswith("- ")
    assert not {"<", ">"} & {*first}
    assert len(first.splitlines()) == 1
    assert all(not line or line.startswith("  ") for line in rest)
    assert any("<details>" in line for line in rest) == (detail and bool(found.detail))


# A title and the job it names.
@given(LINE_TEXT, LINE_TEXT, LINE_TEXT)
def test_a_title_names_its_job_and_workflow(
    job: str, workflow: str, other: str
) -> None:
    """The job reads back; under another workflow the title names none."""
    title = standing.red_title(job, workflow)
    assert standing.titled_job(title, workflow) == (job or None)
    if not title.endswith(f" ({other})"):
        assert standing.titled_job(title, other) is None


@given(LEG)
def test_a_leg_names_its_job(leg: Leg) -> None:
    """Under its workflow's name or not, with its matrix's values or not."""
    assert standing.job_name(leg.listed, WORKFLOW) == leg.job


# The findings a run's jobs left, as files.
@given(
    recorded=st.lists(FINDING, max_size=3),
    garbage=st.binary(max_size=12),
    given_dir=st.booleans(),
)
def test_the_findings_of_a_red_leg_are_listed(
    *, recorded: list[finding_records.Finding], garbage: bytes, given_dir: bool
) -> None:
    """Every one it wrote is in its issue, and what is no record is counted."""
    world = World([Leg("a", "a", Ending("completed", "failure"))], [])
    with (
        tempfile.TemporaryDirectory() as top,
        contextlib.chdir(top),
    ):
        torn = Path("found") / "1" / "b.jsonl"
        torn.parent.mkdir(parents=True)
        torn.write_bytes(garbage)
        for found in recorded:
            leg = Path("found") / str(found.leg)
            leg.mkdir(parents=True, exist_ok=True)
            with (leg / "a.jsonl").open("a") as out:
                fields = (found.task, found.subject, found.message, found.detail)
                out.write(f"{findings.record(*fields)}\n")
        flag = ["--findings", "found"] if given_dir else []
        status, _, err = reported(
            world, GONE, [*ARGV, "--default-branch", "main", *flag]
        )
    assert (status, err) == (0, "")
    text = world.opened[f"red: a ({WORKFLOW})"]
    own = {standing.digest(f) for f in recorded if f.leg == 1}
    held = own if given_dir else set()
    assert standing.seen_hashes(standing.Issue(1, text)) == held
    assert ("## Findings" in text) == (given_dir and bool(recorded or garbage.strip()))
