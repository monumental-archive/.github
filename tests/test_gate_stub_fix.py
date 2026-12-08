"""Table tests for belt/gate_stub_fix.py, fix:gate-stub's helper (#1617).

Each row calls the helper in process on a planted caller: the canon's
stub with a line swapped, a block in each form the lint reads, and a
call it refuses. A rewritten stub is then linted through the task's own
body (`lint`, from tests/test_gate_stub_task.py), so what the fixer
writes is what the lint passes (#2496).
"""

from typing import TYPE_CHECKING

import pytest

from belt import gate_stub_fix, identity
from belt.testing.typed_pytest import fixture
from tests import support
from tests.test_gate_stub_task import (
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

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "fix:gate-stub"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

CANON = support.CANON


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


def canon_name() -> str:
    """Ask the identity file's one reader for owner/repo.

    Returns:
        The canon's name, as fix:gate-stub's body passes it.

    """
    return f"{identity.field('owner', CANON)}/{identity.field('repo', CANON)}"


CANON_NAME = canon_name()


@fixture
def caller(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[str], Path]:
    """Plant one gate caller for the fixer and step into its tree (#1697).

    fix:gate-stub's body hands the helper the canon's name and the
    tree's workflows; the row hands it the same, from the same tree.

    Returns:
        A function that writes `workflow` as the caller and returns it.

    """

    def plant(workflow: str) -> Path:
        flows = tmp_path / ".github" / "workflows"
        flows.mkdir(parents=True, exist_ok=True)
        planted = flows / "gate.yml"
        planted.write_text(workflow)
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
    status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
    out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert out == (
        "fix:gate-stub: rewrote the concurrency lines in"
        " .github/workflows/gate.yml\nfix:gate-stub: ok\n"
    )
    assert after == STUB
    return after


@pytest.mark.belt_child
def test_the_pre_1617_stub_is_rewritten_and_then_passes(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: support.TaskRunner,
) -> None:
    """The stub every repository carries today becomes the canon's."""
    after = assert_rewritten(planted(GROUP, PRE_1617_GROUP), capfd=capfd, caller=caller)
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


@pytest.mark.belt_child
def test_the_pre_1195_stub_is_rewritten_and_then_passes(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: support.TaskRunner,
) -> None:
    """Both lines wrong: both rewritten, nothing else touched."""
    after = assert_rewritten(
        planted(GROUP, OLD_GROUP).replace(CANCEL, OLD_CANCEL),
        capfd=capfd,
        caller=caller,
    )
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


@pytest.mark.belt_child
def test_a_missing_cancel_line_is_written(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: support.TaskRunner,
) -> None:
    """A block without the cancel line gets it at the block's end."""
    after = assert_rewritten(planted(CANCEL, ""), capfd=capfd, caller=caller)
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 0


def test_a_trailing_comment_is_kept(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """The rewrite keeps a comment on the line it rewrites."""
    gate = caller(planted(GROUP, PRE_1617_GROUP.rstrip("\n") + " # x\n"))
    status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
    _out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == STUB.replace(GROUP, GROUP.rstrip("\n") + " # x\n")


def test_a_conforming_stub_is_left_byte_for_byte(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """The canon's stub and gate are no-ops."""
    for workflow in (STUB, GATE):
        gate = caller(workflow)
        status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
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
    task_run: support.TaskRunner,
) -> None:
    """No block is never given one silently: said, 0, and the lint reds (#2496)."""
    workflow = planted("concurrency:\n" + GROUP + CANCEL, "")
    gate = caller(workflow)
    status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
    out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == workflow
    assert not err
    assert out == refused(".github/workflows/gate.yml")
    assert lint(after, env=env, track=track, task_run=task_run).returncode == 1


def test_every_stub_with_no_block_is_named_once(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """Two callers with no block: one message naming both, in order."""
    workflow = planted("concurrency:\n" + GROUP + CANCEL, "")
    gate = caller(workflow)
    other = gate.with_name("other.yml")
    other.write_text(workflow)
    status = gate_stub_fix.main([
        CANON_NAME,
        ".github/workflows/gate.yml",
        ".github/workflows/other.yml",
    ])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == refused(".github/workflows/gate.yml .github/workflows/other.yml")


def test_a_caller_after_one_that_is_not_is_fixed(
    capfd: pytest.CaptureFixture[str], caller: Callable[[str], Path]
) -> None:
    """A workflow that is no gate caller does not end the walk."""
    gate = caller(planted(GROUP, PRE_1617_GROUP))
    other = gate.with_name("other.yml")
    other.write_text("on: push\n")
    status = gate_stub_fix.main([
        CANON_NAME,
        ".github/workflows/other.yml",
        ".github/workflows/gate.yml",
    ])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == (
        "fix:gate-stub: rewrote the concurrency lines in"
        " .github/workflows/gate.yml\nfix:gate-stub: ok\n"
    )
    assert gate.read_text() == STUB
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
    status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
    _out, err = capfd.readouterr()
    after = gate.read_text()
    assert status == 0, err
    assert after == other


# A block whose lines the lint takes, in forms other than the wanted ones:
# the key inside another group, and a cancel line with trailing blanks.
OTHER_FORMS = (
    "concurrency:\n"
    "  group: ci-${{ " + gate_stub_fix.KEY + " }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }} \t\n"
)
# The fixer reads a line as its lint does (#2496): a group whose key is
# only in its comment passes, and a cancel spaced apart does not.
KEY_IN_COMMENT = "concurrency:\n  group: x # " + gate_stub_fix.KEY + "\n" + CANCEL
TAB_GROUP = GROUP.replace("  ", "\t", 1)
TAB_CANCEL = CANCEL.replace("  ", "\t", 1)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            "on: push\nconcurrency:\njobs: {}\n",
            "on: push\nconcurrency:\n" + GROUP + CANCEL + "jobs: {}\n",
            id="an empty block gets both lines",
        ),
        pytest.param(
            "concurrency:\n\njobs: {}\n",
            "concurrency:\n" + GROUP + CANCEL + "\njobs: {}\n",
            id="before the blank lines that end it",
        ),
        pytest.param(
            "concurrency:\n" + GROUP.rstrip("\n"),
            "concurrency:\n" + GROUP + CANCEL,
            id="at the end of a file with no last newline",
        ),
        pytest.param(
            "concurrency:\n" + GROUP + "  cancel-in-progress: true",
            "concurrency:\n" + GROUP + CANCEL,
            id="a rewritten last line gets its newline",
        ),
        pytest.param(
            "concurrency:\n" + CANCEL + "jobs: {}\n",
            "concurrency:\n" + CANCEL + GROUP + "jobs: {}\n",
            id="a missing group alone",
        ),
        pytest.param(
            "concurrency:\n\t# why\n\tgroup: x\n\n\tcancel-in-progress: true # c\n"
            "jobs: {}\n",
            "concurrency:\n\t# why\n"
            + TAB_GROUP
            + "\n"
            + TAB_CANCEL.replace("\n", " # c\n")
            + "jobs: {}\n",
            id="a tab indent, a comment and a blank line inside",
        ),
        pytest.param(OTHER_FORMS, OTHER_FORMS, id="right lines in another form"),
        pytest.param(KEY_IN_COMMENT, KEY_IN_COMMENT, id="the key in a comment"),
        pytest.param(
            "concurrency:\n" + GROUP + CANCEL.replace(": ", ":   "),
            "concurrency:\n" + GROUP + CANCEL,
            id="a cancel spaced apart",
        ),
        pytest.param(
            "env:\n  group: x\nconcurrency:\n" + GROUP + CANCEL,
            "env:\n  group: x\nconcurrency:\n" + GROUP + CANCEL,
            id="a group line above the block is not the block's",
        ),
    ],
)
def test_the_block_is_rewritten_and_nothing_else(text: str, want: str) -> None:
    """Each row's block, to the byte (#1617)."""
    assert gate_stub_fix.fix(text) == want


