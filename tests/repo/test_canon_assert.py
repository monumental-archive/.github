"""The canon's stele audits run as mise runs their task files (#2191).

Each row plants a git tree and a stub `stele` on PATH, as
tests/unit/test_canon_assert.py's rows do, and runs one task's file:
audit:attestations, audit:blast-radius, audit:caller-permissions,
audit:release-tags or audit:source-vsa. It asserts the exit status,
every line printed and what the task handed stele: the skip off the
canon, each task's arguments on a pass, and its red on a missing
input.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import canon_assert
from belt.stele_findings import POLICY
from tests.repo import support as repo_support
from tests.support.canon_assert import (
    EVIDENCE,
    FAIL,
    NEVER_SKIPS,
    ONE,
    OWNER,
    SEVERAL,
    SKIPPED,
    TASK,
    Planted,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support.standins import Store


class TaskPlanted(Planted):
    """A Planted tree whose rows run a task's file, as mise does."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
        task_run: repo_support.TaskRunner,
        store: Store,
    ) -> None:
        """Plant the tree and the stub, and name the belt the task starts."""
        super().__init__(tmp_path, request, env=env, store=store)
        self.task_run = task_run
        self.env |= {
            "ORG_CANON_DIR": str(repo_support.CANON),
            "ORG_PYTHON": sys.executable,
        }

    def task(self, name: str = TASK) -> subprocess.CompletedProcess[str]:
        """Run a task's file in the planted tree, audit:attestations' by default.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(name)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def planted(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: Store,
) -> TaskPlanted:
    """Give each row its own TaskPlanted.

    Returns:
        The row's TaskPlanted.

    """
    return TaskPlanted(tmp_path, request, env=env, task_run=task_run, store=store)


def test_the_task_skips_off_the_canon(planted: TaskPlanted) -> None:
    """No tracked identity: the task says it skipped, stele never runs."""
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == SKIPPED
    assert planted.logged() == []


def test_the_task_asserts_the_evidence(planted: TaskPlanted) -> None:
    """The canon with the policy: the task's file calls stele, PASS."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{TASK}: stele: PASS"]
    assert done.stderr.splitlines() == ["stub stele: walking"]
    assert planted.logged() == ["\t".join(EVIDENCE)]


def test_the_task_asserts_the_blast_radius(planted: TaskPlanted) -> None:
    """audit:blast-radius' file: the policy and the VEX directory, PASS."""
    planted.plant(canon_assert.IDENTITY, POLICY, "security/vex/one.json")
    done = planted.task("audit:blast-radius")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["audit:blast-radius: stele: PASS"]
    call = ["assert", "blast-radius", "--json", "--org", OWNER, "--policy", POLICY]
    assert planted.logged() == ["\t".join([*call, "--vex", "security/vex"])]


def test_the_blast_radius_reds_on_no_vex(planted: TaskPlanted) -> None:
    """audit:blast-radius' file with no VEX tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    done = planted.task("audit:blast-radius")
    assert done.returncode == canon_assert.EXIT_RED
    expected = [f"audit:blast-radius: {SEVERAL} security/vex", NEVER_SKIPS]
    assert done.stderr.splitlines() == expected
    assert planted.logged() == []


PERMISSIONS = "audit:caller-permissions"
GRANTS = [
    "assert",
    "permissions",
    "--json",
    "--org",
    OWNER,
    "--policy",
    POLICY,
    "--tree",
    ".",
]


def test_the_task_asserts_the_grants(planted: TaskPlanted) -> None:
    """audit:caller-permissions' file: the policy and the tree, PASS."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    done = planted.task(PERMISSIONS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{PERMISSIONS}: stele: PASS"]
    assert planted.logged() == ["\t".join(GRANTS)]


def test_a_short_grant_names_the_fix(planted: TaskPlanted) -> None:
    """audit:caller-permissions' file on a FAIL: stele's, then the fix."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    planted.answer(FAIL, 1)
    done = planted.task(PERMISSIONS)
    assert done.returncode == 1
    assert done.stdout.splitlines() == [f"{PERMISSIONS}: stele: FAIL"]
    expected = [
        "stub stele: walking",
        f"{PERMISSIONS}: planted-org/repo@v1.0.0: evidence-complete: no provenance",
        f"{PERMISSIONS}: a consumer's grant is below what canon",
        "  HEAD's callee asks for — its next pin bump dies as",
        "  startup_failure. Fix the stub before or with the bump (#358).",
    ]
    assert done.stderr.splitlines() == expected
    assert planted.logged() == ["\t".join(GRANTS)]


TAGS = "audit:release-tags"


def test_the_task_asserts_the_tags(planted: TaskPlanted) -> None:
    """audit:release-tags' file: the policy alone, PASS."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    done = planted.task(TAGS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{TAGS}: stele: PASS"]
    call = ["assert", "tags", "--json", "--org", OWNER, "--policy", POLICY]
    assert planted.logged() == ["\t".join(call)]


def test_the_tags_red_on_no_policy(planted: TaskPlanted) -> None:
    """audit:release-tags' file with no policy tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY)
    done = planted.task(TAGS)
    assert done.returncode == canon_assert.EXIT_RED
    assert done.stderr.splitlines() == [f"{TAGS}: {ONE} {POLICY}", NEVER_SKIPS]
    assert planted.logged() == []


CHAINS = "audit:source-vsa"


def test_the_task_asserts_the_chains(planted: TaskPlanted) -> None:
    """audit:source-vsa's file: the policy alone, PASS."""
    planted.plant(canon_assert.IDENTITY, POLICY)
    done = planted.task(CHAINS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{CHAINS}: stele: PASS"]
    call = ["assert", "chains", "--json", "--org", OWNER, "--policy", POLICY]
    assert planted.logged() == ["\t".join(call)]


def test_the_chains_red_on_no_policy(planted: TaskPlanted) -> None:
    """audit:source-vsa's file with no policy tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY)
    done = planted.task(CHAINS)
    assert done.returncode == canon_assert.EXIT_RED
    assert done.stderr.splitlines() == [f"{CHAINS}: {ONE} {POLICY}", NEVER_SKIPS]
    assert planted.logged() == []
