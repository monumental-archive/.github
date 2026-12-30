"""`belt kept-examples`: the run a Python search starts from (#3808).

The listing's entries are in the shape GitHub answered for this
repository's artifacts on 2026-12-30 (`gh api
repos/monumental-archive/.github/actions/artifacts --paginate --slurp`),
its ids and times, with the name, the branch and the ages each row needs.
What the command prints of any listing is `prop_kept_examples.py`'s.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import findings, kept_examples, launcher
from tests.support.answering import Answer, Call, answering
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from tests.support.workflow_command import Runner

REPO = "monumental-archive/.github"
OURS = 1328349227
FORK = 1328349999
ENDPOINT = f"repos/{REPO}/actions/artifacts?name=hypothesis-example-db&per_page=100"


def artifact(
    run: object,
    made: str,
    *,
    branch: str = "main",
    head: int = OURS,
    expired: bool = False,
) -> dict[str, object]:
    """Lay out one artifact as GitHub lists it.

    Returns:
        The entry.

    """
    return {
        "id": 18256820198,
        "name": "hypothesis-example-db",
        "size_in_bytes": 6812345,
        "expired": expired,
        "created_at": made,
        "updated_at": made,
        "expires_at": "2027-01-29T06:00:00Z",
        "workflow_run": {
            "id": run,
            "repository_id": OURS,
            "head_repository_id": head,
            "head_branch": branch,
            "head_sha": "f0b6df732b1fb908a71e81461f05d4607a397bc6",
        },
    }


def pages(*held: list[dict[str, object]]) -> list[object]:
    """Lay out the pages of a listing.

    Returns:
        Each page's object.

    """
    total = sum(len(page) for page in held)
    return [{"total_count": total, "artifacts": page} for page in held]


@pytest.fixture
def step(monkeypatch: pytest.MonkeyPatch) -> None:
    """State what the job's step states."""
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("DEFAULT_BRANCH", "main")
    monkeypatch.setenv("MISE_TASK_NAME", "kept-examples")


# Which run is named.
def test_the_newest_of_the_default_branch_is_named() -> None:
    """By the time it was made, on any page and in any order."""
    listed = pages(
        [artifact(52, "2026-12-28T11:00:01Z"), artifact(51, "2026-12-30T11:00:02Z")],
        [artifact(53, "2026-12-29T11:00:03Z")],
    )
    assert kept_examples.newest(listed, "main") == 51


@pytest.mark.parametrize(
    "newer",
    [
        artifact(52, "2026-12-30T11:00:00Z", branch="claude/a-lane"),
        artifact(52, "2026-12-30T11:00:00Z", head=FORK),
        artifact(52, "2026-12-30T11:00:00Z", expired=True),
        artifact(52, "2026-12-30T11:00:00Z") | {"workflow_run": None},
    ],
    ids=["another branch", "a fork's branch of that name", "expired", "no run"],
)
def test_one_that_may_not_be_read_is_passed_over(newer: dict[str, object]) -> None:
    """The older one is named; alone, it names none."""
    older = artifact(51, "2026-12-29T11:00:00Z")
    assert kept_examples.newest(pages([newer, older]), "main") == 51
    assert kept_examples.newest(pages([newer]), "main") is None


def test_no_artifact_of_the_name_is_none() -> None:
    """GitHub's answer for a name nothing has: a page that holds none."""
    assert kept_examples.newest(pages([]), "main") is None


@pytest.mark.parametrize(
    ("listed", "words"),
    [
        ({}, "the pages is not a list"),
        ([1], "a page is not an object"),
        ([{}], "a page's artifacts is not a list"),
        ([{"artifacts": [1]}], "an artifact is not an object"),
        (
            pages([artifact(51, "") | {"created_at": None}]),
            "created_at is not a string",
        ),
        (
            pages([artifact("51", "2026-12-29T11:00:00Z")]),
            "a run's id is not an integer",
        ),
    ],
)
def test_a_listing_not_in_githubs_shape_is_refused(listed: object, words: str) -> None:
    """Never read as none kept: the part that is wrong is named."""
    with pytest.raises(findings.RefusedError) as refused:
        kept_examples.newest(listed, "main")
    assert str(refused.value) == words


# The command.
@pytest.mark.usefixtures("step")
@pytest.mark.parametrize(
    ("held", "run", "said"),
    [
        (
            [artifact(51, "2026-12-29T11:00:00Z")],
            "51",
            "kept-examples: the search starts from run 51's\n",
        ),
        (
            [],
            "",
            (
                "kept-examples: no run on main has kept a database:"
                " the search starts from nothing\n"
            ),
        ),
    ],
    ids=["one kept", "none kept"],
)
def test_the_run_is_the_steps_output_and_said(
    held: list[dict[str, object]], run: str, said: str, runner: Runner
) -> None:
    """GitHub is asked by the name, every page; the answer is `run`."""
    asked: list[list[str]] = []

    def answer(call: Call) -> Answer:
        asked.append(call.argv[1:])
        return Answer(out=json.dumps(pages(held)).encode())

    with answering(answer) as tools:
        assert kept_examples.main([]) == 0
    assert asked == [["api", ENDPOINT, "--paginate", "--slurp"]]
    assert (tools.out, tools.err) == (said, "")
    assert read_back(runner.outputs()) == [("run", run)]


@pytest.mark.usefixtures("step")
def test_a_listing_that_failed_is_red_and_names_no_run(runner: Runner) -> None:
    """Never read as none, which would drop all the runs before it."""
    said = b"gh: Bad credentials (HTTP 401)\n"
    with answering(lambda _: Answer(1, err=said)) as tools:
        assert launcher.ended(lambda: kept_examples.main([])) == 1
    assert not tools.out
    assert tools.err == (
        f"{said.decode()}kept-examples: could not list the artifacts named"
        " hypothesis-example-db (gh exit 1)\n"
    )
    assert not runner.outputs()


@pytest.mark.usefixtures("step", "runner")
@pytest.mark.parametrize(
    "name", ["DEFAULT_BRANCH", "GITHUB_OUTPUT", "GITHUB_REPOSITORY"]
)
def test_an_input_not_set_is_refused_before_github_is_asked(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each by its name."""
    monkeypatch.delenv(name)
    with (
        answering(lambda _: None) as tools,
        pytest.raises(findings.RefusedError, match=f"^{name} must be set$"),
    ):
        kept_examples.main([])
    assert not tools.calls