def test_the_fixer_help_names_it_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command, what it does and its arguments."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_stub_fix.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gate-stub-fix [-h] OWNER/REPO [WORKFLOW ...]\n\n"
            "Fix every gate caller named on the command line\n\n"
            "positional arguments:\n"
            "  OWNER/REPO\n"
            "  WORKFLOW\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "the following arguments are required: OWNER/REPO",
            id="nothing",
        ),
        pytest.param(
            ["owner/", "x"],
            "argument OWNER/REPO: 'owner/' is not OWNER/REPO",
            id="half a canon",
        ),
    ],
)
def test_the_fixer_refuses_a_bad_call(
    argv: list[str],
    error: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No canon, or half a canon: argparse's exit 2, its usage and error."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_stub_fix.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err == (
        "usage: belt gate-stub-fix [-h] OWNER/REPO [WORKFLOW ...]\n"
        f"belt gate-stub-fix: error: {error}\n"
    )


def test_a_caller_is_read_as_the_lint_reads_it(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    caller: Callable[[str], Path],
    task_run: support.TaskRunner,
) -> None:
    """A form feed after `uses:` is a blank to the lint, so to the fixer (#2496)."""
    workflow = planted(GROUP, PRE_1617_GROUP).replace("uses: ", "uses:\f")
    assert lint(workflow, env=env, track=track, task_run=task_run).returncode == 1
    gate = caller(workflow)
    status = gate_stub_fix.main([CANON_NAME, ".github/workflows/gate.yml"])
    _out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert gate.read_text() == STUB.replace("uses: ", "uses:\f")
