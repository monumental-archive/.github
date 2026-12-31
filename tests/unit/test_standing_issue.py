"""standing_issue.py's report against a stub `gh` on PATH (#1887).

The stub records every argv it is called with and answers three reads
from the row: the run's job list (one JSON job per line, as `--jq
'.jobs[]'` prints it), a cancelled job's annotations (the same way) and
the open issues. A read of annotations the row gave none of fails. Job
logs come
from a local HTTP server standing in for the API (#1925): the job-log
path answers 302 to a blob path, which serves the file named for the
job's id, or 410 when there is none; it records each request's
Authorization header. Each row calls `main` in this process with the
report job's arguments, ended as the launcher ends a command, and
asserts the exact calls gh received and the message: a read or write
that fails is the one refusal (#2706), written by `launcher.ended`.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import sys
import threading
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, override

import pytest

from belt import answers, decoded, finding_records, findings, launcher, typed_std
from belt import standing_issue as standing
from tests.support import dropping_host
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

REPO = "example-owner/example-repo"
WORKFLOW = "slsa"
TITLE = "red: caller permissions (slsa)"
RUN_ID = "200"
RUN = f"https://github.com/{REPO}/actions/runs/{RUN_ID}"
FIRST = f"https://github.com/{REPO}/actions/runs/100"
JOBS_API = f"repos/{REPO}/actions/runs/{RUN_ID}/jobs?filter=latest&per_page=100"
TESTDATA = Path(__file__).resolve().parents[1] / "testdata"

STUB = """\
import json, os, sys
args = sys.argv[1:]
with open(os.environ["STUB_CALLS"], "a") as f:
    # A body on standard input is logged where the argv says to read it.
    read = lambda: sys.stdin.buffer.read().decode()
    f.write(json.dumps([read() if a == "-" else a for a in args]) + "\\n")
if args[:2] == ["issue", "list"]:
    if "STUB_LIST_FAIL" in os.environ:
        print(os.environ["STUB_LIST_FAIL"], file=sys.stderr)
        sys.exit(1)
    print(os.environ["STUB_LIST"])
elif args[:2] == ["api", "--paginate"] and "/check-runs/" in args[-1]:
    given = json.loads(os.environ.get("STUB_ANNOTATIONS", "{}"))
    leg = args[-1].split("/")[4]
    if leg not in given:
        print("gh: Resource not accessible by integration (HTTP 403)", file=sys.stderr)
        sys.exit(1)
    for one in given[leg]:
        print(json.dumps(one))
elif args[:2] == ["api", "--paginate"]:
    print(os.environ["STUB_JOBS"])
elif args[:1] == ["api"]:
    print(os.environ["STUB_DEFAULT"])
"""
BEARER = "stub-bearer"
# A workflow step runs the command outside mise, so its findings carry
# the command's own name (findings.task_name).
TASK = "standing-issue"
UPDATING_ONE = 3  # gh calls: the job list, the issue listing, one update
UPDATING_TWO = 4  # gh calls: the job list, the issue listing, two updates
LEGS = 14  # the legs of one job, red with one output
EXCERPTS = 2  # two red legs with different output
NEW = 2  # findings new in the run, beside the one still red
MANY = 5000  # past the body's limit

LIST: list[str] = [
    "issue",
    "list",
    "--repo",
    REPO,
    "--state",
    "open",
    "--limit",
    "1000",
    "--json",
    "number,title,body,labels",
]
JOBS: list[str] = ["api", "--paginate", "--jq", ".jobs[]", JOBS_API]
EXCEEDED = "The job has exceeded the maximum execution time of 30m0s"


def asked(number: int) -> list[str]:
    """Write the call that reads a job's annotations.

    Returns:
        Its argv.

    """
    path = f"repos/{REPO}/check-runs/{number}/annotations?per_page=100"
    return ["api", "--paginate", "--jq", ".[]", path]


def listed(*found: tuple[int, str, str], label: bool = True) -> list[object]:
    """List issues as `issue list` gives them, each labelled red-check.

    Returns:
        One object per issue.

    """
    names = [{"name": "red-check"}] if label else [{"name": "bug"}]
    return [
        {"number": n, "title": title, "body": body, "labels": names}
        for n, title, body in found
    ]


def issues(*found: tuple[int, str, str], label: bool = True) -> str:
    """Write an `issue list` answer, each issue labelled red-check.

    Returns:
        The JSON gh would print.

    """
    return json.dumps(listed(*found, label=label))


def forge_time(at: datetime) -> str:
    """Write a time as the job list does.

    Returns:
        The time to the second, in UTC.

    """
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


BEGAN = datetime(2026, 12, 24, 1, 2, 3, tzinfo=UTC)


def job(
    number: int,
    name: str,
    conclusion: str | None,
    status: str = "completed",
    *,
    minutes: int = 20,
) -> dict[str, object]:
    """Build one job as the job list gives it, `minutes` long.

    Returns:
        The job's fields the report reads.

    """
    url = f"https://github.com/{REPO}/actions/runs/{RUN_ID}/job/{number}"
    return {
        "id": number,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "html_url": url,
        "started_at": forge_time(BEGAN),
        "completed_at": forge_time(BEGAN + timedelta(minutes=minutes))
        if status == "completed"
        else None,
    }


SELF = job(9, "Report red jobs", None, "in_progress")


class Forge(http.server.BaseHTTPRequestHandler):
    """The API's job-log path and the blob host it redirects to."""

    logs: Path
    seen: list[tuple[str, str | None]]

    def do_GET(self) -> None:
        """Redirect a job-log read to its blob, and serve the blob."""
        type(self).seen.append((self.path, self.headers.get("Authorization")))
        prefix = f"/repos/{REPO}/actions/jobs/"
        if self.path.startswith(prefix) and self.path.endswith("/logs"):
            number = self.path.removeprefix(prefix).removesuffix("/logs")
            self.send_response(302)
            self.send_header("Location", f"/blob/{number}")
            self.end_headers()
            return
        found = self.logs / f"{self.path.removeprefix('/blob/')}.log"
        if not self.path.startswith("/blob/") or not found.exists():
            self.send_response(410)
            self.end_headers()
            return
        data = found.read_bytes()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @override
    def log_message(self, *_: object) -> None:
        """Keep the test output quiet."""


def previous(since: str, runs: int, latest: str = "https://example.invalid/old") -> str:
    """Build an earlier body the report wrote.

    Returns:
        A body with the lines an edit carries forward.

    """
    return (
        f"...\n\n- Latest red run: {latest}\n- Red since: {since}\n- Red runs: {runs}\n"
    )


def logged(*lines: str) -> str:
    """Write a job log as the forge serves it, timestamped.

    Returns:
        The log text.

    """
    return "".join(
        f"2026-11-20T07:00:{at % 60:02d}.1234567Z {line}\n"
        for at, line in enumerate(lines)
    )


class Stubbed:
    """A stub gh, a stub forge for logs, the run's job list, the report run."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Lay out a stub gh and a run with one red job."""
        self.make_env = env
        self.dir = Path(str(tmp_path))
        bin_dir = self.dir / "bin"
        store.plant(bin_dir / "gh", f"#!{sys.executable}\n{STUB}")
        self.logs = self.dir / "logs"
        self.logs.mkdir()
        self.seen: list[tuple[str, str | None]] = []

        class Served(Forge):
            """The row's own forge: its logs and what it saw."""

        Served.logs = self.logs
        Served.seen = self.seen
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Served)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        request.addfinalizer(server.server_close)
        request.addfinalizer(server.shutdown)
        self.calls = self.dir / "calls.jsonl"
        self.env = self.make_env(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            GITHUB_REPOSITORY=REPO,
            GITHUB_SERVER_URL="https://github.com",
            GITHUB_API_URL=f"http://127.0.0.1:{server.server_address[1]}",
            GH_TOKEN=BEARER,
            STUB_CALLS=str(self.calls),
            STUB_LIST="[]",
        )
        self.jobs([job(1, "plan", "success"), job(2, "caller permissions", "failure")])
        self.log(
            2,
            logged(
                "##[group]Run mise run lint:caller",
                "mise run lint:caller",
                "##[endgroup]",
                "walking",
                "assert: edtf/release.yml: caller-grant",
                "##[error]Process completed with exit code 1.",
            ),
        )

    def jobs(self, jobs: list[dict[str, object]]) -> None:
        """Set the run's job list; the report job itself is always in it."""
        self.env["STUB_JOBS"] = "\n".join(json.dumps(j) for j in [*jobs, SELF])

    def annotated(self, **legs: str | None) -> None:
        """Answer each job's annotations with a recorded answer, by job.

        A job is named `job_<id>`; its answer is a file of
        tests/testdata/annotations, or none, as a job that never started.
        """
        self.env["STUB_ANNOTATIONS"] = json.dumps({
            name.removeprefix("job_"): []
            if recorded is None
            else decoded.load_json(
                (TESTDATA / "annotations" / f"{recorded}.json").read_bytes()
            )
            for name, recorded in legs.items()
        })

    def log(self, number: int, text: str) -> None:
        """Serve a job's log."""
        (self.logs / f"{number}.log").write_text(text)

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        ref: str = "refs/heads/main",
        default: str = "main",
        findings_dir: Path | None = None,
        workflow: str = WORKFLOW,
    ) -> list[str]:
        """Set the world the report runs in, as the job runs it.

        Returns:
            The argv the run is given.

        """
        argv = [
            "--workflow",
            workflow,
            "--run-id",
            RUN_ID,
            "--ref",
            ref,
            "--default-branch",
            default,
        ]
        if findings_dir is not None:
            argv += ["--findings", str(findings_dir)]
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(sys, "argv", [TASK])
        return argv

    def gh_calls(self) -> list[list[str]]:
        """Read every argv the stub gh received.

        Returns:
            One argv per call, in order.

        """
        if not self.calls.exists():
            return []
        lines = self.calls.read_bytes().splitlines()
        return [
            [
                decoded.as_str(a, "arg")
                for a in decoded.as_array(decoded.load_json(line), "argv")
            ]
            for line in lines
        ]


@pytest.fixture
def stubbed(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
    store: standins.Store,
) -> Stubbed:
    """Give each row its own Stubbed.

    Returns:
        The row's Stubbed.

    """
    return Stubbed(tmp_path, request, env=env, store=store)


def reported(argv: list[str]) -> int:
    """Report the run, ended as the launcher ends the command.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: standing.main(argv))


def body_of(call: list[str]) -> str:
    """Read the body a create or edit sent on standard input.

    Returns:
        The body.

    """
    return call[call.index("--body-file") + 1]


def test_red_creates_with_title_and_label(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Red, none open: one issue, the job's title, the label."""
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    calls = stubbed.gh_calls()
    assert calls[:-1] == [JOBS, LIST, LIST]
    create = calls[-1]
    assert create[:6] == ["issue", "create", "--repo", REPO, "--title", TITLE]
    assert create[-2:] == ["--label", "red-check"]
    text = body_of(create)
    assert "The job **caller permissions** of slsa on main" in text
    assert f"- Latest red run: {RUN}\n" in text
    assert f"- Red since: {RUN}\n" in text
    assert "- Red runs: 1\n" in text
    assert "## Red legs\n\n### caller permissions\n" in text
    assert f"- [caller permissions]({RUN}/job/2): failure\n" in text
    assert "<summary>failing step: <code>mise run lint:caller</code></summary>" in text
    assert "```text\nwalking\nassert: edtf/release.yml: caller-grant\n```" in text
    assert "##[error]" not in text
    assert "2026-11-20T" not in text
    assert f"red-check: opened '{TITLE}'" in out


