"""fix:gate-stub on the canon's own stub, belt/gate_stub_fix.py (#1617).

Each row stands in a planted tree tracking one caller and calls the
fixer in process, the canon read from the tree's identity: the canon's
stub with a line swapped, and a block in each form the lint reads. A
rewritten stub is then linted through the task's own file (`lint`,
from tests/repo/test_gate_stub_task.py), so what the fixer writes is what
the lint passes (#2496). The fixer's rows on text alone are
tests/unit/test_gate_stub_fix.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import gate_stub_fix
from tests.repo.test_gate_stub_task import (
    CANCEL,
    GATE,
    GROUP,
    OLD_CANCEL,
    OLD_GROUP,
    PRE_1617_GROUP,
    STUB,
    lint,
    planted,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "fix:gate-stub"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def refused(files: str) -> str:
    """Build fix:gate-stub's word on callers with no block.

    Returns:
        It, line for line, naming the files.

    """
    return (
        "fix:gate-stub: no top-level concurrency block to rewrite, so none was"
        " written; add one by hand under the triggers:\n"
        f"  concurrency:\n  {GROUP}  {CANCEL}  in: {files}\n"
    )


@pytest.fixture
def caller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, track: support.Track
) -> Callable[[str], Path]:
    """Plant one gate caller for the fixer and step into its tree (#1697).

    The fixer reads the tree's tracked workflows (#2706); the row
    tracks what it plants.

    Returns:
        A function that writes `workflow` as the caller and returns it.

    """

    def plant(workflow: str) -> Path:
        flows = tmp_path / ".github" / "workflows"
        flows.mkdir(parents=True, exist_ok=True)
        planted = flows / "gate.yml"
        planted.write_text(workflow)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return planted

    return plant


# fix:gate-stub, the lint's write-mode sibling (#1617).
def assert_rewritten(
    workflow: str,
    *,
    capfd: pytest.CaptureFixture[str],
    caller: Callable[[str], Path],
) -> str:
    """Assert the fixer makes the stub the canon's.

    Returns:
        The rewritten stub, for the row to lint.

    """
    gate = caller(workflow)
    status = gate_stub_fix.main([])
    out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert out == (
        "fix:gate-stub: rewrote the concurrency lines in"
        " .github/workflows/gate.yml\nfix:gate-stub: ok\n"
    )
    assert after == STUB.read_text()
    return after


def test_the_pre_1617_stub_is_rewritten_and_then_passes(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: repo_support.TaskRunner,
) -> None:
    """The stub every repository carries today becomes the canon's."""
    after = assert_rewritten(planted(GROUP, PRE_1617_GROUP), capfd=capfd, caller=caller)
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


def test_the_pre_1195_stub_is_rewritten_and_then_passes(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: repo_support.TaskRunner,
) -> None:
    """Both lines wrong: both rewritten, nothing else touched."""
    after = assert_rewritten(
        planted(GROUP, OLD_GROUP).replace(CANCEL, OLD_CANCEL),
        capfd=capfd,
        caller=caller,
    )
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


def test_a_missing_cancel_line_is_written(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: repo_support.TaskRunner,
) -> None:
    """A block without the cancel line gets it at the block's end."""
    after = assert_rewritten(planted(CANCEL, ""), capfd=capfd, caller=caller)
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


def test_a_trailing_comment_is_kept(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """The rewrite keeps a comment on the line it rewrites."""
    gate = caller(planted(GROUP, PRE_1617_GROUP.rstrip("\n") + " # x\n"))
    status = gate_stub_fix.main([])
    _out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == STUB.read_text().replace(GROUP, GROUP.rstrip("\n") + " # x\n")


def test_a_conforming_stub_is_left_byte_for_byte(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """The canon's stub and gate are no-ops."""
    for workflow in (STUB.read_text(), GATE.read_text()):
        gate = caller(workflow)
        status = gate_stub_fix.main([])
        out, err = capfd.readouterr()
        after = gate.read_text()
        assert status == 0, err
        assert out == "fix:gate-stub: ok\n"
        assert after == workflow


def test_a_stub_with_no_concurrency_block_is_named_and_left(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: repo_support.TaskRunner,
) -> None:
    """No block is never given one silently: said, 0, and the lint reds (#2496)."""
    workflow = planted("concurrency:\n" + GROUP + CANCEL, "")
    gate = caller(workflow)
    status = gate_stub_fix.main([])
    out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == workflow
    assert not err
    assert out == refused(".github/workflows/gate.yml")
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 1


def test_every_stub_with_no_block_is_named_once(
    capfd: pytest.CaptureFixture[str],
    caller: Callable[[str], Path],
    track: support.Track,
) -> None:
    """Two callers with no block: one message naming both, in order."""
    workflow = planted("concurrency:\n" + GROUP + CANCEL, "")
    gate = caller(workflow)
    gate.with_name("other.yml").write_text(workflow)
    track(gate.parents[2])
    status = gate_stub_fix.main([])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == refused(".github/workflows/gate.yml .github/workflows/other.yml")


def test_a_caller_after_one_that_is_not_is_fixed(
    capfd: pytest.CaptureFixture[str],
    caller: Callable[[str], Path],
    track: support.Track,
) -> None:
    """A workflow that is no gate caller does not end the walk."""
    gate = caller(planted(GROUP, PRE_1617_GROUP))
    other = gate.with_name("check.yml")
    other.write_text("on: push\n")
    track(gate.parents[2])
    status = gate_stub_fix.main([])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == (
        "fix:gate-stub: rewrote the concurrency lines in"
        " .github/workflows/gate.yml\nfix:gate-stub: ok\n"
    )
    assert gate.read_text() == STUB.read_text()
    assert other.read_text() == "on: push\n"


def test_a_workflow_that_is_not_a_gate_caller_is_not_touched(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """Only a caller of ci.yml is the fixer's."""
    other = planted(
        "uses: monumental-archive/.github/.github/workflows/ci.yml@",
        "uses: monumental-archive/.github/.github/workflows/slsa.yml@",
    ).replace(GROUP, OLD_GROUP)
    gate = caller(other)
    status = gate_stub_fix.main([])
    _out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == other


def test_a_caller_is_read_as_the_lint_reads_it(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: repo_support.TaskRunner,
) -> None:
    """A form feed after `uses:` is a blank to the lint, so to the fixer (#2496)."""
    workflow = planted(GROUP, PRE_1617_GROUP).replace("uses: ", "uses:\f")
    assert lint(workflow, env=env, track=track, task_run=task_run).returncode == 1
    gate = caller(workflow)
    status = gate_stub_fix.main([])
    _out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert gate.read_text() == STUB.read_text().replace("uses: ", "uses:\f")
