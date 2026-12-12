"""Table tests for lint:gate-stub's and fix:gate-stub's task bodies (#1195, #1617).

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

The tasks under test are their own files (mise/tasks/lint/gate-stub and
mise/tasks/fix/gate-stub, #2189), run by bash in a planted tree — not a
copy of them — so a change to either has to face these rows. The lint's
logic is belt/gate_stub.py (#1911), whose rows in process
tests/unit/test_gate_stub.py holds, each concurrency line alone among
them; the fixer's is belt/gate_stub_fix.py, whose rows
tests/repo/test_gate_stub_fix.py holds, linting what it wrote through
`lint` here.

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

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

CANON = repo_support.CANON
BELT = CANON / "mise"

# The template every repository copies, and the canon's own gate.
STUB = CANON / "workflow-templates" / "ci.yml"
GATE = CANON / ".github" / "workflows" / "gate.yml"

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


def run(
    tree: Path,
    task: str = "lint:gate-stub",
    *,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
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
    task_run: repo_support.TaskRunner,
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


def planted(old: str, new: str) -> str:
    """Return the canon's stub with one line swapped.

    Returns:
        The stub text with the swap made.

    Raises:
        ValueError: the line to swap is not in the stub exactly once, so
            the row would plant nothing.

    """
    stub = STUB.read_text()
    if stub.count(old) != 1:
        raise ValueError(f"the stub no longer carries exactly one {old!r}")
    return stub.replace(old, new)


# The shapes the lint must pass.
def assert_ok(
    workflow: str,
    *,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
) -> None:
    """Assert a clean pass with the ok line and nothing on stderr."""
    done = lint(workflow, env=env, track=track, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:gate-stub: ok\n"
    assert not done.stderr


def test_the_canons_stub_passes(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """The template every repository copies is clean."""
    assert_ok(STUB.read_text(), env=env, track=track, task_run=task_run)


def test_the_canons_own_gate_passes(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """The canon's self-applied gate is clean."""
    assert_ok(GATE.read_text(), env=env, track=track, task_run=task_run)


def test_the_canons_own_gate_groups_a_push_by_its_commit() -> None:
    """A push to main cannot replace another push's pending gate (#1617).

    Read on the file itself, not through the lint, so the row holds
    even if the lint's wanted line were weakened with it.
    """
    assert GROUP in GATE.read_text()
    assert "github.sha" in GROUP


# Each planted defect reds with the stated message.
def assert_red(
    workflow: str,
    *,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
) -> None:
    """Assert exit 1 and exactly the concurrency message on stderr."""
    done = lint(workflow, env=env, track=track, task_run=task_run)
    assert done.returncode == 1, done.stdout
    assert done.stderr == MESSAGE
    assert not done.stdout


def test_the_pre_1195_stub_is_red(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """The stub every repository carried before #1195."""
    assert_red(
        planted(GROUP, OLD_GROUP).replace(CANCEL, OLD_CANCEL),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_the_pre_1617_group_is_red(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """Every push to the default branch shares the ref's one group."""
    assert_red(planted(GROUP, PRE_1617_GROUP), env=env, track=track, task_run=task_run)


def test_cancel_false_is_red(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """Five pushes to a pull request would run five gates."""
    assert_red(
        planted(CANCEL, "  cancel-in-progress: false\n"),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_a_missing_concurrency_block_is_red(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """No group at all is not the group."""
    assert_red(
        planted("concurrency:\n" + GROUP + CANCEL, ""),
        env=env,
        track=track,
        task_run=task_run,
    )


def test_a_second_cancel_line_that_disagrees_is_red(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
) -> None:
    """One right line does not excuse a wrong one."""
    assert_red(
        STUB.read_text().replace(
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


def test_the_task_body_hands_the_helper_the_canon(
    env: support.Env, track: support.Track, task_run: repo_support.TaskRunner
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
    assert after == STUB.read_text()
