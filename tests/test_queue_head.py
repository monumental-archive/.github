"""Run `belt/queue_head.py` against scratch repositories (#1422).

Each row builds an `origin` holding `refs/pull/<n>/head` and a checkout
holding the group's base and group commit, the way the gate job's
checkout holds them, and runs the helper there as the step does. Every
row asserts the step's message.

The real case is edtf#265, whose base, merged group and two heads are
the bundle in testdata/queue-head/: the group carries the old head's
tree, and the pull request's head had already moved. The bundle is
fetched from the real repository, not written by hand: a hand-made
fixture would prove only what its author believed. It is kept gzipped,
as release/testdata keeps its .crate: a bundle opens with a text
header, so the text linters would read it as text.
(#1463).
"""

from __future__ import annotations

import gzip
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, queue_head, workflow_yaml
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    import pytest

HERE = support.MISE
# A workflow step runs the command outside mise, so its findings carry
# the command's own name, which the launcher sets (findings.task_name,
# #1934).
STEP = "queue-head"
BUNDLE = (
    Path(__file__).resolve().parent / "testdata" / "queue-head" / "edtf-265.bundle.gz"
)
CI = HERE.parent / ".github" / "workflows" / "ci.yml"
GIT = support.tool("git")
# An empty HOME for every fixture, made once for the module.
HOME_DIR = tempfile.mkdtemp()


def tearDownModule() -> None:
    """Remove the fixtures' HOME."""
    shutil.rmtree(HOME_DIR, ignore_errors=True)


# edtf#265, measured 2026-11-17 and 2026-11-19.
EDTF_BASE = "19fa2d6c261e49fe6cecd9e8a0b487ae49df9fd0"
EDTF_GROUP = "34b028e3fe7a37c3b72d9e9354251e9f6a3615c2"
EDTF_OLD_HEAD = "819b929cfec49f947eb6cc37f41a4a8accd5b6bc"
EDTF_HEAD = "be47b318882a05a8a99cc732b4607e57e804b6cd"
EDTF_MERGED_TREE = "7e2034df0f156fe6e3d6093d2cc0aa4e7b4a64cb"
EDTF_HEAD_TREE = "50f1ad6401b66bce3bc69c91a2f1d5428ade77d3"

NUMBER = "7"


def scrubbed(*, env: support.Env) -> dict[str, str]:
    """Return the fixture environment: the allow-list, and no git config.

    HOME is a directory of its own, so no user's git config (signing
    above all) reaches a fixture commit.

    Returns:
        The environment.

    """
    return env(HOME_DIR, GIT_CONFIG_NOSYSTEM="1")


