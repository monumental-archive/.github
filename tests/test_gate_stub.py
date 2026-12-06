"""Table tests for lint:gate-stub's concurrency requirement (#1195, #1617).

An event on a pull request that has already merged has no merge ref, so
its `github.ref` is the base branch. A stub grouping on the ref alone put
that run in the same group as the push gate on main, and
`cancel-in-progress: true` let it cancel the gate: main went red with
nothing wrong in it (edtf, run 43620265494). The stub then grouped by the
pull request's number and cancelled only `pull_request` runs — but every
push to the default branch still shared the ref's group, and the forge
holds one pending run per group, a newer one replacing it as `cancelled`:
27 of 28 push gates on main, 2026-11-19 19:00Z-19:53Z (#1617). Outside a
pull request the group now names the ref and the commit, and the lint
holds every gate caller to both lines.

The task under test is its own file (mise/tasks/lint/gate-stub, #2189),
run by bash in a planted tree — not a copy of it — so a change to the
lint has to face these rows. The lint's logic is belt/gate_stub.py
(#1911), whose other branches tests/test_gate_stub_lint.py holds.

Each red row is red-when-planted and asserts the message, not just the
exit status: a planted row scored on exit alone can pass for the wrong
reason (one of the other two requirements tripping instead). The green
rows plant the canon's real stub and its real gate.yml, so the template
and the lint cannot drift apart.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import gate_stub_fix, identity
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "fix:gate-stub"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


CANON = support.CANON
BELT = CANON / "mise"

STUB = (CANON / "workflow-templates" / "ci.yml").read_text()
GATE = (CANON / ".github" / "workflows" / "gate.yml").read_text()

WANT = (
    "${{ github.event.pull_request.number"
    " || format('{0}-{1}', github.ref, github.sha) }}"
)
GROUP = "  group: ${{ github.workflow }}-" + WANT + "\n"
PRE_1617_GROUP = (
    "  group: ${{ github.workflow }}-"
    "${{ github.event.pull_request.number || github.ref }}\n"
)
CANCEL = "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
OLD_GROUP = "  group: ${{ github.workflow }}-${{ github.ref }}\n"
OLD_CANCEL = "  cancel-in-progress: true\n"

# The message, line for line: the defect, then both wanted lines verbatim.
MESSAGE = (
    "lint:gate-stub: gate caller's concurrency group is shared: a merged pull\n"
    "  request's event cancels the push gate (#1195), a push replaces the one\n"
    "  pending (#1617). Run mise run fix:gate-stub, or set under concurrency:\n"
    "    group: ${{ github.workflow }}-" + WANT + "\n"
    "    cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n"
    "  in: .github/workflows/gate.yml\n"
)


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


def run(
    tree: Path,
    task: str = "lint:gate-stub",
    *,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> subprocess.CompletedProcess[str]:
    """Run one task in a planted tree.

    Returns:
        The finished process, stdout and stderr captured as text.

    """
    environ = env()
    environ |= {
        "ORG_BELT_DIR": str(BELT),
        "ORG_CANON_DIR": str(CANON),
        "ORG_PYTHON": sys.executable,
        "ORG_PYTHON_UNSET": "unset",
    }
    track(tree)
    as_mise = task_run(task)
    return subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )


def lint(
    workflow: str,
    *,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> subprocess.CompletedProcess[str]:
    """Run the lint against one planted gate caller.

    Returns:
        The finished process, stdout and stderr captured as text.

    """
    with tempfile.TemporaryDirectory() as tmp:
        flows = Path(tmp) / ".github" / "workflows"
        flows.mkdir(parents=True)
        (flows / "gate.yml").write_text(workflow)
        return run(Path(tmp), env=env, track=track, task_run=task_run)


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


def planted(old: str, new: str) -> str:
    """Return the canon's stub with one line swapped.

    Returns:
        The stub text with the swap made.

    Raises:
        ValueError: the line to swap is not in the stub exactly once, so
            the row would plant nothing.

    """
    if STUB.count(old) != 1:
        message = f"the stub no longer carries exactly one {old!r}"
        raise ValueError(message)
    return STUB.replace(old, new)


# The shapes the lint must pass.
def assert_ok(
    workflow: str,
    *,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> None:
    """Assert a clean pass with the ok line and nothing on stderr."""
    done = lint(workflow, env=env, track=track, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:gate-stub: ok\n"
    assert not done.stderr


def test_the_canons_stub_passes(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The template every repository copies is clean."""
    assert_ok(STUB, env=env, track=track, task_run=task_run)


