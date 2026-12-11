"""`belt scaffold-assembly` on trees a row makes (#777, #2191, #2706).

The command's skip, and each step's refusal, on a tree the row makes
and tracks: no tracked scaffold/ is a skip; a tracked stub gone from
disk, a commit git refuses, no fixer and a fixer that spoke are each a
`findings.RefusedError` with its words, and a task that spoke is
written as it ends while the rest still run. The rows over the canon's
own scaffold/, with a stub mise, are tests/repo/test_scaffold_assembly.py's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, override

import pytest

from belt import findings, launcher, scaffold_assembly

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:scaffold-assembly"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Spoken(scaffold_assembly.Inner):
    """An assembled repository whose named tasks speak, and which runs nothing."""

    def __init__(self, tree: Path, red: set[str]) -> None:
        """Hold the tasks that speak; log every run."""
        super().__init__(tree, tree / "config.toml")
        self.red = red
        self.ran: list[str] = []

    @override
    def run(self, task: str) -> None:
        """Log the task, and speak for a red one."""
        self.ran.append(task)
        if task in self.red:
            raise findings.RefusedError(f"{task} spoke:", [f"  {task} said 1"])


def test_a_tree_with_no_tracked_scaffold_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A scaffold/ on disk that git does not track is not the canon: a skip."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    (tmp_path / "scaffold").mkdir()
    (tmp_path / "scaffold/untracked.md").write_text("x\n")
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: scaffold_assembly.main([]))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked scaffold/, not the canon, skipped\n",
        "",
    )


def test_a_stub_that_cannot_be_read_is_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tracked stub gone from disk: refused by name, status 1."""
    monkeypatch.chdir(tmp_path)
    with pytest.raises(findings.RefusedError) as caught:
        scaffold_assembly.assemble(["scaffold/deny.toml"], tmp_path / "tree")
    refused = caught.value
    assert (str(refused), refused.subject, refused.status, refused.detail) == (
        "scaffold/deny.toml is tracked but unreadable here",
        "",
        1,
        (),
    )


def test_a_commit_git_refuses_is_a_refusal(tmp_path: Path) -> None:
    """An empty scratch tree, which git has nothing to commit in: refused."""
    with pytest.raises(findings.RefusedError) as caught:
        scaffold_assembly.commit(tmp_path)
    refused = caught.value
    assert (str(refused), refused.subject, refused.status) == (
        "the scratch repository could not be committed",
        "",
        1,
    )


def test_no_fixer_is_a_refusal(tmp_path: Path) -> None:
    """A belt that names no fix:* task: refused, nothing run."""
    inner = Spoken(tmp_path, set())
    with pytest.raises(findings.RefusedError) as caught:
        scaffold_assembly.gate(inner, ["lint:one"])
    assert (str(caught.value), caught.value.status) == (
        "the belt named no fix:* tasks inside the assembled repo",
        1,
    )
    assert inner.ran == []


def test_a_fixer_that_spoke_is_written_and_the_rest_still_run(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first fixer speaks: written as it ends, the second runs, then refused."""
    inner = Spoken(tmp_path, {"fix:one"})
    with pytest.raises(findings.RefusedError) as caught:
        scaffold_assembly.gate(inner, ["fix:one", "fix:two", "lint:one"])
    assert str(caught.value) == "a fixer failed on a repository built from scaffold/"
    assert inner.ran == ["fix:one", "fix:two"]
    assert capfd.readouterr() == (
        "",
        f"{TASK}: fix:one spoke:\n    fix:one said 1\n",
    )


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage line, then what the command does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        scaffold_assembly.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt scaffold-assembly [-h]",
        "",
        "A repository built from scaffold/ survives the org's own gate",
    ]


def test_the_report_is_flushed_before_the_tasks_run(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Every line of the report is out before an inner task starts."""
    out = flushed()
    scaffold_assembly.report(3)
    assert out.getvalue().startswith(
        f"{TASK}: 3 stub(s) assembled into a scratch repository\n"
    )
    assert out.at[-1] == out.getvalue()