def test_red_with_one_open_replaces_and_keeps_since(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Red, one open: its body is replaced, Red since kept, the run counted."""
    stubbed.env["STUB_LIST"] = issues((42, TITLE, previous(FIRST, 3)))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    calls = stubbed.gh_calls()
    assert calls[:2] == [JOBS, LIST]
    assert len(calls) == UPDATING_ONE
    assert calls[2][:5] == ["issue", "edit", "42", "--repo", REPO]
    text = body_of(calls[2])
    assert f"- Red since: {FIRST}\n" in text
    assert f"- Latest red run: {RUN}\n" in text
    assert "- Red runs: 4\n" in text
    assert "updated #42 (4 red runs)" in out


def test_same_run_is_counted_once(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second report in one run does not count the run twice."""
    stubbed.env["STUB_LIST"] = issues((42, TITLE, previous(FIRST, 3, RUN)))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert "- Red runs: 3\n" in body_of(stubbed.gh_calls()[2])


def test_green_closes_with_the_run(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job green, its issue open: closed, naming the run."""
    stubbed.jobs([job(1, "plan", "success"), job(2, "source-vsa", "skipped")])
    open_one = (42, "red: source-vsa (slsa)", previous(FIRST, 3))
    stubbed.env["STUB_LIST"] = issues(open_one)
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    comment = f"Green: {RUN} ran every leg of this job green or skipped."
    closed = ["issue", "close", "42", "--repo", REPO, "--comment", comment]
    assert stubbed.gh_calls() == [JOBS, LIST, closed]
    assert "green: closed #42" in out


def test_green_with_none_open_writes_nothing(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Green, none open: the two reads and nothing else."""
    stubbed.jobs([job(1, "plan", "success")])
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert stubbed.gh_calls() == [JOBS, LIST]
    assert "red-check: nothing to change" in out


def test_other_branch_calls_nothing(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run on another branch changes nothing, and asks nothing."""
    argv = stubbed.enter(monkeypatch, ref="refs/heads/feature")
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert stubbed.gh_calls() == []
    assert "refs/heads/feature is not the default branch (main)" in out


def test_failed_listing_files_nothing(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A listing that fails exits 2 by name and files nothing."""
    stubbed.env["STUB_LIST_FAIL"] = "HTTP 502: Bad Gateway"
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert stubbed.gh_calls() == [JOBS, LIST]
    assert err == (
        f"{TASK}: gh issue list failed (exit 1): HTTP 502: Bad Gateway;"
        " nothing was filed\n"
    )


def test_two_open_is_a_named_error(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two open issues with one job's title: a named error, nothing filed."""
    stubbed.jobs([job(1, "plan", "failure"), job(2, "caller permissions", "failure")])
    both = [(n, TITLE, previous(FIRST, 1)) for n in (41, 42)]
    stubbed.env["STUB_LIST"] = issues(*both)
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert stubbed.gh_calls() == [JOBS, LIST]
    assert err == (
        f"{TASK}: 2 open issues are titled exactly '{TITLE}' (#41, #42): close all"
        " but one; nothing was filed\n"
    )


def test_resembling_title_is_not_the_issue(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A title that only resembles is never edited."""
    stubbed.env["STUB_LIST"] = issues((7, f"{TITLE} again", ""))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert stubbed.gh_calls()[-1][:2] == ["issue", "create"]


def test_unfinished_sibling_changes_nothing(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Green so far with a caller's job still running: nothing is read."""
    stubbed.jobs([
        job(1, "records / links", "success"),
        job(3, "citations", None, "in_progress"),
    ])
    stubbed.env["STUB_LIST"] = issues((42, "red: links (records)", previous(FIRST, 3)))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert stubbed.gh_calls() == [JOBS]
    assert out == (
        "red-check: neither red nor green yet, nothing changed: citations"
        " (in_progress), Report red jobs (in_progress)\n"
    )


def test_every_unfinished_job_is_named(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every unfinished job is named, wherever the report job is listed."""
    stubbed.env["STUB_JOBS"] = "\n".join(
        json.dumps(j)
        for j in [
            job(1, "links", "success"),
            SELF,
            job(3, "citations", None, "in_progress"),
            job(4, "deep", None, "queued"),
        ]
    )
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert stubbed.gh_calls() == [JOBS]
    assert out == (
        "red-check: neither red nor green yet, nothing changed: Report red jobs"
        " (in_progress), citations (in_progress), deep (queued)\n"
    )


def test_unfinished_sibling_keeps_red_and_closes_nothing(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A red job is kept with a sibling running; no green job is closed."""
    stubbed.jobs([
        job(1, "plan", "success"),
        job(2, "caller permissions", "failure"),
        job(3, "citations", None, "in_progress"),
    ])
    stubbed.env["STUB_LIST"] = issues((41, "red: plan (slsa)", previous(FIRST, 3)))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = stubbed.gh_calls()
    assert [c[:2] for c in calls[2:]] == [["issue", "list"], ["issue", "create"]]


def test_timed_out_is_red(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that timed out is red."""
    stubbed.jobs([job(4, "watch (leg 1)", "timed_out")])
    stubbed.log(4, logged("reading"))
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    create = stubbed.gh_calls()[-1]
    assert create[5] == "red: watch (slsa)"
    assert "```text\nreading\n```" in body_of(create)


def failing(task: str, *output: str) -> str:
    """Write a log whose failing step's first line is `task`'s command.

    Returns:
        The log text.

    """
    return logged(
        f"##[group]Run {task}",
        task,
        "##[endgroup]",
        *output,
        "##[error]Process completed with exit code 1.",
    )


class PerJob(Stubbed):
    """One issue per red job (#1966): its title, its legs, its closes."""

    def made(self) -> dict[str, str]:
        """Read every issue the report created.

        Returns:
            Each created issue's body, by its title.

        """
        return {
            c[5]: body_of(c) for c in self.gh_calls() if c[:2] == ["issue", "create"]
        }


@pytest.fixture
def per_job(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
    store: standins.Store,
) -> PerJob:
    """Give each row its own PerJob.

    Returns:
        The row's PerJob.

    """
    return PerJob(tmp_path, request, env=env, store=store)


def test_two_red_jobs_open_two_issues(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two red jobs in one run: two issues, each titled for its job."""
    per_job.jobs([
        job(1, "rust branch coverage holds its floor", "failure"),
        job(2, "every source chain link verifies", "failure"),
    ])
    per_job.log(1, failing("mise run coverage", "below the floor"))
    per_job.log(2, failing("mise run chain", "link 3 does not verify"))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = per_job.gh_calls()
    assert calls[:2] == [JOBS, LIST]
    assert [c[5] for c in calls if c[:2] == ["issue", "create"]] == [
        "red: rust branch coverage holds its floor (slsa)",
        "red: every source chain link verifies (slsa)",
    ]
    made = per_job.made()
    first = made["red: rust branch coverage holds its floor (slsa)"]
    second = made["red: every source chain link verifies (slsa)"]
    assert "below the floor" in first
    assert "link 3" not in first
    assert "link 3 does not verify" in second
    assert "below the floor" not in second


def test_a_reusable_workflow_leg_is_named_for_its_job(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`deep-tests / x (3/8)` under deep-tests is a leg of the job `x`."""
    assert standing.job_name("deep-tests / x (3/8)", "deep-tests") == "x"
    per_job.jobs([
        job(1, "deep-tests / x (3/8)", "failure"),
        job(2, "deep-tests / x (4/8)", "success"),
    ])
    per_job.log(1, failing("mise run x", "boom"))
    argv = per_job.enter(monkeypatch, workflow="deep-tests")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    create = per_job.gh_calls()[-1]
    assert create[5] == "red: x (deep-tests)"
    text = body_of(create)
    assert "with 1 of its 2 legs red" in text
    assert f"- [deep-tests / x (3/8)]({RUN}/job/1): failure\n" in text
    assert "x (4/8)" not in text


def test_two_red_jobs_named_for_two_tasks_are_two_issues(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A matrix whose legs are named for their tasks: an issue each (#3305)."""
    per_job.jobs([
        job(1, "own-audits / which audit tasks this repository defines", "success"),
        job(2, "own-audits / audit:iiif-validate", "failure"),
        job(3, "own-audits / audit:web:links", "failure"),
        job(4, "own-audits / audit:green", "success"),
    ])
    per_job.log(2, failing("mise run audit:iiif-validate", "manifest 3 is invalid"))
    per_job.log(3, failing("mise run audit:web:links", "two links are dead"))
    argv = per_job.enter(monkeypatch, workflow="own-audits")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    made = per_job.made()
    first = "red: audit:iiif-validate (own-audits)"
    second = "red: audit:web:links (own-audits)"
    assert list(made) == [first, second]
    assert "manifest 3 is invalid" in made[first]
    assert "two links are dead" not in made[first]
    assert "two links are dead" in made[second]
    assert "manifest 3 is invalid" not in made[second]


def test_two_red_legs_of_one_bracketed_job_are_one_issue(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shards of one check, named by a bracket: one issue holding both (#3305)."""
    name = "python properties hold at a random seed"
    per_job.jobs([
        job(1, f"deep-tests / {name} (1/2)", "failure"),
        job(2, f"deep-tests / {name} (2/2)", "failure"),
    ])
    per_job.log(1, failing("mise run audit:python-properties", "seed 7 falsifies a"))
    per_job.log(2, failing("mise run audit:python-properties", "seed 7 falsifies b"))
    argv = per_job.enter(monkeypatch, workflow="deep-tests")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    made = per_job.made()
    assert list(made) == [f"red: {name} (deep-tests)"]
    (text,) = made.values()
    assert "seed 7 falsifies a" in text
    assert "seed 7 falsifies b" in text


def test_fourteen_legs_with_one_output_are_one_excerpt(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fourteen red legs, one output: one issue, one excerpt, 14 links."""
    name = "python properties hold at a random seed"
    per_job.jobs([job(n, f"{name} (leg {n})", "failure") for n in range(1, LEGS + 1)])
    for n in range(1, LEGS + 1):
        per_job.log(n, failing("mise run properties", "llvm-tools is not installed"))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    creates = [c for c in per_job.gh_calls() if c[:2] == ["issue", "create"]]
    assert len(creates) == 1
    assert creates[0][5] == f"red: {name} (slsa)"
    text = body_of(creates[0])
    assert text.count("llvm-tools is not installed") == 1
    assert text.count("<details>") == 1
    assert text.count(f"- [{name} (leg ") == LEGS
    assert f"### {name} (leg 1) and 13 more legs\n" in text


def test_one_red_leg_of_fourteen_is_red(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One leg red and thirteen green: the job is red."""
    legs = [job(1, "shard (1)", "failure")]
    legs += [job(n, f"shard ({n})", "success") for n in range(2, 15)]
    per_job.jobs(legs)
    per_job.log(1, failing("mise run shard", "one shard failed"))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    create = per_job.gh_calls()[-1]
    assert create[:2] == ["issue", "create"]
    assert create[5] == "red: shard (slsa)"
    assert "with 1 of its 14 legs red" in body_of(create)


def test_every_leg_green_or_skipped_closes(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every leg green or skipped: the job's issue is closed."""
    legs = [job(n, f"shard ({n})", "success") for n in range(1, 14)]
    per_job.jobs([*legs, job(14, "shard (14)", "skipped")])
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    comment = f"Green: {RUN} ran every leg of this job green or skipped."
    closed = ["issue", "close", "42", "--repo", REPO, "--comment", comment]
    assert per_job.gh_calls() == [JOBS, LIST, closed]


SINCE = (
    "- Cancelled since: {} was stopped before this job finished; nothing was"
    " judged. Rerun it.\n"
)


@pytest.mark.parametrize("minutes", [1, 50, 360])
def test_a_leg_that_ran_out_of_time_is_red(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    minutes: int,
) -> None:
    """Regression (#3180): its annotation says so, however long it ran.

    Its issue is opened, quoting the forge's message, and no log is read.
    """
    per_job.jobs([
        job(1, "fuzz (a)", "cancelled", minutes=minutes),
        job(2, "fuzz (b)", "success"),
    ])
    per_job.annotated(job_1="out-of-time")
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert list(per_job.made()) == ["red: fuzz (slsa)"]
    text = per_job.made()["red: fuzz (slsa)"]
    assert "with 1 of its 2 legs red" in text
    assert text.endswith(
        "## Red legs\n\n### fuzz (a)\n\n"
        f"- [fuzz (a)]({RUN}/job/1): cancelled\n\n"
        f"ran out of time: {EXCEEDED}\n"
    )
    assert per_job.seen == []


@pytest.mark.parametrize(
    ("leg", "said"),
    [
        (
            job(1, "fuzz (a)", "cancelled"),
            f"\nran out of time: {EXCEEDED}\n",
        ),
        (
            job(1, "fuzz (a)", "failure"),
            "\n<details><summary>failing step: <code>mise run build</code></summary>\n",
        ),
    ],
    ids=["ran out of time", "failed"],
)
def test_a_red_leg_points_at_what_it_wrote(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    leg: dict[str, object],
    said: str,
) -> None:
    """A task its log never names, or a log not read: listed and pointed at."""
    per_job.jobs([leg])
    per_job.annotated(job_1="out-of-time")
    per_job.log(1, failing("mise run build", "broke"))
    found = per_job.dir / "findings"
    records(found, finding_records.Finding(1, "audit:fuzz", "t", "crash"))
    argv = per_job.enter(monkeypatch, findings_dir=found)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = body_of(per_job.gh_calls()[-1])
    assert (
        "## Findings\n\n### audit:fuzz (1)\n\n"
        "#### New in this run\n\n- t: crash\n\n## Red legs\n"
    ) in text
    assert f"\nIts findings are above, under <code>audit:fuzz</code>.\n{said}" in text


@pytest.mark.parametrize(
    ("leg", "conclusion"),
    [(2, "cancelled"), (3, "success"), (99, "failure")],
    ids=["a cancelled job's", "a green leg's", "an earlier attempt's"],
)
def test_a_finding_of_no_red_leg_is_in_no_issue(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    leg: int,
    conclusion: str,
) -> None:
    """Regression (#3178): `a` fails, and never carries another leg's finding."""
    per_job.jobs([
        job(1, "a (1)", "failure"),
        job(2, "b", conclusion if leg == 2 else "success"),
        job(3, "a (3)", "success"),
    ])
    per_job.annotated(job_2="by-hand")
    per_job.log(1, failing("mise run lint:a", "a broke"))
    found = per_job.dir / "findings"
    records(found, finding_records.Finding(leg, "lint:b", "b.py", "not of a"))
    argv = per_job.enter(monkeypatch, findings_dir=found)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    made = per_job.made()
    assert list(made) == ["red: a (slsa)"]
    text = made["red: a (slsa)"]
    assert "not of a" not in text
    assert "lint:b" not in text
    assert "## Findings\n\n_This job's red legs recorded no finding._\n" in text
    assert "\n_No finding was recorded._\n" in text


def test_a_leg_cancelled_by_hand_opens_nothing(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopped by a person after six hours, no issue open: none is made."""
    per_job.jobs([job(1, "fuzz (a)", "cancelled", minutes=360)])
    per_job.annotated(job_1="by-hand")
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert per_job.gh_calls() == [JOBS, asked(1), LIST]
    assert out == "red-check: neither red nor green: fuzz\n"


def test_a_leg_nobody_stopped_changes_nothing_and_is_named(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer run took its place, or it never started: only the log says so."""
    per_job.jobs([
        job(1, "shard (1)", "cancelled"),
        job(2, "shard (2)", "cancelled"),
    ])
    per_job.annotated(job_1="superseded", job_2=None)
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert per_job.gh_calls() == [JOBS, asked(1), asked(2), LIST]
    assert out == (
        "red-check: neither red nor green: shard; cancelled by neither a person"
        " nor a time limit: shard (1) (Canceling since a higher priority waiting"
        " request for scorecard exists, The operation was canceled.); cancelled by"
        " neither a person nor a time limit: shard (2) (no annotation)\n"
    )


def test_annotations_that_cannot_be_read_end_the_report(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused read is named by its leg, and the red leg files nothing."""
    per_job.jobs([job(1, "plan", "failure"), job(2, "shard (2)", "cancelled")])
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert per_job.gh_calls() == [JOBS, asked(2)]
    assert err == (
        f"{TASK}: cannot read the annotations of shard (2): gh: Resource not"
        " accessible by integration (HTTP 403); nothing was filed\n"
    )


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ([5], "annotation 0 is not an object"),
        (
            [{"message": "m"}, {"message": None}],
            "annotation 1: message is not a string",
        ),
    ],
)
def test_an_answer_that_is_not_annotations_is_named(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    answer: list[object],
    why: str,
) -> None:
    """What the answer gets wrong is named, by its leg, and nothing is filed."""
    per_job.jobs([job(1, "shard (1)", "cancelled")])
    per_job.env["STUB_ANNOTATIONS"] = json.dumps({"1": answer})
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert err == (
        f"{TASK}: cannot read the annotations of shard (1): {why}; nothing was filed\n"
    )


def test_an_annotation_is_one_line() -> None:
    """A message of two lines cannot start a line of its own in the log."""
    said = json.dumps({"message": "one\ntwo"}).encode()
    assert standing.annotation(said, 0) == "one two"


@pytest.mark.parametrize("breaks", ["\r", "\f", "\u2028", "\r\n"])
def test_a_field_opens_no_line_of_a_body(breaks: str) -> None:
    """Markdown ends a line at a carriage return, so a field is folded (#3566)."""
    said = json.dumps({"message": f"a{breaks}- b"}).encode()
    assert standing.annotation(said, 0) == "a - b"
    item = finding_records.Finding(1, "t", f"a{breaks}- b", f"c{breaks}# d")
    assert standing.listed_finding(item, detail=False) == "- a - b: c # d\n"


def test_a_carriage_return_in_a_detail_stays_in_its_item() -> None:
    """The text after it is indented too, so it cannot leave the fence (#3566)."""
    item = finding_records.Finding(1, "t", "", "m", ("a\r**b**",))
    assert "\n  ```text\n  a\r  **b**\n  ```\n" in standing.listed_finding(
        item, detail=True
    )


def test_a_line_of_blanks_in_a_detail_stays_in_its_item() -> None:
    """Text to Markdown, it would end the item and its fence (#3789)."""
    blanks = ("a", "\u00a0", "\u2003", "\u001f", "", "**b**")
    item = finding_records.Finding(1, "t", "", "m", blanks)
    fenced = "\n  ```text\n  a\n  \u00a0\n  \u2003\n  \u001f\n\n  **b**\n  ```\n"
    assert fenced in standing.listed_finding(item, detail=True)


@pytest.mark.parametrize(
    "said", ["", SINCE.format(FIRST)], ids=["the first", "a later one"]
)
def test_a_cancelled_leg_is_said_in_the_open_issue(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    said: str,
) -> None:
    """One line under `Red runs`, the later run's; every other line stays.

    The excerpt quotes both lines, and neither quote is touched.
    """
    before = previous(FIRST, 2)
    after = f"\n```text\n- Red runs: 7\n{SINCE.format('quoted')}```\n"
    per_job.jobs([job(1, "shard (1)", "success"), job(2, "shard (2)", "cancelled")])
    per_job.annotated(job_2="by-hand")
    per_job.env["STUB_LIST"] = issues((
        42,
        "red: shard (slsa)",
        f"{before}{said}{after}",
    ))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    text = f"{before}{SINCE.format(RUN)}{after}"
    edit = ["issue", "edit", "42", "--repo", REPO, "--body-file", text]
    assert per_job.gh_calls() == [JOBS, asked(2), LIST, edit]
    assert out == "red-check: cancelled: said in #42; neither red nor green: shard\n"


def test_a_job_whose_only_leg_was_cancelled_is_said(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No leg ended any other way, and the open issue still says so."""
    per_job.jobs([job(1, "shard (1)", "cancelled")])
    per_job.annotated(job_1="by-hand")
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = previous(FIRST, 2) + SINCE.format(RUN)
    edit = ["issue", "edit", "42", "--repo", REPO, "--body-file", text]
    assert per_job.gh_calls() == [JOBS, asked(1), LIST, edit]


def test_a_red_run_after_a_cancelled_one_does_not_carry_its_line(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next red run writes its body whole, and counts itself alone."""
    per_job.jobs([job(1, "shard (1)", "failure")])
    per_job.log(1, failing("mise run shard", "broke"))
    body = previous(FIRST, 2) + SINCE.format("https://example.invalid/cancelled")
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", body))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = body_of(per_job.gh_calls()[-1])
    assert "- Red runs: 3\n" in text
    assert "Cancelled since" not in text


def test_a_failed_leg_beside_a_cancelled_one_is_red(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed leg and a cancelled one: red, by the failed leg alone."""
    per_job.jobs([job(1, "shard (1)", "failure"), job(2, "shard (2)", "cancelled")])
    per_job.annotated(job_2="by-hand")
    per_job.log(1, failing("mise run shard", "broke"))
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    text = body_of(per_job.gh_calls()[-1])
    assert "with 1 of its 2 legs red" in text
    assert "shard (2)" not in text
    assert "Cancelled since" not in text
    assert out == "red-check: updated #42 (3 red runs)\n"


def test_green_job_closed_and_red_job_replaced(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Job A green and job B red: A's issue closed, B's body replaced."""
    per_job.jobs([job(1, "a", "success"), job(2, "b", "failure")])
    per_job.log(2, failing("mise run b", "b broke"))
    per_job.env["STUB_LIST"] = issues(
        (41, "red: a (slsa)", previous(FIRST, 1)),
        (42, "red: b (slsa)", previous(FIRST, 1)),
    )
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = per_job.gh_calls()
    assert len(calls) == UPDATING_TWO
    assert calls[2][:5] == ["issue", "edit", "42", "--repo", REPO]
    assert "b broke" in body_of(calls[2])
    comment = f"Green: {RUN} ran every leg of this job green or skipped."
    closed = ["issue", "close", "41", "--repo", REPO, "--comment", comment]
    assert calls[3] == closed


def test_a_job_not_in_the_run_is_closed_saying_so(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`red: gone` labelled is closed; the same shape unlabelled is not."""
    per_job.jobs([job(1, "plan", "success")])
    both: list[object] = [
        *listed((50, "red: gone (slsa)", previous(FIRST, 1))),
        *listed((51, "red: gone (slsa)", ""), label=False),
    ]
    per_job.env["STUB_LIST"] = json.dumps(both)
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    comment = (
        f"Not in the run: {RUN} lists no job named `gone`; it was renamed or removed."
    )
    closed = ["issue", "close", "50", "--repo", REPO, "--comment", comment]
    assert per_job.gh_calls() == [JOBS, LIST, closed]


@pytest.mark.parametrize(
    ("recorded", "said"),
    [
        ("by-hand", "neither red nor green: which jobs apply, fuzz"),
        (
            "out-of-time",
            "opened 'red: which jobs apply (slsa)'; neither red nor green: fuzz",
        ),
        (None, "opened 'red: which jobs apply (slsa)'; neither red nor green: fuzz"),
    ],
    ids=["cancelled", "ran out of time", "failed"],
)
def test_a_job_skipped_in_a_run_that_went_wrong_is_not_green(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    recorded: str | None,
    said: str,
) -> None:
    """The job it needs never let it start: its issue is left as it is."""
    ended = "cancelled" if recorded else "failure"
    per_job.jobs([
        job(1, "which jobs apply", ended),
        job(2, "fuzz (${{ matrix.leg }})", "skipped"),
    ])
    per_job.annotated(job_1=recorded)
    per_job.env["STUB_LIST"] = issues((42, "red: fuzz (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert [call for call in per_job.gh_calls() if "42" in call] == []
    assert out == f"red-check: {said}\n"


def test_a_job_not_listed_in_a_run_that_went_wrong_is_left(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A skipped matrix job is listed by its template, not by its legs' names.

    The issue after it is still read: `plan` succeeded, and is closed.
    """
    per_job.jobs([
        job(1, "plan", "success"),
        job(2, "bases", "failure"),
        job(3, "Build and smoke ${{ matrix.arch }}", "skipped"),
    ])
    per_job.env["STUB_LIST"] = issues(
        (42, "red: Build and smoke amd64 (slsa)", previous(FIRST, 2)),
        (43, "red: plan (slsa)", previous(FIRST, 1)),
    )
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert [call for call in per_job.gh_calls() if "42" in call] == []
    assert out == (
        "red-check: opened 'red: bases (slsa)'; green: closed #43; neither red nor"
        " green: Build and smoke ${{ matrix.arch }}\n"
    )


def test_a_job_a_red_run_could_not_be_hiding_is_closed(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (#3297): stele's run 51868699055, its job list as recorded.

    Go's totals were renamed: the old name's issue is closed, and the Go
    job's own is kept red.
    """
    recorded = [
        ("which languages adopt", "success"),
        ("go (shard 1)", "success"),
        ("go (shard 4)", "success"),
        ("go (shard 3)", "success"),
        ("go (shard 2)", "failure"),
        ("python (shard ${{ matrix.shard }})", "skipped"),
        ("rust (shard ${{ matrix.shard }})", "skipped"),
        ("typescript (shard ${{ matrix.shard }})", "skipped"),
        ("python (totals)", "skipped"),
        ("typescript (totals)", "skipped"),
        ("rust (totals)", "skipped"),
        ("go (totals)", "failure"),
    ]
    per_job.jobs([
        job(number, f"mutants / mutants / {name}", conclusion)
        for number, (name, conclusion) in enumerate(recorded, 10)
    ])
    per_job.env["STUB_LIST"] = issues(
        (42, "red: mutants / mutants / go totals (mutation-tests)", previous(FIRST, 2)),
        (43, "red: mutants / mutants / go (mutation-tests)", previous(FIRST, 1)),
    )
    argv = per_job.enter(monkeypatch, workflow="mutation-tests")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = per_job.gh_calls()
    assert len(calls) == UPDATING_TWO
    assert calls[2][:5] == ["issue", "edit", "43", "--repo", REPO]
    assert "- Red runs: 2\n" in body_of(calls[2])
    comment = (
        f"Not in the run: {RUN} lists no job named `mutants / mutants / go totals`;"
        " it was renamed or removed."
    )
    assert calls[3] == ["issue", "close", "42", "--repo", REPO, "--comment", comment]


@pytest.mark.parametrize(
    ("leg", "hidden"),
    [
        (job(2, "mutants", "skipped"), "mutants / rust"),
        (job(2, "smoke ${{ matrix.arch }}", "cancelled"), "smoke amd64"),
        (
            job(2, "smoke ${{ matrix.arch }} on ${{ matrix.os }}", "skipped"),
            "smoke amd64 on linux",
        ),
        (job(2, "${{ matrix.name }}", "skipped"), "smoke amd64"),
        (job(2, "plan", "success"), "Report red jobs / inside"),
    ],
    ids=[
        "a caller that never started hides the jobs inside it",
        "a cancelled template hides as a skipped one does",
        "a name of two templates hides by the text before the first",
        "a name that begins with a template hides every job",
        "a job that has not finished hides the jobs inside it",
    ],
)
def test_a_job_a_run_that_went_wrong_could_be_hiding_is_left(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    leg: dict[str, object],
    hidden: str,
) -> None:
    """A leg that did not start may be the job under another name (#3297)."""
    per_job.jobs([job(1, "bases", "failure"), leg])
    per_job.annotated(job_2=None)
    per_job.env["STUB_LIST"] = issues((42, f"red: {hidden} (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert [call for call in per_job.gh_calls() if "42" in call] == []


@pytest.mark.parametrize(
    ("leg", "gone"),
    [
        (job(2, "python (totals)", "skipped"), "python totals"),
        (job(2, "mutants", "success"), "mutants / rust"),
        (job(2, "smoke ${{ matrix.arch }}", "skipped"), "build amd64"),
    ],
    ids=[
        "a skipped job does not hide a job whose name only begins with its own",
        "a job that ran hides nothing",
        "a template does not hide a name that begins otherwise",
    ],
)
def test_a_job_no_leg_of_a_run_that_went_wrong_could_be_hiding_is_closed(
    per_job: PerJob,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    leg: dict[str, object],
    gone: str,
) -> None:
    """The run went wrong, and the job was still renamed or removed (#3297)."""
    per_job.jobs([job(1, "bases", "failure"), leg])
    per_job.env["STUB_LIST"] = issues((42, f"red: {gone} (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    comment = (
        f"Not in the run: {RUN} lists no job named `{gone}`; it was renamed or removed."
    )
    closed = ["issue", "close", "42", "--repo", REPO, "--comment", comment]
    assert per_job.gh_calls()[-1] == closed


def test_a_job_that_answered_is_green_whatever_else_failed(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One leg succeeded and one was skipped, beside a job that failed."""
    per_job.jobs([
        job(1, "plan", "failure"),
        job(2, "shard (1)", "success"),
        job(3, "shard (2)", "skipped"),
    ])
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == "red-check: opened 'red: plan (slsa)'; green: closed #42\n"


def test_red_since_and_runs_carry_per_issue(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each job's issue carries its own Red since and run count."""
    per_job.jobs([job(1, "a", "failure"), job(2, "b", "failure")])
    per_job.log(1, failing("mise run a", "a broke"))
    per_job.log(2, failing("mise run b", "b broke"))
    per_job.env["STUB_LIST"] = issues((41, "red: a (slsa)", previous(FIRST, 3)))
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = per_job.gh_calls()
    edit = next(c for c in calls if c[:3] == ["issue", "edit", "41"])
    assert f"- Red since: {FIRST}\n" in body_of(edit)
    assert "- Red runs: 4\n" in body_of(edit)
    b = per_job.made()["red: b (slsa)"]
    assert f"- Red since: {RUN}\n" in b
    assert "- Red runs: 1\n" in b


def test_unreadable_log_is_named(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A log the forge will not serve is named in the entry, not fatal."""
    stubbed.jobs([job(5, "drafts", "failure")])
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert (
        "_Log tail unknown: the log could not be read: GET"
        f" repos/{REPO}/actions/jobs/5/logs answered HTTP 410_"
    ) in body_of(stubbed.gh_calls()[-1])


def test_no_token_is_named(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No GH_TOKEN: named in the entry, not fatal, nothing requested."""
    del stubbed.env["GH_TOKEN"]
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert "GH_TOKEN is not set_" in body_of(stubbed.gh_calls()[-1])
    assert stubbed.seen == []


def test_log_is_read_without_gh(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log comes from the endpoint; gh never reads one."""
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    reads = [
        call
        for call in stubbed.gh_calls()
        if call[:2] == ["run", "view"]
        or (call[:1] == ["api"] and call[-1].endswith("/logs"))
    ]
    assert reads == []
    assert "caller-grant" in body_of(stubbed.gh_calls()[-1])


def test_token_never_reaches_the_blob_host(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The API read carries the token; the redirected read does not."""
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert stubbed.seen == [
        (f"/repos/{REPO}/actions/jobs/2/logs", f"Bearer {BEARER}"),
        ("/blob/2", None),
    ]


def red_of(legs: int) -> standing.Red:
    """Describe a red job with `legs` legs, for a body written without gh.

    Returns:
        What the body says beside the legs.

    """
    return standing.Red(WORKFLOW, "job", "main", RUN, FIRST, 2, legs)


# The body's entries, fence and size, without gh.
def red(entries: list[standing.Entry]) -> str:
    """Write a body for a run.

    Returns:
        The body.

    """
    return standing.body(red_of(len(entries)), entries)


def failed(number: int, url: str) -> standing.Job:
    """Build a failed job the module has read.

    Returns:
        The job, named for its number.

    """
    return standing.Job(number, f"job {number}", "completed", "failure", url, ())


def entry(number: int, tail: str) -> standing.Entry:
    """Build a red job's entry.

    Returns:
        The entry.

    """
    made = job(number, f"job {number}", "failure")
    url = decoded.as_str(made["html_url"], "url")
    return standing.Entry(
        failed(number, url),
        standing.Excerpt(tail, "step"),
    )


def test_two_outputs_give_two_excerpts() -> None:
    """Two red legs with different output give two excerpts, in order."""
    text = red([entry(1, "first tail"), entry(2, "second tail")])
    assert text.count("<summary>failing step: <code>step</code></summary>") == EXCERPTS
    assert text.index("### job 1") < text.index("first tail")
    assert text.index("first tail") < text.index("### job 2")
    assert text.index("### job 2") < text.index("second tail")


def test_backticks_cannot_close_the_fence() -> None:
    """A log line of three backticks sits inside a longer fence."""
    text = red([entry(1, "before\n```\nafter")])
    assert "\n\n````text\nbefore\n```\nafter\n````\n\n" in text


def test_long_body_drops_tails_from_the_last() -> None:
    """Over 60,000 characters, the last jobs' tails go first, said so."""
    tails = [entry(n, f"tail {n}\n" + "x" * 3990) for n in range(1, 21)]
    text = red(tails)
    assert len(text) < standing.BODY_LIMIT
    assert "tail 1\n" in text
    assert "tail 20\n" not in text
    match = re.search(r"Log tails dropped for the last (\d+) excerpt\(s\)", text)
    if match is None:
        pytest.fail("the dropped tails are not counted")
    dropped = int(typed_std.required(match, 1))
    assert (
        text.count("_Log tail dropped: the body would pass 60,000 characters._")
        == dropped
    )


def test_a_leg_that_ran_out_of_time_has_no_tail_to_drop() -> None:
    """Over the limit its entry stays, and only real excerpts are counted."""
    late = standing.Entry(failed(21, f"{RUN}/job/21"), standing.RanOut("a < b"))
    tails = [entry(n, f"tail {n}\n" + "x" * 3990) for n in range(1, 21)]
    text = red([*tails, late])
    assert len(text) < standing.BODY_LIMIT
    assert text.endswith(
        f"- [job 21]({RUN}/job/21): failure\n\nran out of time: a &lt; b\n"
    )
    dropped = text.count("_Log tail dropped: the body would pass 60,000 characters._")
    assert dropped
    assert f"Log tails dropped for the last {dropped} excerpt(s)" in text


def test_a_body_with_no_tail_says_none_was_dropped() -> None:
    """Findings past the limit, no excerpt in the body: no tail is counted."""
    late = standing.Entry(failed(1, f"{RUN}/job/1"), standing.RanOut(EXCEEDED))
    many = tuple(finding_records.Finding(1, "t", "", f"{n} " * 40) for n in range(MANY))
    text = standing.body(red_of(1), [late], finding_records.Findings(many, ()))
    assert len(text) < standing.BODY_LIMIT
    assert "finding(s) are not shown" in text
    assert "Log tails dropped" not in text


def test_recorded_log_shows_the_failing_step() -> None:
    """The endpoint's own answer: the step's 11 lines, no codes."""
    want = [
        (
            "[audit:bestpractices] $ git ls-files --error-unmatch"
            " .bestpractices.json > /dev/null 2>&1 || {"
        ),
        (
            "audit:bestpractices: monumental-archive/release-lab (bestpractices.dev"
            " project 14067): the published entry differs from .bestpractices.json:"
        ),
        "  osps_br_02_01: justification differs",
        "  osps_br_04_01: justification differs",
        "  release_notes: justification differs",
        "  repo_distributed: justification differs",
        "  repo_track: justification differs",
        (
            '  test_statement_coverage80: justification differs; status "Unmet" on'
            ' the site, "Met" in the file'
        ),
        "  re-enter the form from the file (docs/best-practices.md); the file is",
        "  the source, never edit it to match the site (#1536)",
        "[audit:bestpractices] ERROR task failed",
    ]
    log = (TESTDATA / "job-log" / "release-lab-136940475864.log").read_text()
    assert "\x1b[" in log
    cut = standing.tail(log)
    assert cut.step == "mise run audit:bestpractices"
    assert cut.text.splitlines() == want
    assert "\x1b" not in cut.text


def test_error_line_is_kept_unmarked() -> None:
    """A step's own error line and the two after it are all shown."""
    log = logged(
        "##[group]Run check",
        "check",
        "##[endgroup]",
        "##[error]x",
        "y",
        "z",
    )
    cut = standing.tail(log)
    assert cut.text.splitlines() == ["x", "y", "z"]
    assert cut.step == "check"


def test_step_own_group_keeps_what_follows() -> None:
    """A failing step's own group does not end its output."""
    log = logged(
        "##[group]Run build",
        "build",
        "  CI: true",
        "##[endgroup]",
        "before",
        "##[group]Inner",
        "inside",
        "##[endgroup]",
        "after",
        "##[error]Process completed with exit code 2.",
        "##[group]Run next",
        "next",
        "##[endgroup]",
        "Post job cleanup.",
    )
    assert standing.tail(log).text.splitlines() == [
        "before",
        "##[group]Inner",
        "inside",
        "##[endgroup]",
        "after",
    ]


def test_long_step_shows_its_last_two_hundred() -> None:
    """A 300-line step shows its last 200 under the count of the rest."""
    out = [f"out {n}" for n in range(300)]
    log = logged(
        "##[group]Run long",
        "long",
        "##[endgroup]",
        *out,
        "##[error]Process completed with exit code 1.",
    )
    cut = standing.tail(log).text.splitlines()
    assert cut[0] == "(100 earlier lines not shown)"
    assert cut[1:] == out[100:]


def test_long_lines_keep_twelve_thousand() -> None:
    """Output past 12,000 characters keeps its last whole lines."""
    out = ["w" * 199 for _ in range(100)]
    log = logged(
        "##[group]Run wide",
        "wide",
        "##[endgroup]",
        *out,
        "##[error]Process completed with exit code 1.",
    )
    cut = standing.tail(log).text.splitlines()
    assert cut[0] == "(40 earlier lines not shown)"
    assert cut[1:] == out[40:]


def test_no_error_shows_the_last_sixty() -> None:
    """A log with no error line shows its last 60, no colour codes."""
    lines = [f"\x1b[36mline {n}\x1b[0m" for n in range(100)]
    cut = standing.tail(logged(*lines))
    assert cut.step is None
    assert cut.text.splitlines() == [f"line {n}" for n in range(40, 100)]


def test_error_without_a_step_shows_the_last_sixty() -> None:
    """An error with no step marker before it keeps the last-lines rule."""
    lines = [f"line {n}" for n in range(99)]
    cut = standing.tail(logged(*lines, "##[error]boom"))
    assert cut.step is None
    assert len(cut.text.splitlines()) == standing.TAIL_LINES


def test_tail_is_at_most_four_thousand() -> None:
    """A tail longer than 4,000 characters keeps its last whole lines."""
    width = 199
    cut = standing.tail(logged(*["y" * width for _ in range(60)])).text
    assert len(cut) <= standing.TAIL_CHARS
    assert cut.splitlines() == ["y" * width] * 20


def records(directory: Path, *found: finding_records.Finding) -> None:
    """Write each finding in its leg's file, as the hand-off lays it out.

    The record is belt/findings.py's own encoding, so the report reads
    what the writer writes.
    """
    for f in found:
        leg = directory / str(f.leg)
        leg.mkdir(parents=True, exist_ok=True)
        with (leg / "a.jsonl").open("a") as out:
            out.write(findings.record(f.task, f.subject, f.message, f.detail) + "\n")


def red_job(number: int, tail: standing.Excerpt | None) -> standing.Entry:
    """Build a red job's entry with a given excerpt.

    Returns:
        The entry.

    """
    url = f"https://github.com/{REPO}/actions/runs/{RUN_ID}/job/{number}"
    job_of = failed(number, url)
    return standing.Entry(job_of, tail or standing.Unread("the log could not be read"))


DENY = finding_records.Finding(
    1,
    "audit:deny",
    "chrono@0.4.45",
    "RUSTSEC-2026-0543 is undecided",
    ("reached through object_store 0.14.2",),
)
SPELL = finding_records.Finding(1, "lint:typos", "README.md", "a word is misspelt")
LOOSE = finding_records.Finding(1, "audit:deny", "", "a pin is loose")


class FindingsBody:
    """The body written from the run's findings files (#1890)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give each row a findings directory."""
        self.dir = Path(str(tmp_path)) / "findings"

    def red(
        self,
        entries: list[standing.Entry],
        previous: str | None = None,
    ) -> str:
        """Write a body from this row's findings files.

        Returns:
            The body.

        """
        before = None if previous is None else standing.Issue(42, previous)
        return standing.body(
            red_of(len(entries)),
            entries,
            finding_records.read_findings(self.dir),
            standing.seen_hashes(before),
        )


@pytest.fixture
def findings_body(tmp_path: Path) -> FindingsBody:
    """Give each row its own FindingsBody.

    Returns:
        The row's FindingsBody.

    """
    return FindingsBody(tmp_path)


def test_two_tasks_give_two_sections_with_counts(findings_body: FindingsBody) -> None:
    """Two tasks' records: one `###` per task, in name order, counted."""
    records(findings_body.dir, SPELL, DENY, LOOSE)
    text = findings_body.red([red_job(1, standing.Excerpt("out", "step"))])
    assert "## Findings\n" in text
    assert "### audit:deny (2)\n" in text
    assert "### lint:typos (1)\n" in text
    assert text.index("### audit:deny") < text.index("### lint:typos")
    assert text.index("## Findings") < text.index("## Red legs")
    assert "- chrono@0.4.45: RUSTSEC-2026-0543 is undecided\n" in text
    assert "- a pin is loose\n" in text
    assert (
        "  <details><summary>detail</summary>\n\n"
        "  ```text\n  reached through object_store 0.14.2\n  ```\n\n"
        "  </details>\n"
    ) in text
    last = text.splitlines()[-1]
    assert re.search(
        r"^<!-- findings: [0-9a-f]{16} [0-9a-f]{16} [0-9a-f]{16} -->$", last
    )


def test_a_hash_in_the_previous_body_is_still_red(findings_body: FindingsBody) -> None:
    """One of three hashes carried: one still red, two new."""
    third = finding_records.Finding(1, "audit:deny", "time@0.3.0", "RUSTSEC-2026-0001")
    records(findings_body.dir, DENY, LOOSE, third)
    before = f"...\n<!-- findings: 0123456789abcdef {standing.digest(LOOSE)} -->"
    text = findings_body.red([red_job(1, None)], before)
    section = text[text.index("### audit:deny (3)") : text.index("## Red legs")]
    new, still = section.split("#### Still red")
    assert "#### New in this run" in new
    assert new.count("\n- ") == NEW
    assert "- chrono@0.4.45:" in new
    assert "- time@0.3.0:" in new
    assert still.count("\n- ") == 1
    assert "- a pin is loose" in still


def test_no_previous_line_makes_every_finding_new(findings_body: FindingsBody) -> None:
    """A previous body with no findings line: every finding is new."""
    records(findings_body.dir, DENY, LOOSE)
    text = findings_body.red([red_job(1, None)], previous(FIRST, 1))
    assert "#### New in this run" in text
    assert "#### Still red" not in text


def test_a_leg_with_a_record_points_and_shows_its_output(
    findings_body: FindingsBody,
) -> None:
    """A leg with a record points above; both show their output."""
    records(findings_body.dir, DENY)
    text = findings_body.red([entry(1, "denied"), entry(2, "grant missing")])
    first = text[text.index("### job 1") : text.index("### job 2")]
    second = text[text.index("### job 2") :]
    assert "Its findings are above, under <code>audit:deny</code>." in first
    assert "```text\ndenied\n```" in first
    assert "No finding was recorded" not in first
    assert "_No finding was recorded._" in second
    assert "```text\ngrant missing\n```" in second


def test_legs_share_an_excerpt_only_with_the_same_tasks(
    findings_body: FindingsBody,
) -> None:
    """One output, three legs: the leg whose findings are another task's is apart."""
    records(
        findings_body.dir,
        finding_records.Finding(1, "lint:a", "x", "m"),
        finding_records.Finding(2, "lint:b", "x", "m"),
        finding_records.Finding(3, "lint:a", "x", "m"),
    )
    text = findings_body.red([entry(n, "same") for n in (1, 2, 3)])
    assert "### lint:a (1)\n" in text
    first = text[text.index("### job 1") : text.index("### job 2")]
    assert first.startswith("### job 1 and 1 more leg\n")
    assert "- [job 3](" in first
    assert "Their findings are above, under <code>lint:a</code>." in first
    second = text[text.index("### job 2") :]
    assert "Its findings are above, under <code>lint:b</code>." in second


def test_a_malformed_line_is_counted(findings_body: FindingsBody) -> None:
    """Lines that are not a record are counted in the body, not fatal."""
    records(findings_body.dir, DENY)
    with (findings_body.dir / "1" / "a.jsonl").open("a") as out:
        out.write("not json\n")
        out.write('{"v": 1, "task": "t", "subject": "", "message": "m"}\n')
        out.write(
            '{"v": 2, "task": "t", "subject": "", "message": "m", "detail": []}\n'
        )
        out.write("\n")
    (findings_body.dir / "1" / "b.jsonl").write_bytes(b"\x80\n")
    found = finding_records.read_findings(findings_body.dir)
    assert found.records == (DENY,)
    assert found.refused == (
        "1/a.jsonl:2: Expecting value: line 1 column 1 (char 0)",
        (
            "1/a.jsonl:3: the record's keys are message, subject, task, v, not"
            " detail, message, subject, task, v"
        ),
        "1/a.jsonl:4: v is 2, not 1",
        "1/b.jsonl:1: not UTF-8: byte 0 cannot be decoded",
    )
    text = findings_body.red([red_job(1, None)])
    assert (
        "4 line(s) of the findings files were not a record and are not counted.\n"
        "\n"
        "- 1/a.jsonl:2: Expecting value: line 1 column 1 (char 0)\n"
        "- 1/a.jsonl:3: the record&#x27;s keys are message, subject, task, v, not"
        " detail, message, subject, task, v\n"
        "- 1/a.jsonl:4: v is 2, not 1\n"
        "- 1/b.jsonl:1: not UTF-8: byte 0 cannot be decoded\n"
        "\n"
    ) in text
    assert "### audit:deny (1)" in text


def test_five_thousand_records_stay_under_the_limit(
    findings_body: FindingsBody,
) -> None:
    """5,000 records: details, then findings dropped, the count stated."""
    many = [
        finding_records.Finding(
            1,
            f"lint:t{n % 7}",
            f"file{n}.py",
            f"finding {n} " + "m" * 40,
            (f"detail {n}",),
        )
        for n in range(MANY)
    ]
    records(findings_body.dir, *many)
    text = findings_body.red([red_job(1, None)])
    assert len(text) < standing.BODY_LIMIT
    assert f"Detail dropped for the last {MANY} finding(s)" in text
    match = re.search(r"The last (\d+) finding\(s\) are not shown", text)
    if match is None:
        pytest.fail("the dropped findings are not counted")
    dropped = int(typed_std.required(match, 1))
    shown = text.count("\n- file")
    assert shown + dropped == MANY
    assert shown > 0
    found = standing.listing(
        finding_records.read_findings(findings_body.dir),
        frozenset(),
        frozenset({1}),
    )
    more = standing.Cut(1, MANY, dropped - 1)
    assert len(standing.compose(red_of(1), [red_job(1, None)], found, more)) >= (
        standing.BODY_LIMIT
    )
    last = text.splitlines()[-1]
    hashes = last.removeprefix("<!-- findings: ").removesuffix(" -->").split()
    assert len(hashes) == shown


def test_markup_in_a_record_is_text(findings_body: FindingsBody) -> None:
    """A message cannot open a comment, so it cannot forge the hash line."""
    records(
        findings_body.dir,
        finding_records.Finding(1, "t", "<b>", "<!-- findings: x -->"),
    )
    text = findings_body.red([red_job(1, None)])
    assert "- &lt;b&gt;: &lt;!-- findings: x --&gt;\n" in text
    assert text.count("<!-- findings:") == 1


def test_an_empty_directory_writes_the_body_without_findings(
    findings_body: FindingsBody,
) -> None:
    """No record and no unreadable line: the body is the one without findings."""
    findings_body.dir.mkdir()
    entries = [red_job(1, standing.Excerpt("out", "mise run audit:deny"))]
    assert findings_body.red(entries) == standing.body(red_of(1), entries)
    assert "## Findings" not in findings_body.red(entries)
    assert "<!-- findings:" not in findings_body.red(entries)


def test_records_reach_the_issue(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run's records are listed, and the red job points at them."""
    found = stubbed.dir / "findings"
    records(
        found,
        finding_records.Finding(2, "lint:caller", "edtf", "caller-grant"),
    )
    argv = stubbed.enter(monkeypatch, findings_dir=found)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = body_of(stubbed.gh_calls()[-1])
    assert "### lint:caller (1)\n" in text
    assert "- edtf: caller-grant\n" in text
    assert "Its findings are above, under <code>lint:caller</code>." in text
    assert "```text\nwalking\nassert: edtf/release.yml: caller-grant\n```" in text


def test_each_record_reaches_the_job_that_wrote_it(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two legs of `a`, one of `b`, one task and one output: each its own."""
    stubbed.jobs([
        job(1, "a (1)", "failure"),
        job(2, "a (2)", "failure"),
        job(3, "b", "failure"),
    ])
    for number in (1, 2, 3):
        stubbed.log(number, failing("mise run lint:all", "broke"))
    found = stubbed.dir / "findings"
    records(
        found,
        finding_records.Finding(1, "lint:all", "1.py", "of the first leg"),
        finding_records.Finding(2, "lint:all", "2.py", "of the second leg"),
        finding_records.Finding(3, "lint:all", "3.py", "of the other job"),
    )
    argv = stubbed.enter(monkeypatch, findings_dir=found)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    made = {
        c[5]: body_of(c) for c in stubbed.gh_calls() if c[:2] == ["issue", "create"]
    }
    a, b = made["red: a (slsa)"], made["red: b (slsa)"]
    assert "### lint:all (2)\n" in a
    assert "- 1.py: of the first leg\n" in a
    assert "- 2.py: of the second leg\n" in a
    assert "of the other job" not in a
    assert "### lint:all (1)\n" in b
    assert "- 3.py: of the other job\n" in b
    assert "3.py" not in a


MUTATE = "mise run audit:mutants"
TOTAL = 'python -I "${CANON_PATH:?}" mutation-totals "${SUMMARIES}" python'


def test_a_totals_leg_and_its_shards_are_one_issue(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A red shard and its red totals: one issue, both tasks' findings (#2865)."""
    per_job.jobs([
        job(1, "mutants / python (shard 1)", "failure"),
        job(2, "mutants / python (totals)", "failure"),
    ])
    per_job.log(1, failing(MUTATE, "a.py:3 survived"))
    totals = "across 1 shards: 3 mutants, 2 killed, 1 survived, 0 excluded"
    per_job.log(2, failing(TOTAL, totals))
    found = per_job.dir / "findings"
    records(
        found,
        finding_records.Finding(1, "audit:mutants", "python", "a.py:3 survived"),
        finding_records.Finding(2, "mutation-totals", "python", totals),
    )
    argv = per_job.enter(monkeypatch, findings_dir=found, workflow="mutation-tests")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    made = per_job.made()
    assert list(made) == ["red: mutants / python (mutation-tests)"]
    text = made["red: mutants / python (mutation-tests)"]
    assert "### audit:mutants (1)\n" in text
    assert "- python: a.py:3 survived\n" in text
    assert "### mutation-totals (1)\n" in text
    assert f"- python: {totals}\n" in text
    leg = text[text.index("### mutants / python (totals)\n") :]
    assert "Its findings are above, under <code>mutation-totals</code>." in leg


def test_a_totals_leg_red_alone_has_its_finding(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every shard green and the totals red: the finding is the job's (#2865)."""
    per_job.jobs([
        job(1, "mutants / python (shard 1)", "success"),
        job(2, "mutants / python (totals)", "failure"),
    ])
    empty = "no shard mutated anything — across 1 shards, 0 mutants"
    per_job.log(2, failing(TOTAL, empty))
    found = per_job.dir / "findings"
    records(found, finding_records.Finding(2, "mutation-totals", "python", empty))
    argv = per_job.enter(monkeypatch, findings_dir=found, workflow="mutation-tests")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = per_job.made()["red: mutants / python (mutation-tests)"]
    assert f"- python: {empty}\n" in text
    assert "_This job's red legs recorded no finding._" not in text
    assert "_No finding was recorded._" not in text


def test_without_the_flag_no_findings_are_read(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `--findings`: the body has no findings section."""
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert "## Findings" not in body_of(stubbed.gh_calls()[-1])


def test_each_argument_is_required(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No arguments: a usage error naming all three, never a report."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", [TASK])
    with pytest.raises(SystemExit) as ended:
        standing.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt standing-issue: error: the following arguments are required:"
        " --workflow, --run-id, --ref"
    )


def test_no_repository_is_named(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GITHUB_REPOSITORY unset: a finding, exit 2, gh never called."""
    argv = stubbed.enter(monkeypatch)
    monkeypatch.delenv("GITHUB_REPOSITORY")
    status = reported(argv)
    out, err = capfd.readouterr()
    assert (status, out) == (2, "")
    assert err == f"{TASK}: GITHUB_REPOSITORY must be set\n"
    assert stubbed.gh_calls() == []


def test_the_default_branch_is_asked_when_the_event_names_none(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scheduled run's event names no branch: the repository answers."""
    stubbed.env["STUB_DEFAULT"] = "main"
    argv = stubbed.enter(monkeypatch, default="")
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    calls = stubbed.gh_calls()
    assert calls[:-1] == [
        ["api", f"repos/{REPO}", "--jq", ".default_branch"],
        JOBS,
        LIST,
        LIST,
    ]
    assert calls[-1][:2] == ["issue", "create"]


@pytest.mark.parametrize(
    ("server", "run"),
    [
        ("https://ghe.example", f"https://ghe.example/{REPO}/actions/runs/{RUN_ID}"),
        (None, RUN),
    ],
)
def test_the_run_is_named_on_its_server(
    stubbed: Stubbed,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    server: str | None,
    run: str,
) -> None:
    """GITHUB_SERVER_URL names the run's host; github.com when unset."""
    argv = stubbed.enter(monkeypatch)
    if server is None:
        monkeypatch.delenv("GITHUB_SERVER_URL")
    else:
        monkeypatch.setenv("GITHUB_SERVER_URL", server)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert f"- Latest red run: {run}\n" in body_of(stubbed.gh_calls()[-1])


def test_a_failed_read_with_nothing_on_stderr_says_so(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read that fails and says nothing is named as saying nothing."""
    stubbed.env["STUB_LIST_FAIL"] = " "
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert (
        err == f"{TASK}: gh issue list failed (exit 1): no output; nothing was filed\n"
    )


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ({}, "the answer is not a list"),
        ([5], "issue 0 is not an object"),
        ([{"number": "1"}], "issue 0: number is not an integer"),
        ([{"number": 1, "title": 2}], "issue 0: title is not a string"),
        ([{"number": 1, "title": "t", "body": 3}], "issue 0: body is not a string"),
        (
            [{"number": 1, "title": "t", "body": "", "labels": {}}],
            "issue 0: labels is not a list",
        ),
        (
            [{"number": 1, "title": "t", "body": "", "labels": [3]}],
            "issue 0: label is not an object",
        ),
        (
            [{"number": 1, "title": "t", "body": "", "labels": [{"name": 4}]}],
            "issue 0: label name is not a string",
        ),
    ],
)
def test_a_listing_that_is_not_issues_is_named(
    stubbed: Stubbed,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    answer: object,
    why: str,
) -> None:
    """Each field the listing gets wrong is named, and nothing is filed."""
    stubbed.env["STUB_LIST"] = json.dumps(answer)
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert stubbed.gh_calls() == [JOBS, LIST]
    assert err == (
        f"{TASK}: gh issue list answered something that is not a list of issues:"
        f" {why}; nothing was filed\n"
    )


GOOD_JOB = job(1, "plan", "success")


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ([], "job 0 is not an object"),
        ({**GOOD_JOB, "id": "1"}, "job 0: id is not an integer"),
        ({**GOOD_JOB, "name": 2}, "job 0: name is not a string"),
        ({**GOOD_JOB, "status": 3}, "job 0: status is not a string"),
        ({**GOOD_JOB, "conclusion": 4}, "job 0: conclusion is not a string"),
        ({**GOOD_JOB, "html_url": 5}, "job 0: html_url is not a string"),
    ],
)
def test_a_job_list_that_is_not_jobs_is_named(
    stubbed: Stubbed,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    line: object,
    why: str,
) -> None:
    """Each field a listed job gets wrong is named, and nothing is read."""
    stubbed.env["STUB_JOBS"] = json.dumps(line)
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == standing.EXIT_ERROR
    assert stubbed.gh_calls() == [JOBS]
    assert (
        err == f"{TASK}: the run's job list is not a list of jobs: {why};"
        " nothing was filed\n"
    )


def test_the_job_list_is_read_past_a_blank_line(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every job is read, an unfinished one with no conclusion."""
    stubbed.env["STUB_JOBS"] = "\n\n".join(
        json.dumps(j) for j in [job(1, "plan", "success"), SELF]
    )
    stubbed.enter(monkeypatch)
    assert standing.jobs(REPO, RUN_ID) == [
        standing.Job(
            1,
            "plan",
            "completed",
            "success",
            f"{RUN}/job/1",
            (),
        ),
        standing.Job(9, "Report red jobs", "in_progress", None, f"{RUN}/job/9", ()),
    ]


def test_a_listed_issue_without_a_body_or_labels() -> None:
    """A body the forge leaves null is "", and no labels are none."""
    assert standing.labelled(
        {"number": 3, "title": "t", "body": None}, 0
    ) == standing.Issue(3, "", "t", frozenset())


def test_the_report_says_what_it_did(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each thing done is named, in order, one after another."""
    per_job.jobs([
        job(1, "a", "success"),
        job(2, "b", "failure"),
        job(3, "c", "cancelled"),
        job(4, "d", "cancelled"),
    ])
    per_job.log(2, failing("mise run b", "b broke"))
    per_job.annotated(job_3="by-hand", job_4="by-hand")
    per_job.env["STUB_LIST"] = issues(
        (41, "red: a (slsa)", previous(FIRST, 1)),
        (42, "red: b (slsa)", previous(FIRST, 1)),
    )
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == (
        "red-check: updated #42 (2 red runs); green: closed #41; neither red nor"
        " green: c, d\n"
    )


def test_a_person_s_issue_does_not_stop_the_closing(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An issue that is not a red-check's is passed over, never the end."""
    per_job.jobs([job(1, "a", "success")])
    both: list[object] = [
        *listed((40, "a question", "")),
        *listed((41, "red: a (slsa)", previous(FIRST, 1))),
    ]
    per_job.env["STUB_LIST"] = json.dumps(both)
    argv = per_job.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    comment = f"Green: {RUN} ran every leg of this job green or skipped."
    closed = ["issue", "close", "41", "--repo", REPO, "--comment", comment]
    assert per_job.gh_calls() == [JOBS, LIST, closed]


def test_a_finding_the_last_body_showed_is_still_red(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The open issue's hashes are read back: its finding is still red."""
    finding = finding_records.Finding(2, "lint:caller", "edtf", "caller-grant")
    found = stubbed.dir / "findings"
    records(found, finding)
    before = f"{previous(FIRST, 1)}<!-- findings: {standing.digest(finding)} -->"
    stubbed.env["STUB_LIST"] = issues((42, TITLE, before))
    argv = stubbed.enter(monkeypatch, findings_dir=found)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    text = body_of(stubbed.gh_calls()[2])
    assert "#### Still red\n\n- edtf: caller-grant\n" in text
    assert "#### New in this run" not in text


def test_carried_without_lines_or_a_count() -> None:
    """An earlier body without the lines; one counted none before."""
    assert standing.carried(standing.Issue(1, "no lines"), RUN) == (
        "unknown: not in the previous body",
        1,
    )
    assert standing.carried(standing.Issue(1, previous(FIRST, 0)), RUN) == (FIRST, 1)


@pytest.mark.parametrize(
    ("title", "named"),
    [
        ("red: x (slsa)", "x"),
        ("red:  (slsa)", None),
        ("red: (slsa)", None),
        ("red: x (records)", None),
        ("green: x (slsa)", None),
    ],
)
def test_a_title_names_a_job(title: str, named: str | None) -> None:
    """A title names a job only with one between its prefix and suffix."""
    assert standing.titled_job(title, WORKFLOW) == named


@pytest.mark.parametrize(
    ("lines", "shown"),
    [
        (["a" * 5999, "b" * 6000], "a" * 5999 + "\n" + "b" * 6000),
        (["a" * 6000, "b" * 6000], "(1 earlier lines not shown)\n" + "b" * 6000),
    ],
)
def test_output_of_twelve_thousand_is_whole(lines: list[str], shown: str) -> None:
    """12,000 characters, line breaks counted, are kept; one more is not."""
    assert standing.ending(lines) == shown


def test_a_tail_of_four_thousand_is_whole() -> None:
    """4,000 characters exactly are kept whole."""
    lines = ["x" * 1999, "y" * 2000]
    assert standing.last_lines(lines) == standing.Excerpt(
        "x" * 1999 + "\n" + "y" * 2000
    )


@pytest.mark.parametrize(
    ("text", "fence"),
    [("plain", "```"), ("a``b", "```"), ("x ````", "`````")],
)
def test_the_fence_outruns_every_run(text: str, fence: str) -> None:
    """At least three backticks, and one more than the longest run."""
    assert standing.fenced(text) == f"{fence}text\n{text}\n{fence}"


@pytest.mark.parametrize(
    ("lines", "cut"),
    [
        (
            ["##[group]Run x", "##[error]boom"],
            standing.Excerpt("boom", "x"),
        ),
        (
            ["##[group]Run x", "out", "##[error]e"],
            standing.Excerpt("out\ne", "x"),
        ),
        (
            ["##[group]Run x", "##[endgroup]", "out", "##[error]e"],
            standing.Excerpt("out\ne", "x"),
        ),
        (
            [
                "##[group]Run x",
                "x",
                "##[endgroup]",
                "a",
                "##[error]Process completed with exit code 1.",
                "Process completed with exit code 1.",
                "b",
            ],
            standing.Excerpt("a\nProcess completed with exit code 1.\nb", "x"),
        ),
        (
            ["##[error]boom", "##[group]Run later"],
            standing.Excerpt("##[error]boom\n##[group]Run later"),
        ),
    ],
)
def test_the_step_is_read_from_its_markers(
    lines: list[str], cut: standing.Excerpt
) -> None:
    """The markers' edges: a group with no command, none, one ending at once."""
    assert standing.tail(logged(*lines)) == cut


def test_a_log_that_is_not_utf8_is_shown(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A byte that is not UTF-8 is shown as its escape, never fatal."""
    (stubbed.logs / "2.log").write_bytes(b"\xff boom\n")
    argv = stubbed.enter(monkeypatch)
    status = reported(argv)
    err = capfd.readouterr().err
    assert status == 0, err
    assert "```text\n\\xff boom\n```" in body_of(stubbed.gh_calls()[-1])


@pytest.mark.parametrize(
    ("given", "api"),
    [
        (None, "https://api.github.com"),
        ("https://ghe.example/api/v3/", "https://ghe.example/api/v3"),
        ("https://ghe.example/X/", "https://ghe.example/X"),
    ],
)
def test_the_log_is_asked_of_the_api(
    monkeypatch: pytest.MonkeyPatch, given: str | None, api: str
) -> None:
    """GITHUB_API_URL, or api.github.com; its headers; a failure named."""
    asked: list[urllib.request.Request] = []

    def refused(request: urllib.request.Request, timeout: int) -> None:
        asked.append(request)
        assert timeout == standing.LOG_TIMEOUT
        raise answers.NoAnswerError(request.full_url, "down")

    if given is None:
        monkeypatch.delenv("GITHUB_API_URL", raising=False)
    else:
        monkeypatch.setenv("GITHUB_API_URL", given)
    monkeypatch.setenv("GH_TOKEN", BEARER)
    monkeypatch.setattr(answers, "answered", refused)
    path = f"repos/{REPO}/actions/jobs/7/logs"
    with pytest.raises(standing.StandingIssueError) as failed:
        standing.job_log(REPO, 7)
    assert str(failed.value) == f"GET {path} failed: down"
    [request] = asked
    assert request.full_url == f"{api}/{path}"
    assert dict(request.header_items()) == {
        "Accept": "application/vnd.github+json",
        "X-github-api-version": "2022-11-28",
        "Authorization": f"Bearer {BEARER}",
    }
    assert request.unredirected_hdrs == {"Authorization": f"Bearer {BEARER}"}


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("hangup", "Remote end closed connection without response"),
        ("cut", "IncompleteRead(2 bytes read, 1 more expected)"),
    ],
)
def test_a_log_whose_connection_drops_is_named(
    monkeypatch: pytest.MonkeyPatch, path: str, why: str
) -> None:
    """Closed unanswered, or partway through the log: the read named (#2803)."""
    monkeypatch.setenv("GH_TOKEN", BEARER)
    with dropping_host.serving() as origin:
        monkeypatch.setenv("GITHUB_API_URL", f"{origin}/{path}")
        with pytest.raises(standing.StandingIssueError) as failed:
            standing.job_log(REPO, 7)
    assert str(failed.value) == f"GET repos/{REPO}/actions/jobs/7/logs failed: {why}"


def test_a_log_that_is_no_response_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """What answered is not an HTTP response: the read named, never fatal."""
    monkeypatch.setenv("GH_TOKEN", BEARER)
    monkeypatch.setenv("GITHUB_API_URL", "https://api.invalid")
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", support.answers_none)
    path = f"repos/{REPO}/actions/jobs/7/logs"
    with pytest.raises(standing.StandingIssueError) as failed:
        standing.job_log(REPO, 7)
    assert str(failed.value) == (
        f"GET {path} failed: https://api.invalid/{path} answered NoneType,"
        " not an HTTP response"
    )


OWN = finding_records.Finding(1, "lint:a", "x.py", "first\nline", ("d1", "d2"))
KNOWN = finding_records.Finding(1, "lint:a", "", "second", ("d3",))
STRAY = finding_records.Finding(1, "audit:b", "", "loose")
LISTING = standing.Listing(
    (
        standing.Listed(OWN, new=True),
        standing.Listed(KNOWN, new=False),
        standing.Listed(STRAY, new=True),
    ),
    {1: frozenset({"lint:a", "audit:b"})},
    ("1/a.jsonl:2: v is 2, not 1", "b.jsonl: <Is a directory>"),
)


def test_a_body_with_every_part() -> None:
    """Each part of a body, in order, with a tail and two details cut."""
    entries = [
        red_job(1, standing.Excerpt("out", "step")),
    ]
    text = standing.compose(red_of(1), entries, LISTING, standing.Cut(1, 2, 0))
    limit = "the body would pass 60,000 characters."
    hashes = f"{standing.digest(OWN)} {standing.digest(KNOWN)} {standing.digest(STRAY)}"
    assert (
        text
        == f"""\
The job **job** of slsa on main ended
its latest run with 1 of its 1 leg red. Every
red run replaces this body; the next run that finds this job green,
renamed or removed closes this issue; a run that went wrong leaves it
where this job may never have started.

- Latest red run: {RUN}
- Red since: {FIRST}
- Red runs: 2

Log tails dropped for the last 1 excerpt(s): {limit}

Detail dropped for the last 2 finding(s): {limit}

## Findings

2 line(s) of the findings files were not a record and are not counted.

- 1/a.jsonl:2: v is 2, not 1
- b.jsonl: &lt;Is a directory&gt;

### lint:a (2)

#### New in this run

- x.py: first line

  <details><summary>detail</summary>

  ```text
  d1
  d2
  ```

  </details>

#### Still red

- second

### audit:b (1)

#### New in this run

- loose

## Red legs

### job 1

- [job 1]({RUN}/job/1): failure

Its findings are above, under <code>audit:b</code>, <code>lint:a</code>.

<details><summary>log tail</summary>

_Log tail dropped: {limit}_

</details>

<!-- findings: {hashes} -->"""
    )


def test_a_body_that_cuts_findings_says_so() -> None:
    """Findings cut from the end, their hashes with them, and said so."""
    entries = [red_job(1, standing.Excerpt("out", "step"))]
    text = standing.compose(red_of(1), entries, LISTING, standing.Cut(0, 1, 1))
    limit = "the body would pass 60,000 characters."
    assert text.split("\n## Findings\n")[0].splitlines()[10:] == [
        f"Detail dropped for the last 1 finding(s): {limit}",
        "",
        f"The last 1 finding(s) are not shown: {limit}",
    ]
    assert "  d3\n" in text
    assert "loose" not in text
    assert (
        text.splitlines()[-1]
        == f"<!-- findings: {standing.digest(OWN)} {standing.digest(KNOWN)} -->"
    )


def test_a_body_that_cuts_reasons_says_so() -> None:
    """The reasons cut from the end, said after the head the body keeps."""
    entries = [red_job(1, standing.Excerpt("out", "step"))]
    whole = standing.compose(red_of(1), entries, LISTING, standing.Cut())
    text = standing.compose(red_of(1), entries, LISTING, standing.Cut(reasons=1))
    limit = "the body would pass 60,000 characters."
    head = text.split("\n## Findings\n")[0].splitlines()
    assert head[:10] == whole.splitlines()[:10]
    assert head[10:] == [
        f"Reasons dropped for the last 1 line(s) that are not a record: {limit}",
    ]


def test_the_hash_is_of_the_task_subject_and_message() -> None:
    """The hash an open issue carries: of the text as UTF-8, detail apart."""
    found = finding_records.Finding(1, "lint:typos", "café.md", "naïve", ("seen",))
    assert standing.digest(found) == "f247ff536e858ae5"


def test_the_seen_hashes_are_the_last_findings_line_s() -> None:
    """Only the hashes, and only the previous body's last findings line's."""
    body = "<!-- findings: 0a 0b -->\ntext\n<!-- findings: 1a 1b -->\n"
    assert standing.seen_hashes(standing.Issue(1, body)) == frozenset({"1a", "1b"})


def test_no_finding_of_its_own_is_said() -> None:
    """The run's findings are not this job's: the section says so."""
    assert (
        standing.findings_section(standing.Listing((), {}, ()), 0, 0, 0)
        == """\
## Findings

_This job's red legs recorded no finding._
"""
    )


def legs(count: int, tail: standing.Excerpt, *tasks: str) -> standing.Legs:
    """Group `count` red legs over one excerpt, each with findings of `tasks`.

    Returns:
        The group.

    """
    return standing.Legs(
        tuple(red_job(n, tail).job for n in range(1, count + 1)),
        tail,
        frozenset(tasks),
    )


def test_legs_with_their_findings_and_a_silent_step() -> None:
    """Three legs: `Their` findings, both tasks named, nothing printed."""
    tail = standing.Excerpt("", "a step")
    assert (
        standing.legs_entry(legs(3, tail, "t1", "t2"), drop=False)
        == f"""\
### job 1 and 2 more legs

- [job 1]({RUN}/job/1): failure
- [job 2]({RUN}/job/2): failure
- [job 3]({RUN}/job/3): failure

Their findings are above, under <code>t1</code>, <code>t2</code>.

<details><summary>failing step: <code>a step</code></summary>

```text
(the step printed nothing)
```

</details>
"""
    )


def test_legs_without_a_finding_or_a_log() -> None:
    """Two legs, an empty log, findings read but none recorded."""
    assert (
        standing.legs_entry(legs(2, standing.Excerpt("")), drop=False)
        == f"""\
### job 1 and 1 more leg

- [job 1]({RUN}/job/1): failure
- [job 2]({RUN}/job/2): failure

_No finding was recorded._

<details><summary>log tail</summary>

```text
(the log is empty)
```

</details>
"""
    )


def test_a_body_of_sixty_thousand_is_over_the_limit() -> None:
    """60,000 characters exactly drop the tail; one fewer keeps it."""
    base = len(red([entry(1, "x")]))
    under = red([entry(1, "x" * (standing.BODY_LIMIT - base))])
    assert len(under) == standing.BODY_LIMIT - 1
    at = red([entry(1, "x" * (standing.BODY_LIMIT - base + 1))])
    assert "_Log tail dropped" in at
    assert len(at) < standing.BODY_LIMIT


def test_legs_alone_past_the_limit_cut_no_findings() -> None:
    """Every tail dropped and still over: no finding is said to be cut."""
    entries = [
        standing.Entry(red_job(n, None).job, standing.Unread(f"unread {n}"))
        for n in range(600)
    ]
    text = red(entries)
    assert "Log tails dropped for the last 600 excerpt(s)" in text
    assert "Detail dropped" not in text
    assert "are not shown" not in text
    assert "Reasons dropped" not in text


def test_details_are_cut_only_as_far_as_needed(
    findings_body: FindingsBody,
) -> None:
    """Some details dropped, the fewest that fit; the rest kept."""
    many = [
        finding_records.Finding(1, "lint:t", f"f{n}", "m", ("d" * 600,))
        for n in range(100)
    ]
    records(findings_body.dir, *many)
    entries = [red_job(1, None)]
    text = findings_body.red(entries)
    match = re.search(r"Detail dropped for the last (\d+) finding\(s\)", text)
    if match is None:
        pytest.fail("the dropped details are not counted")
    cut = int(typed_std.required(match, 1))
    assert 0 < cut < len(many)
    assert len(text) < standing.BODY_LIMIT
    assert text.count("<summary>detail</summary>") == len(many) - cut
    found = standing.listing(
        finding_records.read_findings(findings_body.dir),
        frozenset(),
        frozenset({1}),
    )
    fewer = standing.compose(red_of(1), entries, found, standing.Cut(1, cut - 1))
    assert len(fewer) >= standing.BODY_LIMIT


def test_five_thousand_bad_lines_stay_under_the_limit(
    findings_body: FindingsBody,
) -> None:
    """5,000 lines that are not records: the count whole, reasons cut."""
    records(findings_body.dir, DENY)
    with (findings_body.dir / "1" / "a.jsonl").open("a") as out:
        out.writelines(f"not a record {n}\n" for n in range(MANY))
    entries = [red_job(1, None)]
    text = findings_body.red(entries)
    assert len(text) < standing.BODY_LIMIT
    assert (
        f"{MANY} line(s) of the findings files were not a record and are not counted."
        in text
    )
    match = re.search(
        r"Reasons dropped for the last (\d+) line\(s\) that are not a record", text
    )
    if match is None:
        pytest.fail("the dropped reasons are not counted")
    dropped = int(typed_std.required(match, 1))
    shown = text.count("\n- 1/a.jsonl:")
    assert shown + dropped == MANY
    assert shown > 0
    assert "- 1/a.jsonl:2: Expecting value" in text
    assert "- chrono@0.4.45: RUSTSEC-2026-0543 is undecided" in text
    assert "Detail dropped" not in text
    found = standing.listing(
        finding_records.read_findings(findings_body.dir),
        frozenset(),
        frozenset({1}),
    )
    more = standing.Cut(1, reasons=dropped - 1)
    assert len(standing.compose(red_of(1), entries, found, more)) >= (
        standing.BODY_LIMIT
    )


def test_two_open_is_the_one_refusal() -> None:
    """Two open issues with the title: a kind of the refusal, its exact words."""
    titles = {40: f"{TITLE} again", 41: TITLE, 42: TITLE}
    found = [standing.Issue(n, "", title) for n, title in titles.items()]
    with pytest.raises(findings.RefusedError) as refused:
        standing.one(found, TITLE)
    assert type(refused.value) is standing.StandingIssueError
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        f"2 open issues are titled exactly '{TITLE}' (#41, #42): close all but one",
        "",
        1,
    )


def test_no_repository_is_refused_before_any_call(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GITHUB_REPOSITORY empty: the refusal ends EXIT_ERROR, nothing is asked."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "")
    monkeypatch.setattr(sys, "argv", [TASK])
    argv = ["--workflow", WORKFLOW, "--run-id", RUN_ID, "--ref", "refs/heads/main"]
    with pytest.raises(findings.RefusedError) as refused:
        standing.main(argv)
    assert (str(refused.value), refused.value.status) == (
        "GITHUB_REPOSITORY must be set",
        standing.EXIT_ERROR,
    )
    assert capfd.readouterr() == ("", "")


# What gh is handed, and what it hands back, in any bytes (#3668).
def test_a_nul_in_a_log_is_filed(
    stubbed: Stubbed, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that printed one: the red job's issue holds it as U+FFFD."""
    stubbed.log(2, failing("mise run lint:caller", "a\0b"))
    status = reported(stubbed.enter(monkeypatch))
    assert (status, capfd.readouterr().err) == (0, "")
    assert "```text\na\ufffdb\n```" in body_of(stubbed.gh_calls()[-1])


def test_a_listed_name_is_the_one_its_title_holds(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name is read as the issue's title will hold it, so the two match."""
    stubbed.env["STUB_JOBS"] = json.dumps(job(1, "a\0b", "success"))
    stubbed.enter(monkeypatch)
    assert [each.name for each in standing.jobs(REPO, RUN_ID)] == ["a\ufffdb"]


def test_a_body_a_browser_saved_keeps_its_lines() -> None:
    """CRLF line ends: since, the count and the hashes are still read."""
    text = f"{previous(FIRST, 3)}<!-- findings: 0a -->".replace("\n", "\r\n")
    issue = standing.labelled({"number": 3, "title": "t", "body": text}, 0)
    assert standing.carried(issue, RUN) == (FIRST, 4)
    assert standing.seen_hashes(issue) == {"0a"}


def test_a_count_no_report_wrote_is_none() -> None:
    """More digits than an integer reader takes: counted from this run."""
    text = previous(FIRST, 0).replace("runs: 0", f"runs: {'9' * 4301}")
    assert standing.carried(standing.Issue(1, text), RUN) == (FIRST, 1)


def test_a_cancelled_run_s_url_is_written_as_it_is(
    per_job: PerJob, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A backslash in the server's name is no escape of a pattern's."""
    per_job.jobs([job(1, "shard (1)", "cancelled")])
    per_job.annotated(job_1="by-hand")
    per_job.env["STUB_LIST"] = issues((42, "red: shard (slsa)", previous(FIRST, 2)))
    argv = per_job.enter(monkeypatch)
    monkeypatch.setenv("GITHUB_SERVER_URL", r"https://a\9")
    status = reported(argv)
    assert (status, capfd.readouterr().err) == (0, "")
    run = rf"https://a\9/{REPO}/actions/runs/{RUN_ID}"
    assert body_of(per_job.gh_calls()[-1]) == previous(FIRST, 2) + SINCE.format(run)


def planted_gh(
    text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """Put a gh that runs `text` alone on PATH."""
    store.plant(tmp_path / "bin" / "gh", f"#!/bin/sh\n{text}\n")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))


def test_gh_reads_the_body_it_is_given_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A call with no body gives gh an empty input, not the report's own."""
    planted_gh("exec /bin/cat", tmp_path, monkeypatch, store)
    assert standing.gh("issue", "list") == b""
    assert standing.gh("issue", "create", stdin="a body\n") == b"a body\n"


def test_words_that_are_not_utf8_are_still_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """What gh garbled is said with its escape, never a traceback."""
    planted_gh(r"printf 'no \377' >&2; exit 1", tmp_path, monkeypatch, store)
    with pytest.raises(standing.UnansweredError) as refused:
        standing.gh("issue", "list")
    assert str(refused.value) == "gh issue list failed (exit 1): no \\xff"


def test_a_default_branch_that_is_not_utf8_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """The branch is not known, so nothing is filed: the read's own refusal."""
    planted_gh(r"printf '\377'", tmp_path, monkeypatch, store)
    with pytest.raises(standing.StandingIssueError) as refused:
        standing.default_branch(REPO, None)
    assert str(refused.value) == (
        "cannot read the default branch: not UTF-8: byte 0 cannot be decoded"
    )


def test_an_issue_is_filed_with_its_labels(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """None open with the title: one is opened, each label its own flag."""
    stubbed.env["STUB_LIST"] = issues((7, f"{TITLE} again", ""))
    stubbed.enter(monkeypatch)
    assert standing.file_issue(REPO, TITLE, "the body", ("red-check", "hold")) is None
    create = ["issue", "create", "--repo", REPO, "--title", TITLE]
    assert stubbed.gh_calls() == [
        LIST,
        [*create, "--body-file", "the body", "--label", "red-check", "--label", "hold"],
    ]


@pytest.mark.parametrize("label", [True, False])
def test_an_open_issue_with_the_title_is_returned(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch, *, label: bool
) -> None:
    """One open with exactly the title, whatever its label: nothing is filed."""
    stubbed.env["STUB_LIST"] = issues(
        (7, f"{TITLE} again", ""), (8, TITLE, "as found"), label=label
    )
    stubbed.enter(monkeypatch)
    found = standing.file_issue(REPO, TITLE, "the body", ("red-check",))
    labels = frozenset({"red-check" if label else "bug"})
    assert found == standing.Issue(8, "as found", TITLE, labels)
    assert stubbed.gh_calls() == [LIST]


def test_an_issue_with_no_label_is_refused(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No label: refused by name, and gh is never called (#3563)."""
    stubbed.enter(monkeypatch)
    with pytest.raises(standing.StandingIssueError) as refused:
        standing.file_issue(REPO, TITLE, "the body", ())
    assert str(refused.value) == f"no label was given for the issue '{TITLE}'"
    assert stubbed.gh_calls() == []


def test_an_issue_opened_since_the_listing_is_replaced(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another report opened the job's issue first: its body is replaced."""
    stubbed.env["STUB_LIST"] = issues((41, TITLE, "the other report's"))
    stubbed.enter(monkeypatch)
    run = standing.Run(REPO, WORKFLOW, "main", RUN, went_wrong=True)
    leg = standing.Job(2, "caller permissions", "completed", "failure", RUN, ())
    done = standing.keep_red(run, {leg.name: [leg]}, [])
    assert done == ["updated #41 (1 red runs)"]
    listing, edit = stubbed.gh_calls()
    assert listing == LIST
    assert edit[:5] == ["issue", "edit", "41", "--repo", REPO]
    assert f"- Red since: {RUN}\n" in body_of(edit)
