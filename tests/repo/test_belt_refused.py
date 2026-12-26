"""Table tests for a belt that refuses to answer (#1988, #3288).

The belt's `[env]` sets ORG_BELT_REFUSED to one line when the belt was
stated with a pin (ORG_BELT_PIN, the clone's `belt-dir.toml`, #2190)
that is not the pin the invoking tree's own gate stub names;
mise/findings.sh, which BASH_ENV sources before every task body, prints
it and exits 1. So a belt task refuses in a tree whose statement names
another pin, in a nested worktree with no belt of its own whose
parent's answers, and where the copy that answers is no longer the
pin's bytes (#3288).

Each row plants a consumer and the cache trees of two shas, A and B,
each a whole belt (support.belt) whose config.toml is a stub holding
the belt's REAL `ORG_BELT_DIR`, `ORG_BELT_REFUSED` and `BASH_ENV`
lines, read out of mise/config.toml, plus one file task (#2189). A
belt is given to a tree as the hooks' `belt` job gives it: the two
copies and the statement beside them (repo_support.belt_statement). A
real mise renders the templates, as it does for every task (`{{ cwd }}`
is mise's own, so nothing else renders it truly); the value it renders is then handed to
the task's file as mise hands it, under the `task_run` fixture, and one
row runs the task through mise itself.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

CANON = repo_support.CANON
A = "a" * 40
B = "b" * 40
TASK = "lint:probe"
PROBE = "#!/usr/bin/env bash\nset -euo pipefail\necho ran\n"
OWNER_REPO = "example-org/.github"
REMEDY = "Run: mise x lefthook -- lefthook run post-checkout"
CHANGED = f"this tree's copy of the belt has changed since its last hook. {REMEDY}\n"
# Each of a clone's two files, and the belt's file it is a copy of.
COPIES = {
    ".config/mise/conf.d/belt.toml": "config.toml",
    ".config/mise/mise.lock": "mise.lock",
}


def belt_lines() -> str:
    """Read the belt's own lines this stub carries, verbatim.

    Returns:
        A TOML document: the three `[env]` lines and the probe task.

    """
    config = CANON / "mise" / "config.toml"
    found = repo_support.config_lines(
        config, "env", "ORG_BELT_DIR", "ORG_BELT_REFUSED", "BASH_ENV"
    )
    return (
        "[env]\n"
        f"{found['ORG_BELT_DIR']}\n"
        f"{found['ORG_BELT_REFUSED']}\n"
        f"{found['BASH_ENV']}\n"
        f'[tasks."{TASK}"]\n'
        'file = "{{ env.ORG_BELT_DIR }}/tasks/lint/probe"\n'
    )


def probe(store: standins.Store, tree: Path) -> None:
    """Plant the probe task's file in a planted belt."""
    store.plant(tree / "mise" / "tasks" / "lint" / "probe", PROBE)