def git(repo: pathlib.Path, *args: str, env: support.Env) -> str:
    """Run git in a scratch repository.

    Returns:
        Its stripped stdout.

    """
    done = subprocess.run(
        [GIT, "-C", str(repo), *args],
        env=scrubbed(env=env),
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def queue_ref(number: str, base: str) -> str:
    """Return the queue's branch for one entry.

    Returns:
        The ref, as `merge_group.head_ref` carries it.

    """
    return f"refs/heads/gh-readonly-queue/main/pr-{number}-{base}"


class Repos:
    """An `origin` and a checkout cloned from it."""

    def __init__(self, root: pathlib.Path, *, env: support.Env) -> None:
        """Make `origin` with one commit on main, and clone it."""
        self.make_env = env
        self.origin = root / "origin"
        self.checkout = root / "checkout"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main", env=self.make_env)
        self.write("a.txt", "one\ntwo\nthree\n")
        self.write("b.txt", "alpha\n")
        self.base = self.commit("base")

    def write(self, name: str, text: str) -> None:
        """Write a file in `origin`'s work tree."""
        (self.origin / name).write_text(text, encoding="utf-8")

    def commit(self, message: str) -> str:
        """Commit everything in `origin`'s work tree.

        Returns:
            The commit.

        """
        git(self.origin, "add", "-A", env=self.make_env)
        git(self.origin, "commit", "-q", "-m", message, env=self.make_env)
        return git(self.origin, "rev-parse", "HEAD", env=self.make_env)

    def branch(self, name: str, start: str) -> None:
        """Start a branch in `origin` and switch to it."""
        git(self.origin, "checkout", "-q", "-b", name, start, env=self.make_env)

    def publish(self, number: str, head: str) -> None:
        """Point the pull request's head ref at a commit, as GitHub does."""
        git(
            self.origin,
            "update-ref",
            f"refs/pull/{number}/head",
            head,
            env=self.make_env,
        )

    def clone(self) -> None:
        """Clone `origin` with every branch, as the full-history checkout."""
        git(
            self.origin.parent,
            "clone",
            "-q",
            "--no-local",
            str(self.origin),
            "checkout",
            env=self.make_env,
        )
        git(
            self.checkout,
            "fetch",
            "-q",
            "origin",
            "+refs/heads/*:refs/remotes/origin/*",
            env=self.make_env,
        )

    def squash(self, base: str, head: str) -> str:
        """Squash a head onto a base in the checkout, as a squash queue does.

        Returns:
            The group commit.

        """
        tree = git(
            self.checkout, "merge-tree", "--write-tree", base, head, env=self.make_env
        )
        return git(
            self.checkout,
            "commit-tree",
            tree,
            "-p",
            base,
            "-m",
            "squash",
            env=self.make_env,
        )


def step_env(ref: str, base: str, group: str, *, env: support.Env) -> dict[str, str]:
    """Build the environment the gate step hands the helper.

    Returns:
        The environment.

    """
    environ = scrubbed(env=env)
    environ.update({
        "ORG_QUEUE_REF": ref,
        "ORG_QUEUE_BASE": base,
        "ORG_QUEUE_GROUP": group,
        "ORG_QUEUE_TOKEN": "not-a-real-token",
    })
    return environ


class Queued(NamedTuple):
    """A merge group's ref, the base it merges into, and its squash."""

    ref: str
    base: str
    group: str


def as_the_step(
    monkeypatch: pytest.MonkeyPatch,
    cwd: pathlib.Path,
    queued: Queued,
    *,
    env: support.Env,
) -> None:
    """Set the step's world in a checkout, as the step runs it (#1697)."""
    monkeypatch.setattr(sys, "argv", [STEP])
    for name, value in step_env(*queued, env=env).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(cwd)


class QueueHead:
    """Each row: a merge group, and the pull request it was queued from."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give each row its own scratch directory."""
        self.make_env = env
        self.tmp = tmp_path

    def moved(self) -> tuple[Repos, str, str]:
        """Queue a pull request at one head, then push another.

        Returns:
            The repositories, the head the group was built from, and the
            head the pull request holds now.

        """
        repos = Repos(self.tmp, env=self.make_env)
        repos.branch("feature", repos.base)
        repos.write("a.txt", "one\nTWO\nthree\n")
        older = repos.commit("older head")
        repos.write("a.txt", "one\nTWO\nTHREE\n")
        current = repos.commit("current head")
        repos.publish(NUMBER, current)
        return repos, older, current


@fixture
def queue_head_state(tmp_path: Path, env: support.Env) -> QueueHead:
    """Give each row its own QueueHead.

    Returns:
        The row's QueueHead.

    """
    return QueueHead(tmp_path, env=env)


def refused(done: tuple[int, str, str], message: str) -> None:
    """Assert the step is red with exactly this message."""
    status, out, err = done
    assert status == 1, out + err
    assert err == f"::error::{STEP}: {message}\n"


def passed(done: tuple[int, str, str], group: str, head: str, base: str) -> None:
    """Assert the step is green and names the group, head and base."""
    status, out, err = done
    assert status == 0, out + err
    assert re.search(
        rf"^queue-head: merge group {group} is pull request #{NUMBER}'s current"
        rf" head {head} merged onto {base} \(tree [0-9a-f]{{40}}\)\n$",
        out,
    )


def test_a_group_built_from_an_older_head_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A squash of the older head, checked against a moved head, is red."""
    repos, older, current = queue_head_state.moved()
    repos.clone()
    group = repos.squash(repos.base, older)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    have = git(repos.checkout, "rev-parse", f"{group}^{{tree}}", env=env)
    want = git(
        repos.checkout, "merge-tree", "--write-tree", repos.base, current, env=env
    )
    refused(
        (status, out, err),
        f"the merge group {group} was not built from pull request #{NUMBER}'s"
        f" current head {current}: the pull request moved after it was queued."
        f" The group's tree is {have}; {current} merged onto the base"
        f" {repos.base} is {want}. Re-queue it, and the group is built from the"
        " real head",
    )


def test_a_group_built_from_the_current_head_passes(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A squash of the head the pull request holds is green."""
    repos, _, current = queue_head_state.moved()
    repos.clone()
    group = repos.squash(repos.base, current)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    passed((status, out, err), group, current, repos.base)


def test_edtf_265_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real case: edtf#265's group carries its old head's tree."""
    checkout = queue_head_state.tmp / "checkout"
    origin = queue_head_state.tmp / "origin"
    bundle = queue_head_state.tmp / "edtf-265.bundle"
    bundle.write_bytes(gzip.decompress(BUNDLE.read_bytes()))
    for repo in (checkout, origin):
        git(queue_head_state.tmp, "init", "-q", str(repo), env=env)
        # The bundle holds the four commits and no history behind
        # the base, so both repositories treat the base as a root.
        (repo / ".git" / "shallow").write_text(f"{EDTF_BASE}\n", encoding="utf-8")
    git(
        checkout,
        "fetch",
        "-q",
        str(bundle),
        "refs/heads/base:refs/heads/main",
        "refs/heads/group:refs/heads/group",
        "refs/heads/old-head:refs/heads/old-head",
        env=env,
    )
    git(
        origin,
        "fetch",
        "-q",
        str(bundle),
        "refs/heads/current-head:refs/pull/265/head",
        env=env,
    )
    git(checkout, "remote", "add", "origin", str(origin), env=env)
    # What the queue did: the old head merged onto the base is the
    # tree that merged, and the current head's is not.
    assert (
        git(checkout, "rev-parse", f"{EDTF_GROUP}^{{tree}}", env=env)
        == EDTF_MERGED_TREE
    )
    assert (
        git(checkout, "merge-tree", "--write-tree", EDTF_BASE, EDTF_OLD_HEAD, env=env)
        == EDTF_MERGED_TREE
    )
    as_the_step(
        monkeypatch,
        checkout,
        Queued(queue_ref("265", EDTF_BASE), EDTF_BASE, EDTF_GROUP),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        f"::error::{STEP}: the merge group {EDTF_GROUP} was not built from"
        f" pull request #265's current head {EDTF_HEAD}: the pull request moved"
        f" after it was queued. The group's tree is {EDTF_MERGED_TREE};"
        f" {EDTF_HEAD} merged onto the base {EDTF_BASE} is {EDTF_HEAD_TREE}."
        " Re-queue it, and the group is built from the real head\n"
    )


def test_a_ref_that_is_not_a_queue_ref_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A merge group whose head_ref names no queue entry is red."""
    repos, _, current = queue_head_state.moved()
    repos.clone()
    group = repos.squash(repos.base, current)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued("refs/heads/main", repos.base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    refused(
        (status, out, err),
        "the merge group's head_ref 'refs/heads/main' is not a merge-queue ref"
        " (refs/heads/gh-readonly-queue/<base>/pr-<n>-<sha>), so the pull"
        " request it came from is unknown and the group is unverified",
    )


def test_a_missing_base_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A base the checkout does not hold is red."""
    repos, _, current = queue_head_state.moved()
    repos.clone()
    group = repos.squash(repos.base, current)
    absent = "0" * 40
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, absent), absent, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    refused(
        (status, out, err),
        f"the merge group's base commit '{absent}' is not in the checkout,"
        " so the group is unverified",
    )


