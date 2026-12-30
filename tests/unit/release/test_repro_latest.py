"""Run `belt/release/repro_latest.py` against a stand-in `gh` (#3855).

`repro-latest.yml`'s one step. Each row ends its `main` in this process
as the launcher does, with `gh` answered by the row, and reads what was
asked of it and what was said.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from belt import launcher
from belt.release import repro_latest
from tests.support.answering import Answer, Call, Tools, answering

COMMAND = "repro-latest"
REPO = "example/project"
STEP = {
    "GITHUB_REPOSITORY": REPO,
    "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/audit-repro.yml@refs/heads/main",
}
ASKED = [
    *("gh", "api", f"repos/{REPO}/releases/latest"),
    *("--jq", ".tag_name", "--include"),
]
STARTED = [
    *("gh", "workflow", "run", "audit-repro.yml"),
    *("--repo", REPO, "--ref", "v1.2.3"),
]
ADDRESS = f"https://github.com/{REPO}/actions/runs/52819488010"
READ = [
    *("gh", "run", "view", "52819488010", "--repo", REPO),
    *("--json", "status,conclusion"),
]
SAID = f"::notice::audit-repro.yml rebuilds v1.2.3: {ADDRESS}\n"
# What gh 2.108.0 says of a workflow the tag holds without the trigger.
NO_TRIGGER = (
    "could not create workflow dispatch event: HTTP 422: Workflow does not have"
    " 'workflow_dispatch' trigger"
)


FOUND = Answer(out=b"HTTP/2.0 200 OK\r\n\r\nv1.2.3\n")


STARTS = Answer(out=f"{ADDRESS}\n".encode())
RUNNING = Answer(out=b'{"conclusion":"","status":"in_progress"}\n')
GREEN = Answer(out=b'{"conclusion":"success","status":"completed"}\n')
RED = Answer(out=b'{"conclusion":"failure","status":"completed"}\n')
BROKEN = Answer(1, err=b"failed to get run: HTTP 502\n")


def run(
    *reads: Answer, latest: Answer = FOUND, start: Answer = STARTS
) -> tuple[int, Tools]:
    """End one run of the command, its findings recorded nowhere.

    Each argument is what `gh` answers: to each read of the run it started,
    in order, for the latest release, and for the start of a workflow.

    Returns:
        Its status, and the commands it started and what was said.

    """
    left = iter(reads)

    def answer(call: Call) -> Answer | None:
        given = {"api": latest, "workflow": start}
        return given.get(call.argv[1]) or next(left, None)

    with answering(answer, MISE_TASK_NAME=COMMAND, ORG_FINDINGS="") as tools:
        status = launcher.ended(lambda: repro_latest.main([]))
    return status, tools


@pytest.fixture
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Keep each pause between two reads, and wait for none.

    Returns:
        Their seconds, in order.

    """
    kept: list[int] = []
    monkeypatch.setattr(repro_latest, "time", SimpleNamespace(sleep=kept.append))
    return kept


@pytest.fixture
def _step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set the step's inputs."""
    for name, value in STEP.items():
        monkeypatch.setenv(name, value)


pytestmark = pytest.mark.usefixtures("_step")


def test_the_caller_s_file_starts_at_the_latest_tag(pauses: list[int]) -> None:
    """The file GITHUB_WORKFLOW_REF names, its run read until it is completed."""
    status, tools = run(RUNNING, RUNNING, GREEN)
    assert (status, tools.out, tools.err) == (0, SAID, "")
    assert [call.argv for call in tools.calls] == [ASKED, STARTED, READ, READ, READ]
    assert pauses == [30, 30]


def test_the_file_ends_where_the_git_ref_begins() -> None:
    """A branch's own name may hold what parts the file from its ref."""
    ref = f"{REPO}/.github/workflows/audit-repro.yml@refs/heads/x@refs/y.yml"
    assert repro_latest.workflow_file(ref) == "audit-repro.yml"


