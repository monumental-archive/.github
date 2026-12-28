"""Table tests for belt/own_audits.py, `belt own-audits` (#704, #3305).

A row per branch, each asserting its message: a task list mise cannot
give or that does not decode, no task of the repository's own, an own
task mise hides, own tasks printed as the matrix a workflow reads, and a
stray argument. Each refusal is raised by the reader that finds it,
written once, by the launcher (#2706), and prints no output line. The
belt whose audit tasks are subtracted is the real one, the package's own
tree.

mise is a stand-in first on PATH (support.mise_stub), which lists what
the row names.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, own_audits
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The workflow step runs the command outside mise, so its findings carry
# the command's own name (findings.task_name).
TASK = "own-audits"
BELT_AUDITS = ("audit:fuzz", "audit:mutants")
NONE = ["any=false", "tasks=[]"]


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the step does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Planted:
    """A stand-in mise; the command's verdict."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
    ) -> None:
        """Keep where the stand-in goes."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.store = store
        self.bin = tmp_path / "bin"

    def mise(self, listing: str, *, status: int = 0) -> None:
        """Put a stand-in mise first on PATH."""
        support.mise_stub(self.store, self.bin, listing, status=status)
        self.monkeypatch.setenv("PATH", f"{self.bin}:{os.environ['PATH']}")


def run(
    capfd: pytest.CaptureFixture[str], argv: tuple[str, ...] = ()
) -> tuple[int, list[str], list[str]]:
    """Call the command's main in this process, ended as the launcher ends it.

    Returns:
        Its status, then its stdout and stderr lines.

    """
    status = launcher.ended(lambda: own_audits.main(list(argv)))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


@pytest.fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, store)


def refusal(refused: findings.RefusedError) -> tuple[str, tuple[str, ...], str, int]:
    """Read what a refusal carries.

    Returns:
        Its words, its detail, its subject and its status.

    """
    return str(refused), refused.detail, refused.subject, refused.status


def test_a_failed_listing_is_raised_by_its_reader(planted: Planted) -> None:
    """`listed` raises mise's words and why no list is the answer."""
    planted.mise(support.listing("audit:custom"), status=3)
    with pytest.raises(findings.RefusedError) as refused:
        own_audits.listed()
    assert refusal(refused.value) == (
        "'mise tasks ls --hidden --json' failed (exit 3) — refusing to report an empty",
        ("audit set, which would read as 'this repository defines none'",),
        "",
        1,
    )


def test_a_mise_that_cannot_list_is_refused_never_an_empty_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A listing mise cannot give: refused, and no output line."""
    planted.mise(support.listing("audit:custom"), status=3)
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err == [
        (
            "own-audits: 'mise tasks ls --hidden --json' failed (exit 3) — refusing"
            " to report an empty"
        ),
        "  audit set, which would read as 'this repository defines none'",
    ]


@pytest.mark.parametrize(
    "listing",
    ["not json", '{"name": "audit:x"}', '[{"nom": "audit:x"}]', '[{"name": 1}]'],
    ids=["not-json", "not-an-array", "no-name", "name-not-a-string"],
)
def test_an_unreadable_listing_is_refused(
    planted: Planted, listing: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A listing that does not decode to named tasks: refused, with why."""
    planted.mise(listing)
    status, out, err = run(capfd)
    assert (status, out, len(err)) == (1, [], 2)
    unread = "own-audits: 'mise tasks ls --hidden --json' printed no task listing: "
    assert err[0].startswith(unread), err
    assert err[1].startswith("  "), err


def test_none_prints_any_false_and_an_empty_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only the belt's audit tasks, and others: no job to start."""
    planted.mise(support.listing(*BELT_AUDITS, "lint:x", "audit"))
    assert run(capfd) == (0, NONE, [])


def test_an_own_task_mise_hides_is_not_listed(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A hidden own audit task is left out, as `mise tasks ls` hides it."""
    entries: list[dict[str, object]] = [{"name": n} for n in BELT_AUDITS]
    entries.append({"name": "audit:hidden", "hide": True})
    planted.mise(json.dumps(entries))
    assert run(capfd) == (0, NONE, [])


def test_two_own_tasks_print_any_true_and_both_as_the_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Own tasks, a two-colon name among them, each once, sorted."""
    own = ("audit:web:links", "audit:custom")
    planted.mise(support.listing(*own, *BELT_AUDITS, "audit:custom"))
    assert run(capfd) == (
        0,
        ["any=true", 'tasks=[{"task":"audit:custom"},{"task":"audit:web:links"}]'],
        [],
    )


def test_a_stray_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An argument: argparse refuses, exit 2."""
    planted.mise(support.listing("audit:custom"))
    with pytest.raises(SystemExit) as ended:
        run(capfd, ("audit:custom",))
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert (
        err.splitlines()[-1]
        == "belt own-audits: error: unrecognized arguments: audit:custom"
    )