def test_a_missing_group_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A group commit the checkout does not hold is red."""
    repos, _, _ = queue_head_state.moved()
    repos.clone()
    absent = "f" * 40
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, absent),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    refused(
        (status, out, err),
        f"the merge group's group commit '{absent}' is not in the checkout,"
        " so the group is unverified",
    )


def test_a_fetch_that_fails_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No refs/pull/<n>/head on origin: the fetch fails, and it is red."""
    repos, _, current = queue_head_state.moved()
    git(repos.origin, "update-ref", "-d", f"refs/pull/{NUMBER}/head", env=env)
    repos.clone()
    group = repos.squash(repos.base, current)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert re.search(
        rf"^::error::{STEP}: fetching pull request #{NUMBER}'s head"
        rf" \(refs/pull/{NUMBER}/head\) from origin failed, so the group is"
        r" unverified: .*couldn't find remote ref refs/pull/7/head\n$",
        err,
    )


def test_a_merge_that_conflicts_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A head that conflicts with the base is red, not compared."""
    repos, _, current = queue_head_state.moved()
    git(repos.origin, "checkout", "-q", "main", env=env)
    repos.write("a.txt", "one\nZWEI\nthree\n")
    moved_base = repos.commit("main moved")
    repos.clone()
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, moved_base), moved_base, moved_base),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    refused(
        (status, out, err),
        f"pull request #{NUMBER}'s current head {current} conflicts with the"
        f" group's base {moved_base}, so the group is unverified",
    )


def test_the_second_entry_of_a_batch_passes(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Entry two's base is entry one's group commit, and it is green."""
    repos = Repos(queue_head_state.tmp, env=env)
    repos.branch("first", repos.base)
    repos.write("a.txt", "one\nTWO\nthree\n")
    first = repos.commit("first")
    repos.branch("second", repos.base)
    repos.write("b.txt", "ALPHA\n")
    second = repos.commit("second")
    repos.publish(NUMBER, second)
    repos.clone()
    group_one = repos.squash(repos.base, first)
    group_two = repos.squash(group_one, second)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, group_one), group_one, group_two),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    passed((status, out, err), group_two, second, group_one)