@pytest.mark.usefixtures("pauses")
@pytest.mark.parametrize("ended", ["failure", "cancelled", "skipped", ""])
def test_a_run_not_green_is_the_finding(ended: str) -> None:
    """Whatever it ended as; the run's address is where the digests are."""
    answer = f'{{"conclusion":"{ended}","status":"completed"}}'.encode()
    status, tools = run(RUNNING, Answer(out=answer))
    assert (status, tools.out) == (1, SAID)
    assert tools.err == (
        f"::error::{COMMAND}: v1.2.3 did not rebuild to the published bytes by its"
        f" own workflow: {ADDRESS}\n"
    )


def test_four_failed_reads_and_a_green_run_are_green(pauses: list[int]) -> None:
    """The run goes on whatever the reads do."""
    status, tools = run(*[BROKEN] * 4, GREEN)
    assert (status, tools.err) == (0, "")
    assert pauses == [30] * 4


@pytest.mark.usefixtures("pauses")
def test_a_read_that_answers_starts_the_count_again() -> None:
    """Eight failed reads, never five in a row, leave the run's own verdict."""
    status, tools = run(*[BROKEN] * 4, RUNNING, *[BROKEN] * 4, RED)
    assert status == 1
    assert "did not rebuild to the published bytes" in tools.err


@pytest.mark.usefixtures("pauses")
@pytest.mark.parametrize(
    ("unread", "why"),
    [
        (BROKEN, "failed to get run: HTTP 502"),
        (Answer(out=b"[]"), "gh's answer is not an object"),
        (Answer(out=b'{"conclusion":""}'), "status is not a string"),
        (Answer(out=b'{"status":"completed"}'), "conclusion is not a string"),
    ],
)
def test_five_failed_reads_in_a_row_are_no_verdict(unread: Answer, why: str) -> None:
    """A forge that did not answer never reads as bytes that differ."""
    status, tools = run(RUNNING, *[unread] * 5)
    assert (status, tools.out) == (1, SAID)
    assert tools.err == (
        f"::error::{COMMAND}: v1.2.3: the rebuild could not be read to its end:"
        f" {ADDRESS}\n" + f"  {why}\n" * 5
    )


@pytest.mark.parametrize(
    "printed", [b"", f"see {ADDRESS}\n".encode(), f"{ADDRESS}/jobs\n".encode()]
)
def test_a_start_that_names_no_run_is_refused(printed: bytes) -> None:
    """The run's address is a line of its own; without one nothing is read."""
    status, tools = run(start=Answer(out=printed))
    assert (status, tools.out) == (1, "")
    assert tools.err == (
        f"::error::{COMMAND}: v1.2.3: gh started the rebuild and named no run\n"
    )
    assert [call.argv for call in tools.calls] == [ASKED, STARTED]


def test_a_start_gh_refuses_is_the_finding() -> None:
    """A tag that cannot be started is red in gh's words."""
    status, tools = run(start=Answer(1, err=f"{NO_TRIGGER}\n".encode()))
    assert (status, tools.out) == (1, "")
    assert tools.err == (
        f"::error::{COMMAND}: v1.2.3 cannot be rebuilt by its own workflow:"
        f" {NO_TRIGGER}\n"
    )


def test_a_latest_release_that_is_not_a_v_release() -> None:
    """The reader's refusal, and nothing is started."""
    status, tools = run(latest=Answer(out=b"HTTP/2.0 200 OK\r\n\r\nnightly\n"))
    assert (status, tools.err) == (
        1,
        f"::error::{COMMAND}: latest release tag nightly is not a v* release\n",
    )
    assert [call.argv for call in tools.calls] == [ASKED]


def test_no_latest_release_is_refused() -> None:
    """A repository that never released says which read failed."""
    status, tools = run(
        latest=Answer(1, b"HTTP/2.0 404 Not Found\r\n\r\n", b"gh: Not Found\n")
    )
    assert (status, tools.err) == (
        1,
        (
            f"gh: Not Found\n{COMMAND}: could not read the latest release of {REPO}\n"
            "  HTTP/2.0 404 Not Found\n"
        ),
    )
    assert [call.argv for call in tools.calls] == [ASKED]


@pytest.mark.parametrize("name", list(STEP))
def test_an_input_not_set_is_refused(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The input is named, and gh is asked nothing."""
    monkeypatch.delenv(name)
    status, tools = run()
    assert (status, tools.err) == (1, f"{COMMAND}: {name} must be set\n")
    assert not tools.calls
