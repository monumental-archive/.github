"""Table tests for caller_permissions.py, lint:caller-permissions' command (#1911).

Each row plants a git tree and a stub `stele` on PATH that logs its
arguments, says a line on stderr, prints the row's report and exits
with the row's status, then calls the command's `main` in this
process, as the launcher ends it, and asserts the exit status and
every line printed: the skip when the tree tracks no workflow and when
its one workflow is untracked (#2706), stele never run; a pass, stele
called once on the canon tree the package sits in (belt/tree.py's
`ROOT`) however many workflows; stele missing, and stele's FAIL with
its findings, each a refusal; and a call with an argument.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import caller_permissions, findings, launcher, pinned
from belt.tree import ROOT
from tests.support import shared as support
from tests.support.stele_tree import SteleTree

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:caller-permissions"
# The canon tree the package sits in: the call names it, and the stub
# stele reads no policy.
CANON = str(ROOT)
CI = ".github/workflows/ci.yml"
PASS: dict[str, object] = {
    "target": "assert permissions",
    "subject": ".",
    "verdict": "PASS",
    "findings": [],
}
FAIL: dict[str, object] = {
    "target": "assert permissions",
    "subject": ".",
    "verdict": "FAIL",
    "findings": [
        {
            "subject": ".github/workflows/release.yml",
            "assertion": "caller-grant",
            "expected": "id-token: write",
            "actual": "absent",
        }
    ],
}
FIX = [
    "lint:caller-permissions: see above — grant what the pinned canon's",
    "  callee jobs ask for, at the caller's uses: job (#358 seam 2).",
]


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command in the working directory, as the launcher ends it.

    Returns:
        The status, then stdout's and stderr's lines.

    """
    status = launcher.ended(lambda: caller_permissions.main([]))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> SteleTree:
    """Give each row its own tree, stele answering PASS, stood in as the task.

    Returns:
        The row's SteleTree.

    """
    state = SteleTree(tmp_path, TASK, env=env, store=store)
    state.answer(PASS, 0)
    state.enter(monkeypatch)
    return state


CALL = "\t".join([
    "assert",
    "permissions",
    "--json",
    "--policy",
    f"{CANON}/slsa/policy.json",
    "--tree",
    CANON,
    "--callers",
    ".",
])
SKIPPED = ["lint:caller-permissions: no workflows, skipped"]


def no_stele(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put on PATH only git, which the selection runs: no stele."""
    monkeypatch.setenv("PATH", support.git_only(bin_dir))


def test_no_workflows_is_skipped_by_name(
    planted: SteleTree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked workflow: the command says it skipped, stele never runs (#2706)."""
    assert caller_permissions.main([]) == 0
    assert capfd.readouterr() == ("\n".join([*SKIPPED, ""]), "")
    assert planted.logged() == []


def test_an_untracked_workflow_is_no_workflow(
    planted: SteleTree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: still skipped, stele never runs (#2706)."""
    planted.plant(CI, track=False)
    assert run(capfd) == (0, SKIPPED, [])
    assert planted.logged() == []


def test_stele_missing_is_refused(
    planted: SteleTree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No stele on PATH: a refusal by name, nothing run."""
    planted.plant(CI)
    no_stele(planted.tree / "bin", monkeypatch)
    with pytest.raises(findings.RefusedError) as refused:
        caller_permissions.main([])
    error = refused.value
    assert (str(error), error.subject, error.detail, error.status) == (
        "stele is not on PATH",
        "",
        (pinned.FIX,),
        1,
    )
    assert planted.logged() == []


def test_stele_missing_is_red_by_name(
    planted: SteleTree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The launcher writes it, under the task's name, with no fix for a grant."""
    planted.plant(CI)
    no_stele(planted.tree / "bin", monkeypatch)
    expected = [
        "lint:caller-permissions: stele is not on PATH",
        f"  {pinned.FIX}",
    ]
    assert run(capfd) == (1, [], expected)


def test_a_short_grant_is_red_with_the_fix(
    planted: SteleTree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A FAIL from stele: its findings, its verdict, then the fix."""
    planted.plant(CI)
    planted.answer(FAIL, 1)
    planted.enter(monkeypatch)
    expected = [
        "stub stele: walking",
        "lint:caller-permissions: .github/workflows/release.yml: caller-grant",
        "  expected: id-token: write",
        "  actual: absent",
        *FIX,
    ]
    assert run(capfd) == (1, ["lint:caller-permissions: stele: FAIL"], expected)
    assert planted.logged() == [CALL]


def test_a_pass_is_quiet(planted: SteleTree, capfd: pytest.CaptureFixture[str]) -> None:
    """A PASS from stele: its report alone, exit 0."""
    planted.plant(CI)
    assert run(capfd) == (
        0,
        ["lint:caller-permissions: stele: PASS"],
        ["stub stele: walking"],
    )
    assert planted.logged() == [CALL]


def test_every_workflow_is_one_call(
    planted: SteleTree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two workflows: one call, judging the tree's callers."""
    planted.plant(CI)
    planted.plant(".github/workflows/release.yml")
    status, out, _err = run(capfd)
    assert (status, out) == (0, ["lint:caller-permissions: stele: PASS"])
    assert planted.logged() == [CALL]


def test_an_argument_is_a_usage_error(
    planted: SteleTree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An argument: argparse's exit 2, its usage and error; stele never runs.

    The canon is the package's own tree, so nothing is handed one (#2681).
    """
    with pytest.raises(SystemExit) as ended:
        caller_permissions.main(["x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt caller-permissions [-h]",
        "belt caller-permissions: error: unrecognized arguments: x",
    ]
    assert planted.logged() == []
