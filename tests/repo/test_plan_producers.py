"""lint:plan-producers on the canon's own policy and workflows (#833).

The join's rows are tests/unit/test_plan_producers.py's, on planted
trees. These read the delivered tree itself: the canon's own policy
and its own workflows must join clean as they stand, so a class added
to `slsa/policy.json` without a producer reds this file too,
not only the gate. They read them as the command does, the tracked
files through `plan_producers.read`; the last row runs the task's own
file in the canon, end to end.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import plan_producers as pp
from belt import stele_findings, tracked
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

TASK = "lint:plan-producers"


@pytest.fixture
def delivered(
    monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> tuple[pp.Policy, dict[str, pp.Leg]]:
    """Read the canon's real policy and its real producer surface.

    Returns:
        The decoded policy and the legs the check reads.

    """
    as_task(TASK)
    monkeypatch.chdir(repo_support.CANON)
    return pp.read(stele_findings.POLICY, tracked.tracked(*pp.WORKFLOWS))


def test_the_delivered_tree_joins_clean(
    delivered: tuple[pp.Policy, dict[str, pp.Leg]],
) -> None:
    """Every planned obligation the org declares has its producer."""
    policy, files = delivered
    assert pp.judge(policy, files) == []


def test_the_policy_declares_planned_obligations(
    delivered: tuple[pp.Policy, dict[str, pp.Leg]],
) -> None:
    """An empty obligation set would make every row above vacuous."""
    policy, _ = delivered
    assert policy.planned


def test_the_crate_class_is_among_them(
    delivered: tuple[pp.Policy, dict[str, pp.Leg]],
) -> None:
    """The defect's own class, joined rather than merely present.

    stele writes the crate plan (stele#396, #1371): the leg names its
    class, and the prefix is the policy's own, read back here.
    """
    policy, files = delivered
    assert ("rust-crate", "sbom-cargo-") in policy.planned
    crate = files[".github/workflows/build-rust-crate.yml"]
    assert ("rust-crate", "sbom-cargo-") in pp.markers(crate)[0]
    assert "sbom-cargo-" in pp.emitted(crate, policy)
    assert pp.emitted(crate, pp.Policy(frozenset(), frozenset())) == set()


def test_the_task_joins_the_canon_through_the_belt(
    env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """The task's one belt start reads the canon's tracked files and joins them."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=repo_support.CANON,
        env=env(ORG_BELT_DIR=str(repo_support.MISE), ORG_PYTHON=sys.executable)
        | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("plan-producers: ")
    assert " planned obligation(s) joined to their producers across " in done.stdout