def test_a_merge_commit_group_passes(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A merge-commit queue's group is green."""
    repos, _, current = queue_head_state.moved()
    git(repos.origin, "checkout", "-q", "main", env=env)
    repos.write("b.txt", "ALPHA\n")
    moved_base = repos.commit("main moved")
    repos.clone()
    tree = git(
        repos.checkout, "merge-tree", "--write-tree", moved_base, current, env=env
    )
    group = git(
        repos.checkout,
        "commit-tree",
        tree,
        "-p",
        moved_base,
        "-p",
        current,
        "-m",
        "merge",
        env=env,
    )
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, moved_base), moved_base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    passed((status, out, err), group, current, moved_base)


def test_a_rebased_group_passes(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rebase queue's group, the head's commits replayed, is green."""
    repos, _, current = queue_head_state.moved()
    git(repos.origin, "checkout", "-q", "main", env=env)
    repos.write("b.txt", "ALPHA\n")
    moved_base = repos.commit("main moved")
    repos.clone()
    git(repos.checkout, "checkout", "-q", "-b", "rebased", current, env=env)
    git(repos.checkout, "rebase", "-q", moved_base, env=env)
    group = git(repos.checkout, "rev-parse", "HEAD", env=env)
    assert group != current
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, moved_base), moved_base, group),
        env=env,
    )
    status = queue_head.main([])
    out, err = capfd.readouterr()
    passed((status, out, err), group, current, moved_base)


# The step exists in the gate job, on merge_group only, as one line.
def test_the_step_runs_on_merge_group_only_as_one_line() -> None:
    """One gate step calls the helper; its `if:` and `run:` are held."""
    gate = workflow_yaml.jobs(workflow_yaml.document(CI))["gate"]
    found = [
        (i, s)
        for i, s in enumerate(workflow_yaml.steps(gate))
        if "queue-head" in support.launched(str(s.get("run", "")))
    ]
    assert len(found) == 1, found
    ((at, step),) = found
    # Once per run: the gate's lint leg (#1740), its first shard (#2049).
    assert step.get("if") == (
        "${{ matrix.leg == 'lint' && matrix.shard == 1"
        " && github.event_name == 'merge_group' }}"
    )
    # Under the belt's Python (#1543), written on one line.
    (run,) = [r for r in workflow_yaml.runs(CI) if r.path == f"jobs/gate/steps/{at}"]
    assert run.text == '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}/belt" queue-head'
    assert run.style == "single"
    env = decoded.as_object(step["env"], "env")
    for key, value in (
        ("ORG_QUEUE_BASE", "github.event.merge_group.base_sha"),
        ("ORG_QUEUE_GROUP", "github.event.merge_group.head_sha"),
        ("ORG_QUEUE_REF", "github.event.merge_group.head_ref"),
        ("ORG_QUEUE_TOKEN", "github.token"),
    ):
        assert f"${{{{ {value} }}}}" == env[key]