def run(
    argv: list[str], cwd: Path, env: dict[str, str], *, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run one command, its output captured as text, within two minutes.

    Returns:
        The run.

    """
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=check,
        timeout=120,
    )


def refusal(answering: str, pinned: str) -> str:
    """Name the one line a refused task prints.

    Returns:
        The line, with its newline.

    """
    return f"the belt answering is {answering}; this tree pins {pinned}. {REMEDY}\n"


def stub(tree: Path, sha: str, name: str = "gate.yml") -> None:
    """Write a workflow in `tree` pinning the canon at `sha`, untracked."""
    wf = tree / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / name).write_text(
        "jobs:\n  ci:\n"
        f"    uses: {OWNER_REPO}/.github/workflows/ci.yml@{sha} # v1.0.0\n",
    )


class Planted:
    """The cache trees of A and B, and a consumer with no pin yet."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        belt: repo_support.Belt,
        env: support.Env,
        task_run: repo_support.TaskRunner,
        store: standins.Store,
    ) -> None:
        """Plant both cache trees and an empty consumer repository."""
        self.task_run = task_run
        self.plant_belt = belt
        self.make_env = env
        self.tmp = tmp_path
        self.home = self.tmp / "home"
        self.home.mkdir()
        stub = belt_lines()
        self.trees = {}
        for sha in (A, B):
            tree = self.tmp / "cache" / "org-belt" / sha
            self.plant_belt(tree, stubs={"config.toml": stub})
            probe(store, tree)
            self.trees[sha] = tree
        self.repo = self.tmp / "consumer"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main", ".")

    def env(self, **extra: str) -> dict[str, str]:
        """Build the row's environment, every mise directory its own.

        Returns:
            The environment.

        """
        return self.make_env(
            self.home,
            MISE_CONFIG_DIR=str(self.tmp / "mise-config"),
            MISE_DATA_DIR=str(self.tmp / "mise-data"),
            MISE_CACHE_DIR=str(self.tmp / "mise-cache"),
            MISE_STATE_DIR=str(self.tmp / "mise-state"),
            MISE_TRUSTED_CONFIG_PATHS=str(self.tmp),
            MISE_OFFLINE="1",
            MISE_YES="1",
            MISE_AUTO_INSTALL="0",
            MISE_TASK_RUN_AUTO_INSTALL="0",
            **extra,
        )

    def git(self, cwd: Path, *args: str) -> None:
        """Run git in `cwd`, checked."""
        run(["git", *args], cwd, self.env(), check=True)

    def pin(self, tree: Path, sha: str) -> None:
        """Write `tree`'s gate stub pinning `sha`, and track it.

        The pin is read from tracked workflows only (#2018), so a stub
        is staged as a commit would have it.
        """
        stub(tree, sha)
        self.git(tree, "add", ".github/workflows/gate.yml")

    def link(self, tree: Path, sha: str, belt: Path | None = None) -> None:
        """Give `tree` a belt's two files, stated with `sha` as the hook does.

        The belt is the cache tree of `sha` unless `belt` names another.
        """
        where = belt or self.trees[sha]
        conf = tree / ".config" / "mise" / "conf.d"
        conf.mkdir(parents=True, exist_ok=True)
        for rel, name in COPIES.items():
            shutil.copy(where / "mise" / name, tree / rel)
        (conf / "belt-dir.toml").write_text(repo_support.belt_statement(where, sha))

    def mise(
        self, where: Path, *args: str, **extra: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the real mise in `where`.

        Returns:
            The run.

        """
        return run(["mise", *args], where, self.env(**extra))

    def rendered(self, where: Path, **extra: str) -> dict[str, str]:
        """Ask mise for the environment it renders in `where`.

        Returns:
            `mise env --json`, decoded.

        """
        done = subprocess.run(
            ["mise", "env", "--json"],
            cwd=where,
            env=self.env(**extra),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr.decode()
        loaded = decoded.as_object(decoded.load_json(done.stdout), "mise env")
        return {k: decoded.as_str(v, k) for k, v in loaded.items()}

    def task(self, where: Path, **extra: str) -> subprocess.CompletedProcess[str]:
        """Run the probe's file as mise runs a task, in `where`.

        ORG_BELT_REFUSED and BASH_ENV are what mise rendered there, so
        the file meets the refusal exactly as a belt task does.

        Returns:
            The run.

        """
        rendered = self.rendered(where, **extra)
        as_mise = self.task_run(TASK, PROBE)
        given = {k: rendered[k] for k in ("ORG_BELT_REFUSED", "BASH_ENV")}
        return run(as_mise.argv, where, self.env(**(extra | as_mise.env | given)))

    def assert_refused(self, where: Path, answering: str, pinned: str) -> None:
        """Assert the task refuses in `where`, naming both shas, and runs nothing."""
        self.assert_says(where, refusal(answering, pinned))

    def assert_says(self, where: Path, line: str) -> None:
        """Assert the task refuses in `where` with `line`, and runs nothing."""
        done = self.task(where)
        assert done.returncode == 1, done.stdout
        assert (done.stdout, done.stderr) == ("", line)

    def assert_runs(self, where: Path, **extra: str) -> None:
        """Assert the task runs in `where`, with nothing refused."""
        assert not self.rendered(where, **extra)["ORG_BELT_REFUSED"]
        done = self.task(where, **extra)
        assert (done.returncode, done.stderr) == (0, "")
        assert done.stdout == "ran\n"


@pytest.fixture
def planted(
    tmp_path: Path,
    belt: repo_support.Belt,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, belt=belt, env=env, task_run=task_run, store=store)


def test_a_link_to_another_pin_refuses(planted: Planted) -> None:
    """Pin B, link A: exit 1, one line naming A, B and the remedy."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, A)
    planted.assert_refused(planted.repo, A, B)


def test_a_belt_not_named_by_a_sha_is_refused_by_its_pin(
    planted: Planted, belt: repo_support.Belt
) -> None:
    """A belt tree not named by a sha, stated with pin A; the tree pins B.

    Refused naming both shas. Fails before #2190: the belt's sha was the
    name of its directory, and this one was named by its path.
    """
    elsewhere = planted.tmp / "a belt"
    belt(elsewhere, stubs={"config.toml": belt_lines()})
    planted.pin(planted.repo, B)
    planted.link(planted.repo, A, elsewhere)
    planted.assert_refused(planted.repo, A, B)


def test_a_link_to_the_pin_runs(planted: Planted) -> None:
    """Pin B, link B: the task runs."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, B)
    planted.assert_runs(planted.repo)


def test_the_refusal_holds_from_a_subdirectory(planted: Planted) -> None:
    """Invoked below the top: the tree is still the one judged."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, A)
    below = planted.repo / "src" / "it's here"
    below.mkdir(parents=True)
    planted.assert_refused(below, A, B)


def test_mise_run_itself_refuses(planted: Planted) -> None:
    """Through `mise run`: the task's body never runs."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, A)
    done = planted.mise(planted.repo, "run", TASK)
    assert done.returncode == 1, done.stdout
    assert "ran" not in done.stdout
    assert refusal(A, B) in done.stderr


def test_a_nested_worktree_with_no_link_refuses(planted: Planted) -> None:
    """Parent pinned and linked to A; a worktree inside it pins B, unlinked."""
    planted.pin(planted.repo, A)
    planted.git(planted.repo, "add", "-A")
    planted.git(planted.repo, "commit", "-q", "-m", "pin A")
    planted.link(planted.repo, A)
    nested = planted.repo / ".claude" / "worktrees" / "lane"
    planted.git(planted.repo, "worktree", "add", "-q", "-b", "lane", str(nested))
    planted.pin(nested, B)
    assert not (nested / ".config").exists()
    planted.assert_refused(nested, A, B)


def test_a_nested_worktree_on_its_parents_pin_runs(planted: Planted) -> None:
    """The same nesting, the same pin: the belt answering is the pinned."""
    planted.pin(planted.repo, A)
    planted.git(planted.repo, "add", "-A")
    planted.git(planted.repo, "commit", "-q", "-m", "pin A")
    planted.link(planted.repo, A)
    nested = planted.repo / ".claude" / "worktrees" / "lane"
    planted.git(planted.repo, "worktree", "add", "-q", "-b", "lane", str(nested))
    planted.assert_runs(nested)


def test_a_belt_named_by_the_global_carrier_runs(planted: Planted) -> None:
    """Carrier 1, MISE_GLOBAL_CONFIG_FILE, named on purpose: runs."""
    planted.pin(planted.repo, B)
    named = str(planted.trees[A] / "mise" / "config.toml")
    planted.assert_runs(planted.repo, MISE_GLOBAL_CONFIG_FILE=named)


def test_the_canons_own_tree_runs(
    planted: Planted, belt: repo_support.Belt, store: standins.Store
) -> None:
    """Carrier 2: the tree is its own belt, whatever stub or link it holds."""
    belt(planted.repo, stubs={"config.toml": belt_lines()})
    probe(store, planted.repo)
    statement = ".config/mise/conf.d/belt-dir.toml"
    own = repo_support.config_lines(CANON / statement, "env", "ORG_BELT_DIR")
    planted.pin(planted.repo, B)
    planted.link(planted.repo, A)
    (planted.repo / statement).write_text(f"[env]\n{own['ORG_BELT_DIR']}\n")
    planted.assert_runs(planted.repo)


def test_an_untracked_stray_does_not_choose_the_pin(planted: Planted) -> None:
    """Tracked stub pins B, linked B; an untracked stray pinning A sorts first.

    Fails before #2018: the glob read the stray, so the right belt
    was refused.
    """
    planted.pin(planted.repo, B)
    stub(planted.repo, A, "a-stray.yml")
    planted.link(planted.repo, B)
    planted.assert_runs(planted.repo)


def test_an_untracked_stray_does_not_excuse_a_wrong_link(planted: Planted) -> None:
    """Tracked stub pins B, linked A; a stray pinning A: still refused."""
    planted.pin(planted.repo, B)
    stub(planted.repo, A, "a-stray.yml")
    planted.link(planted.repo, A)
    planted.assert_refused(planted.repo, A, B)


def test_a_tree_with_no_pin_runs(planted: Planted) -> None:
    """No gate stub: nothing to compare, nothing refused."""
    planted.link(planted.repo, A)
    planted.assert_runs(planted.repo)


@pytest.mark.parametrize("rel", COPIES, ids=["config", "lock"])
def test_a_copy_changed_since_the_hook_is_refused_by_name(
    rel: str, planted: Planted
) -> None:
    """The pin's own belt, one of its two files changed: the remedy is named.

    Fails before #3288: nothing compared the clone's files with the pin's.
    """
    planted.pin(planted.repo, B)
    planted.link(planted.repo, B)
    with (planted.repo / rel).open("a") as file:
        file.write("# written in the clone\n")
    planted.assert_says(planted.repo, CHANGED)


def test_a_copy_gone_since_the_hook_is_refused(planted: Planted) -> None:
    """The lock deleted: mise would hold the belt's tools to no lock."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, B)
    (planted.repo / ".config/mise/mise.lock").unlink()
    planted.assert_says(planted.repo, CHANGED)


def test_a_parents_changed_copy_answers_no_nested_worktree(planted: Planted) -> None:
    """The copy judged is the one that answers, which here is the parent's."""
    planted.pin(planted.repo, A)
    planted.git(planted.repo, "commit", "-q", "-m", "pin A")
    planted.link(planted.repo, A)
    nested = planted.repo / ".claude" / "worktrees" / "lane"
    planted.git(planted.repo, "worktree", "add", "-q", "-b", "lane", str(nested))
    (planted.repo / ".config/mise/mise.lock").write_text("")
    planted.assert_says(nested, CHANGED)


def test_a_tree_an_older_hook_linked_is_not_refused(planted: Planted) -> None:
    """Both files still links into the pin's cache tree: the same bytes."""
    planted.pin(planted.repo, B)
    planted.link(planted.repo, B)
    for rel, name in COPIES.items():
        (planted.repo / rel).unlink()
        (planted.repo / rel).symlink_to(planted.trees[B] / "mise" / name)
    planted.assert_runs(planted.repo)


class OnlyTasksRefuse(Planted):
    """A refused tree: mise's own commands still work, so the remedy can run."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        belt: repo_support.Belt,
        env: support.Env,
        task_run: repo_support.TaskRunner,
        store: standins.Store,
    ) -> None:
        """Plant the refused tree: pin B, link A."""
        super().__init__(tmp_path, belt=belt, env=env, task_run=task_run, store=store)
        self.pin(self.repo, B)
        self.link(self.repo, A)


@pytest.fixture
def only_tasks_refuse(
    tmp_path: Path,
    belt: repo_support.Belt,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> OnlyTasksRefuse:
    """Give each row its own OnlyTasksRefuse.

    Returns:
        The row's OnlyTasksRefuse.

    """
    return OnlyTasksRefuse(tmp_path, belt=belt, env=env, task_run=task_run, store=store)


def test_mise_env_exits_0(only_tasks_refuse: OnlyTasksRefuse) -> None:
    """`mise env` renders the refusal and exits 0."""
    assert only_tasks_refuse.rendered(only_tasks_refuse.repo)[
        "ORG_BELT_REFUSED"
    ] == refusal(A, B).rstrip("\n")


def test_mise_install_exits_0(only_tasks_refuse: OnlyTasksRefuse) -> None:
    """`mise install` runs no task body, and exits 0."""
    done = only_tasks_refuse.mise(only_tasks_refuse.repo, "install")
    assert done.returncode == 0, done.stderr
