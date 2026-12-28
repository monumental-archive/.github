"""lint:audit-scheduled's task body, run as a child (#358 seam 1, #1355, #1858).

This file holds the task half. tests/unit/test_audit_scheduled.py holds the
in-process rows of belt/audit_scheduled.py. The task's own file runs in
a planted tree that carries a belt config and workflows. Its second half (the
repository's OWN audit tasks) asks mise for the task list
(belt/own_audits.py, tests/unit/test_own_audits.py), so mise here is a
stand-in first on PATH (support.mise_stub): it lists only the belt's
audit tasks for the belt-half rows, and one task of the repository's own
beside them for the repository-half rows.

The row that matters for #1355: `audit:mutants` runs from
repo-mutants.yml, its own workflow. A scheduler counts wherever it lives
under .github/workflows/, and the red message names repo-mutants.yml
among the places a task may be run from.

The rows that matter for #1858: a repository's own audit tasks are
collected by repo-own-audits.yml and by nothing else. A tree whose only
caller is that workflow passes; a tree whose only caller is the retired
single audit workflow is red, by name.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

BELT = repo_support.MISE
# The belt's audit tasks the planted config names, both the real belt's.
BELT_AUDITS = ("audit:fuzz", "audit:mutants")
CANON = "monumental-archive/.github/.github/workflows"
PIN = "6d6916fcdaa4e632bd12af51e8240af6b597d75e # v1.71.1"
# The retired single audit workflow (#1858), spelled in two parts so the
# tree-wide search for its name stays empty outside CHANGELOG.md.
RETIRED = "repo-" + "audit.yml"
CONFIG = '[tasks."audit:fuzz"]\nrun = "x"\n\n[tasks."audit:mutants"]\nrun = "x"\n'


class Scheduled:
    """A planted belt config and workflows; the lint's verdict on them."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        track: support.Track,
        task_run: repo_support.TaskRunner,
        store: standins.Store,
    ) -> None:
        """Plant a tree with two belt audit tasks; mise lists only those."""
        self.task_run = task_run
        self.make_env = env
        self.track_tree = track
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        (self.tree / "mise").mkdir(parents=True)
        (self.tree / "mise" / "config.toml").write_text(CONFIG)
        (self.tree / ".github" / "workflows").mkdir(parents=True)
        bin_dir = support.mise_stub(
            store, self.tmp / "bin", support.listing(*BELT_AUDITS)
        )
        self.env = self.make_env(ORG_BELT_DIR=str(BELT), ORG_PYTHON=sys.executable)
        self.env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"

    def workflow(self, name: str, task: str) -> None:
        """Plant a workflow whose one step runs one audit task."""
        (self.tree / ".github" / "workflows" / name).write_text(
            f"jobs:\n  a:\n    steps:\n      - run: mise run audit:{task}\n"
        )

    def run_lint(
        self, untracked: tuple[str, ...] = ()
    ) -> subprocess.CompletedProcess[str]:
        """Run the task body in the planted tree, tracking all but `untracked`.

        Returns:
            The finished process.

        """
        self.track_tree(self.tree)
        if untracked:
            rm = ["git", "rm", "-q", "--cached", "--", *untracked]
            subprocess.run(rm, cwd=self.tree, env=self.env, check=True)
        as_mise = self.task_run("lint:audit-scheduled")
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def scheduled(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> Scheduled:
    """Give each row its own Scheduled.

    Returns:
        The row's Scheduled.

    """
    return Scheduled(tmp_path, env=env, track=track, task_run=task_run, store=store)


def test_mutants_scheduled_by_its_own_workflow(scheduled: Scheduled) -> None:
    """repo-mutants.yml counts as the scheduler of audit:mutants."""
    scheduled.workflow("repo-dependencies.yml", "fuzz")
    scheduled.workflow("repo-mutants.yml", "mutants")
    done = scheduled.run_lint()
    assert done.returncode == 0, done.stderr
    expected = [
        "lint:audit-scheduled: 2 belt audit task(s), every one scheduled",
        "lint:audit-scheduled: this repository defines no audit:* of its own",
    ]
    assert done.stdout.splitlines() == expected


def test_an_untracked_belt_config_holds_nothing_to_schedule(
    scheduled: Scheduled,
) -> None:
    """mise/config.toml on disk, not in git: no belt half (#2013)."""
    scheduled.workflow("repo-dependencies.yml", "fuzz")
    done = scheduled.run_lint(untracked=("mise/config.toml",))
    assert done.returncode == 0, done.stderr
    expected = [
        "lint:audit-scheduled: this repository defines no audit:* of its own",
    ]
    assert done.stdout.splitlines() == expected


def test_unscheduled_task_is_red_and_names_the_schedulers(scheduled: Scheduled) -> None:
    """No workflow runs audit:mutants: red, and repo-mutants.yml named."""
    scheduled.workflow("repo-dependencies.yml", "fuzz")
    done = scheduled.run_lint()
    assert done.returncode == 1
    expected = [
        (
            "lint:audit-scheduled: belt audit task(s) no workflow ever runs:"
            " audit:mutants"
        ),
        (
            "  schedule each in .github/workflows/ (slsa.yml or a sibling,"
            " publish.yml, a"
        ),
        (
            "  repo-*.yml subject workflow or repo-mutants.yml) or delete the"
            " task — a check"
        ),
        "  nobody runs is a claim, not a check (#358 seam 1).",
    ]
    assert done.stderr.splitlines() == expected


class OwnTasks:
    """The repository half: its own audit tasks need a collecting caller."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        canon: repo_support.Canon,
        env: support.Env,
        track: support.Track,
        store: standins.Store,
    ) -> None:
        """Plant a consumer tree (no belt config) defining one audit task."""
        self.plant_canon = canon
        self.make_env = env
        self.track_tree = track
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        (self.tree / ".github" / "workflows").mkdir(parents=True)
        listing = support.listing(*BELT_AUDITS, "audit:custom")
        bin_dir = support.mise_stub(store, self.tmp / "bin", listing)
        canon_dir = self.plant_canon(self.tmp / "canon", "security/identity.toml")
        self.env = self.make_env(
            ORG_BELT_DIR=str(canon_dir / "mise"),
            ORG_CANON_DIR=str(canon_dir),
            ORG_PYTHON=sys.executable,
        )
        self.env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)

    def caller(self, name: str, callee: str) -> None:
        """Plant a stub whose one job calls a canon workflow by pin."""
        (self.tree / ".github" / "workflows" / name).write_text(
            f"jobs:\n  a:\n    uses: {CANON}/{callee}@{PIN}\n"
        )

    def run_lint(
        self, task_run: repo_support.TaskRunner
    ) -> subprocess.CompletedProcess[str]:
        """Run the task in the planted tree.

        Returns:
            The finished process.

        """
        self.track_tree(self.tree)
        as_mise = task_run("lint:audit-scheduled")
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def own_tasks(
    tmp_path: Path,
    canon: repo_support.Canon,
    env: support.Env,
    track: support.Track,
    store: standins.Store,
) -> OwnTasks:
    """Give each row its own OwnTasks.

    Returns:
        The row's OwnTasks.

    """
    return OwnTasks(tmp_path, canon=canon, env=env, track=track, store=store)


def test_the_own_audits_caller_collects_them(
    own_tasks: OwnTasks, task_run: repo_support.TaskRunner
) -> None:
    """A tree whose only caller is repo-own-audits.yml passes."""
    own_tasks.caller("own-audits.yml", "repo-own-audits.yml")
    done = own_tasks.run_lint(task_run)
    assert done.returncode == 0, done.stderr
    expected = (
        "lint:audit-scheduled: 1 repo-defined audit task(s),"
        " collected by repo-own-audits.yml\n"
    )
    assert (done.stdout, done.stderr) == (expected, "")


def test_the_retired_caller_collects_nothing(
    own_tasks: OwnTasks, task_run: repo_support.TaskRunner
) -> None:
    """A tree whose only caller is the retired workflow is red, by name."""
    own_tasks.caller("audit.yml", RETIRED)
    done = own_tasks.run_lint(task_run)
    assert done.returncode == 1, done.stdout
    expected = [
        (
            "lint:audit-scheduled: repo-defined audit task(s) no workflow"
            " runs: audit:custom"
        ),
        '  add [workflows."own-audits.yml"] to .github/canon.toml and run',
        "  mise run fix:canon-files: the workflow it writes",
        ("  calls repo-own-audits.yml and runs every audit:* this repository defines,"),
        "  or run each from a workflow here — or delete the task. A check",
        "  nobody runs is a claim, not a check (#358 seam 1, #704).",
    ]
    assert done.stderr.splitlines() == expected


def test_another_subject_caller_collects_nothing(
    own_tasks: OwnTasks, task_run: repo_support.TaskRunner
) -> None:
    """A caller of a belt-only subject workflow runs no repository task."""
    own_tasks.caller("records.yml", "repo-records.yml")
    done = own_tasks.run_lint(task_run)
    assert done.returncode == 1, done.stdout
    assert done.stderr.startswith(
        "lint:audit-scheduled: repo-defined audit task(s) no workflow"
        " runs: audit:custom\n"
    ), done.stderr