def test_the_canons_own_gate_passes(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The canon's self-applied gate is clean."""
    assert_ok(GATE, env=env, track=track, task_run=task_run)


def test_the_canons_own_gate_groups_a_push_by_its_commit() -> None:
    """A push to main cannot replace another push's pending gate (#1617).

    Read on the file itself, not through the lint, so the row holds
    even if the lint's wanted line were weakened with it.
    """
    assert GROUP in GATE
    assert "github.sha" in GROUP


def test_a_trailing_comment_on_cancel_passes(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """A comment after the wanted line does not change it."""
    assert_ok(
        planted(CANCEL, CANCEL.rstrip("\n") + " # see #1195\n"),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_a_workflow_that_is_not_a_gate_caller_is_not_held(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """Only a caller of ci.yml owes the group."""
    other = planted(
        "uses: monumental-archive/.github/.github/workflows/ci.yml@",
        "uses: monumental-archive/.github/.github/workflows/slsa.yml@",
    )
    assert_ok(
        other.replace(GROUP, OLD_GROUP).replace(CANCEL, OLD_CANCEL),
        env=env,
        track=track,
        task_run=task_run,
    )


# Each planted defect reds with the stated message.
def assert_red(
    workflow: str,
    *,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> None:
    """Assert exit 1 and exactly the concurrency message on stderr."""
    done = lint(workflow, env=env, track=track, task_run=task_run)
    assert done.returncode == 1, done.stdout
    assert done.stderr == MESSAGE
    assert not done.stdout


def test_the_pre_1195_stub_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The stub every repository carried before #1195."""
    assert_red(
        planted(GROUP, OLD_GROUP).replace(CANCEL, OLD_CANCEL),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_the_pre_1617_group_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """Every push to the default branch shares the ref's one group."""
    assert_red(planted(GROUP, PRE_1617_GROUP), env=env, track=track, task_run=task_run)


def test_a_group_on_the_ref_alone_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The shared group alone, cancel already right."""
    assert_red(planted(GROUP, OLD_GROUP), env=env, track=track, task_run=task_run)


def test_cancel_true_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """A push to main may still be cancelled."""
    assert_red(planted(CANCEL, OLD_CANCEL), env=env, track=track, task_run=task_run)


def test_cancel_false_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """Five pushes to a pull request would run five gates."""
    assert_red(
        planted(CANCEL, "  cancel-in-progress: false\n"),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_a_missing_cancel_line_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """Absent is not the expression."""
    assert_red(planted(CANCEL, ""), env=env, track=track, task_run=task_run)


def test_a_missing_concurrency_block_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """No group at all is not the group."""
    assert_red(
        planted("concurrency:\n" + GROUP + CANCEL, ""),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_a_second_cancel_line_that_disagrees_is_red(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """One right line does not excuse a wrong one."""
    assert_red(
        STUB.replace(
            "    uses: monumental-archive",
            "    concurrency:\n"
            "      group: x\n"
            "      cancel-in-progress: true\n"
            "    uses: monumental-archive",
        ),
        env=env,
        track=track,
        task_run=task_run,
    )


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


@pytest.mark.usefixtures("caller")
def test_the_task_body_hands_the_helper_the_canon(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> None:
    """fix:gate-stub's body names the canon from `belt identity` and fixes."""
    with tempfile.TemporaryDirectory() as tmp:
        flows = Path(tmp) / ".github" / "workflows"
        flows.mkdir(parents=True)
        gate = flows / "gate.yml"
        gate.write_text(planted(GROUP, PRE_1617_GROUP))
        done = run(
            Path(tmp),
            "fix:gate-stub",
            env=env,
            track=track,
            task_run=task_run,
        )
        after = gate.read_text()
    assert done.returncode == 0, done.stderr
    assert after == STUB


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
