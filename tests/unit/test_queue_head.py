"""Run `belt/queue_head.py` against scratch repositories (#1422).

Each row builds an `origin` holding `refs/pull/<n>/head` and a checkout
holding the group's base and group commit, the way the gate job's
checkout holds them, and runs the helper there as the step does. Every
row asserts the step's message. The step as ci.yml writes it is
tests/repo/test_queue_head.py's.

The real case is edtf#265, whose base, merged group and two heads are
the bundle in tests/testdata/queue-head/: the group carries the old head's
tree, and the pull request's head had already moved. The bundle is
fetched from the real repository, not written by hand: a hand-made
fixture would prove only what its author believed. It is kept gzipped,
as testdata/release keeps its .crate: a bundle opens with a text
header, so the text linters would read it as text.
(#1463).
"""

from __future__ import annotations

import base64
import gzip
import http
import http.server
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, NamedTuple

import pytest

from belt import findings, launcher, queue_head, tracked

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

# A workflow step runs the command outside mise, so its findings carry
# the command's own name, which the launcher sets (findings.task_name,
# #1934).
STEP = "queue-head"
BUNDLE = (
    Path(__file__).resolve().parents[1]
    / "testdata"
    / "queue-head"
    / "edtf-265.bundle.gz"
)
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
        ["git", "-C", str(repo), *args],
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
        (self.origin / name).write_text(text)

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

    def squash(self, base: str, head: str, *since: str) -> str:
        """Squash a head onto a base in the checkout, as a squash queue does.

        A layer of a stack is squashed `since` the head of the layer below.

        Returns:
            The group commit.

        """
        merge_base = [f"--merge-base={below}" for below in since]
        tree = git(
            self.checkout,
            *("merge-tree", "--write-tree", *merge_base, base, head),
            env=self.make_env,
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

    def enqueue(self, number: str, base: str, group: str) -> None:
        """Push a group commit to `origin` as the queue's branch for its entry."""
        ref = queue_ref(number, base)
        git(self.checkout, "push", "-q", "origin", f"{group}:{ref}", env=self.make_env)


def event_file(where: pathlib.Path, ref: str, base: str, group: str) -> str:
    """Write the merge group's event file, as the runner does.

    Returns:
        Its path, as `GITHUB_EVENT_PATH` names it.

    """
    path = where / "event.json"
    queued: dict[str, str] = {"base_sha": base, "head_sha": group, "head_ref": ref}
    event: dict[str, object] = {"action": "checks_requested", "merge_group": queued}
    path.write_text(json.dumps(event))
    return str(path)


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
    for name, value in scrubbed(env=env).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ORG_QUEUE_TOKEN", "not-a-real-token")
    monkeypatch.setenv("GITHUB_EVENT_PATH", event_file(cwd.parent, *queued))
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


@pytest.fixture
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


def passed(
    done: tuple[int, str, str], group: str, head: str, base: str, *below: str
) -> None:
    """Assert the step is green and names the group, head, base and merge base."""
    status, out, err = done
    since = "".join(f" from the layer below's head {commit}" for commit in below)
    assert status == 0, out + err
    assert re.search(
        rf"^queue-head: merge group {group} is pull request #{NUMBER}'s current"
        rf" head {head} merged onto {base}{since} \(tree [0-9a-f]{{40}}\)\n$",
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
        (repo / ".git" / "shallow").write_text(f"{EDTF_BASE}\n")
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
    out, err = capfd.readouterr()
    passed((status, out, err), group_two, second, group_one)


class Stack:
    """Pull requests built one on another, each appending to the same file."""

    def __init__(self, root: pathlib.Path, *, env: support.Env) -> None:
        """Start a stack of no layers on main."""
        self.repos = Repos(root, env=env)
        self.heads: list[str] = []

    def layer(self, line: str) -> str:
        """Append a line on top of what `origin` has checked out.

        Returns:
            The commit.

        """
        with (self.repos.origin / "a.txt").open("a") as appended:
            appended.write(f"{line}\n")
        return self.repos.commit(line)

    def grow(self, *numbers: str) -> None:
        """Open one pull request a layer, bottom first."""
        self.repos.branch("stack", self.repos.base)
        for number in numbers:
            self.heads.append(self.layer(f"layer {number}"))
            self.repos.publish(number, self.heads[-1])

    def queue(self, base: str, *numbers: str) -> Queued:
        """Clone, and queue the layers whole, each squashed as the queue does.

        Returns:
            The top layer's entry.

        """
        self.repos.clone()
        below: list[str] = []
        entry = Queued("", base, base)
        for number, head in zip(numbers, self.heads, strict=True):
            onto = entry.group
            group = self.repos.squash(onto, head, *below)
            self.repos.enqueue(number, onto, group)
            entry = Queued(queue_ref(number, onto), onto, group)
            below = [head]
        return entry


@pytest.fixture
def stack(tmp_path: Path, env: support.Env) -> Stack:
    """Give each row its own Stack.

    Returns:
        The row's Stack.

    """
    return Stack(tmp_path, env=env)


@pytest.mark.parametrize("lower", [("5",), ("4", "5")], ids=["second", "third"])
def test_a_layer_of_a_stack_that_changes_the_same_lines_passes(
    lower: tuple[str, ...],
    stack: Stack,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The entry ahead is the layer below, and the merge is from its head.

    release-lab#538 and #539, and the layer above such a pair (#3408).
    """
    stack.grow(*lower, NUMBER)
    top = stack.queue(stack.repos.base, *lower, NUMBER)
    as_the_step(monkeypatch, stack.repos.checkout, top, env=env)
    status = launcher.ended(lambda: queue_head.main([]))
    below, head = stack.heads[-2:]
    passed((status, *capfd.readouterr()), top.group, head, top.base, below)


def test_a_stacked_layer_built_from_an_older_head_is_refused(
    stack: Stack,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A layer that moved after it was queued is red as any entry is."""
    stack.grow("5", NUMBER)
    current = stack.layer("pushed after it was queued")
    top = stack.queue(stack.repos.base, "5", NUMBER)
    stack.repos.publish(NUMBER, current)
    as_the_step(monkeypatch, stack.repos.checkout, top, env=env)
    status = launcher.ended(lambda: queue_head.main([]))
    have, want = (
        git(stack.repos.origin, "rev-parse", f"{commit}^{{tree}}", env=env)
        for commit in (top.group, current)
    )
    refused(
        (status, *capfd.readouterr()),
        f"the merge group {top.group} was not built from pull request"
        f" #{NUMBER}'s current head {current}: the pull request moved after it"
        f" was queued. The group's tree is {have}; {current} merged onto the"
        f" base {top.base} is {want}. Re-queue it, and the group is built from"
        " the real head",
    )


def test_an_entry_ahead_whose_head_cannot_be_fetched_is_refused(
    stack: Stack,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the entry ahead's head no merge base is guessed."""
    stack.grow("5", NUMBER)
    top = stack.queue(stack.repos.base, "5", NUMBER)
    git(stack.repos.origin, "update-ref", "-d", "refs/pull/5/head", env=env)
    as_the_step(monkeypatch, stack.repos.checkout, top, env=env)
    status = launcher.ended(lambda: queue_head.main([]))
    refused(
        (status, *capfd.readouterr()),
        "fetching the entry ahead, pull request #5's head (refs/pull/5/head)"
        " from origin failed, so the group is unverified: fatal: couldn't find"
        " remote ref refs/pull/5/head",
    )


def test_an_entry_ahead_whose_head_is_no_commit_is_refused(
    stack: Stack,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fetch that leaves no commit for the entry ahead is red by name."""
    stack.grow("5", NUMBER)
    top = stack.queue(stack.repos.base, "5", NUMBER)
    blob = git(stack.repos.origin, "rev-parse", "HEAD:a.txt", env=env)
    stack.repos.publish("5", blob)
    as_the_step(monkeypatch, stack.repos.checkout, top, env=env)
    status = launcher.ended(lambda: queue_head.main([]))
    refused(
        (status, *capfd.readouterr()),
        "fetching the entry ahead, pull request #5's head (refs/pull/5/head)"
        " from origin left no commit, so the group is unverified",
    )


def test_a_layer_whose_layer_below_merged_main_in_passes(
    stack: Stack,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The entry ahead's head is an ancestor through a merge commit."""
    repos = stack.repos
    repos.write("b.txt", "ALPHA\n")
    moved_main = repos.commit("main moved")
    repos.branch("stack", repos.base)
    stack.layer("layer 5")
    git(repos.origin, "merge", "-q", "-m", "merge main", "main", env=env)
    stack.heads = [git(repos.origin, "rev-parse", "HEAD", env=env)]
    repos.publish("5", stack.heads[0])
    stack.heads.append(stack.layer(f"layer {NUMBER}"))
    repos.publish(NUMBER, stack.heads[1])
    top = stack.queue(moved_main, "5", NUMBER)
    as_the_step(monkeypatch, repos.checkout, top, env=env)
    status = launcher.ended(lambda: queue_head.main([]))
    below, head = stack.heads
    passed((status, *capfd.readouterr()), top.group, head, top.base, below)


def test_an_entry_ahead_that_is_no_ancestor_is_no_merge_base(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A batch of unrelated pull requests, its entries on the queue's branches."""
    repos, _, first = queue_head_state.moved()
    repos.publish("5", first)
    repos.branch("second", repos.base)
    repos.write("b.txt", "ALPHA\n")
    second = repos.commit("second")
    repos.publish(NUMBER, second)
    repos.clone()
    group_one = repos.squash(repos.base, first)
    repos.enqueue("5", repos.base, group_one)
    group_two = repos.squash(group_one, second)
    repos.enqueue(NUMBER, group_one, group_two)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, group_one), group_one, group_two),
        env=env,
    )
    status = launcher.ended(lambda: queue_head.main([]))
    passed((status, *capfd.readouterr()), group_two, second, group_one)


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
    status = launcher.ended(lambda: queue_head.main([]))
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
    status = launcher.ended(lambda: queue_head.main([]))
    out, err = capfd.readouterr()
    passed((status, out, err), group, current, moved_base)


# The step exists in the gate job, on merge_group only, as one line.


# group(): the merge group, from the event file, or red by name (#2454).
def unread(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    message: str,
) -> None:
    """Assert the step is red at group() with exactly this message."""
    monkeypatch.setattr(sys, "argv", [STEP])
    status = launcher.ended(lambda: queue_head.main([]))
    refused((status, *capfd.readouterr()), message)


@pytest.mark.parametrize("path", [None, ""], ids=["unset", "empty"])
def test_no_event_path_is_refused(
    path: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With no GITHUB_EVENT_PATH there is no merge group to verify."""
    if path is None:
        monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    else:
        monkeypatch.setenv("GITHUB_EVENT_PATH", path)
    unread(
        monkeypatch,
        capfd,
        "GITHUB_EVENT_PATH must be set (without it the merge group is unknown"
        " and unverified)",
    )


def test_an_event_file_that_cannot_be_read_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A path with no file behind it is red, with the reason."""
    path = tmp_path / "absent.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    unread(
        monkeypatch,
        capfd,
        f"{path}: the event file cannot be read, so the merge group is unknown"
        " and unverified: No such file or directory",
    )


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("not json", "Expecting value: line 1 column 1 (char 0)"),
        ("[]", "the event is not an object"),
    ],
)
def test_an_event_file_that_cannot_be_decoded_is_refused(
    text: str,
    why: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file that is not a JSON object is red, with the reason."""
    path = tmp_path / "event.json"
    path.write_text(text)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    unread(
        monkeypatch,
        capfd,
        f"{path}: the event file cannot be decoded, so the merge group is"
        f" unknown and unverified: {why}",
    )


@pytest.mark.parametrize(
    "event",
    [{"action": "opened"}, {"merge_group": "main"}],
    ids=["absent", "not-an-object"],
)
def test_an_event_with_no_merge_group_is_refused(
    event: dict[str, object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Another event's file names no merge group: red."""
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    unread(
        monkeypatch,
        capfd,
        f"the event in {path} has no merge_group, so the merge group is"
        " unknown and unverified",
    )


@pytest.mark.parametrize("key", ["base_sha", "head_sha", "head_ref"])
@pytest.mark.parametrize("value", [None, 7], ids=["absent", "not-a-string"])
def test_a_merge_group_without_a_field_is_refused(
    key: str,
    value: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each of base_sha, head_sha and head_ref is needed, as a string."""
    group: dict[str, object] = {
        "base_sha": "a" * 40,
        "head_sha": "b" * 40,
        "head_ref": queue_ref(NUMBER, "a" * 40),
    }
    if value is None:
        del group[key]
    else:
        group[key] = value
    path = tmp_path / "event.json"
    event: dict[str, object] = {"merge_group": group}
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    unread(
        monkeypatch,
        capfd,
        f"the event in {path} has no merge_group.{key}, so the merge group is"
        " unverified",
    )


def test_a_head_unrelated_to_the_base_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A head git cannot merge at all is red with git's own words (#3063)."""
    repos = Repos(queue_head_state.tmp, env=env)
    git(repos.origin, "checkout", "-q", "--orphan", "lone", env=env)
    lone = repos.commit("unrelated head")
    repos.publish(NUMBER, lone)
    repos.clone()
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, repos.base),
        env=env,
    )
    status = launcher.ended(lambda: queue_head.main([]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        (
            f"{STEP}: git could not say whether {lone} merges onto {repos.base}"
            " (exit 128): fatal: refusing to merge unrelated histories\n"
        ),
    )


def test_a_pull_request_head_that_is_no_commit_is_refused(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fetch that succeeds and leaves no commit is red, not merged (#3063)."""
    repos, _, current = queue_head_state.moved()
    blob = git(repos.origin, "rev-parse", f"{current}:a.txt", env=env)
    repos.publish(NUMBER, blob)
    repos.clone()
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, repos.base),
        env=env,
    )
    status = launcher.ended(lambda: queue_head.main([]))
    refused(
        (status, *capfd.readouterr()),
        f"fetching pull request #{NUMBER}'s head (refs/pull/{NUMBER}/head) from"
        " origin left no commit, so the group is unverified",
    )


def test_the_fetch_brings_no_tags(
    queue_head_state: QueueHead,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tag on the head stays on origin."""
    repos, _, current = queue_head_state.moved()
    repos.clone()
    git(repos.origin, "tag", "on-the-head", current, env=env)
    group = repos.squash(repos.base, current)
    as_the_step(
        monkeypatch,
        repos.checkout,
        Queued(queue_ref(NUMBER, repos.base), repos.base, group),
        env=env,
    )
    status = launcher.ended(lambda: queue_head.main([]))
    passed((status, *capfd.readouterr()), group, current, repos.base)
    assert not git(repos.checkout, "tag", "--list", env=env)


@pytest.mark.parametrize("name", ["", "{base}..{head}"], ids=["empty", "range"])
def test_a_name_that_is_not_one_commit_is_refused(
    name: str,
    queue_head_state: QueueHead,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A base must name one commit, never a range of them."""
    repos, _, current = queue_head_state.moved()
    repos.clone()
    sha = name.format(base=repos.base, head=current)
    in_checkout(monkeypatch, repos, env=env)
    with pytest.raises(findings.RefusedError) as refusal:
        queue_head.commit(sha, "base")
    assert str(refusal.value) == (
        f"the merge group's base commit {sha!r} is not in the checkout,"
        " so the group is unverified"
    )


class Origin(http.server.BaseHTTPRequestHandler):
    """An `origin` that records each request's headers and has no refs."""

    seen: ClassVar[list[tuple[str | None, str | None]]] = []

    def do_GET(self) -> None:
        """Record the two headers, then answer that nothing is here."""
        self.seen.append((self.headers["Authorization"], self.headers["X-Probe"]))
        self.send_error(http.HTTPStatus.NOT_FOUND)


@pytest.mark.parametrize("token", [None, "a-token"], ids=["unset", "set"])
def test_the_token_reaches_origin_beside_the_callers_config(
    token: str | None,
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is git's basic auth header, added after any config set.

    The fetch is refused by an origin that holds nothing; what it was
    sent is the answer.
    """
    git(tmp_path, "init", "-q", env=env)
    Origin.seen.clear()
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin:
        threading.Thread(target=origin.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{origin.server_port}/repo.git"
        git(tmp_path, "remote", "add", "origin", url, env=env)
        for name, value in scrubbed(env=env).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "http.extraheader")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "X-Probe: kept")
        monkeypatch.chdir(tmp_path)
        with pytest.raises(findings.RefusedError):
            queue_head.fetch_head("pull request", NUMBER, token)
        origin.shutdown()
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    authorization = f"basic {basic}" if token else None
    assert Origin.seen
    assert set(Origin.seen) == {(authorization, "kept")}


def test_the_step_fetches_with_the_job_s_token(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The step hands ORG_QUEUE_TOKEN to the fetch, as ci.yml sets it.

    A checkout holding the group, and an origin that holds nothing: the
    fetch is refused, and what origin was sent is the answer.
    """
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    git(checkout, "init", "-q", env=env)
    git(checkout, "commit", "-q", "--allow-empty", "-m", "base", env=env)
    base = git(checkout, "rev-parse", "HEAD", env=env)
    Origin.seen.clear()
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin:
        threading.Thread(target=origin.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{origin.server_port}/repo.git"
        git(checkout, "remote", "add", "origin", url, env=env)
        as_the_step(
            monkeypatch,
            checkout,
            Queued(queue_ref(NUMBER, base), base, base),
            env=env,
        )
        status = launcher.ended(lambda: queue_head.main([]))
        origin.shutdown()
    assert status == 1, capfd.readouterr().err
    basic = base64.b64encode(b"x-access-token:not-a-real-token").decode()
    assert Origin.seen
    assert {authorization for authorization, _ in Origin.seen} == {f"basic {basic}"}


# The base of a change (#2977), per event and in a clone.
def on_event(
    monkeypatch: pytest.MonkeyPatch, where: Path, name: str, event: dict[str, object]
) -> Path:
    """Name an event as the runner does: its name, and its file.

    Returns:
        The event's file.

    """
    path = where / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    return path


def in_checkout(
    monkeypatch: pytest.MonkeyPatch, repos: Repos, *, env: support.Env
) -> None:
    """Step into the checkout, git scrubbed of the caller's state."""
    for name, value in scrubbed(env=env).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(repos.checkout)


def pulled(repos: Repos, *, env: support.Env) -> tuple[str, str]:
    """Check out a pull request's merge commit, made on a moved branch.

    The pull request left `release` at the first commit; `release` then
    gained one, and the merge commit GitHub makes is onto that.

    Returns:
        The commit it was merged onto, and the one it had left.

    """
    left = repos.base
    repos.branch("feature", left)
    repos.write("a.txt", "one\nTWO\nthree\n")
    head = repos.commit("head")
    repos.branch("release", left)
    repos.write("b.txt", "beta\n")
    onto = repos.commit("someone else's")
    repos.clone()
    tree = git(repos.checkout, "merge-tree", "--write-tree", onto, head, env=env)
    merge = git(
        repos.checkout,
        *("commit-tree", tree, "-p", onto, "-p", head, "-m", "merge"),
        env=env,
    )
    git(repos.checkout, "checkout", "-q", merge, env=env)
    return onto, left


def test_a_pull_requests_base_is_the_commit_it_was_merged_onto(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The branch it targets, not main, and not the event's lagging sha."""
    repos = Repos(tmp_path, env=env)
    onto, lagging = pulled(repos, env=env)
    base = {"ref": "release", "sha": lagging}
    on_event(monkeypatch, tmp_path, "pull_request", {"pull_request": {"base": base}})
    in_checkout(monkeypatch, repos, env=env)
    assert queue_head.base() == onto


@pytest.mark.parametrize(
    "event",
    [
        {},
        {"pull_request": 7},
        {"pull_request": {"base": 7}},
        {"pull_request": {"base": {"ref": 7}}},
    ],
    ids=["absent", "no-object", "no-base", "not-a-string"],
)
def test_a_pull_request_with_no_base_is_refused(
    event: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `pull_request.base.ref`: refused, by name."""
    path = on_event(monkeypatch, tmp_path, "pull_request", event)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.base()
    assert str(refused.value) == (
        f"the event in {path} has no pull_request.base.ref, so the pull"
        " request's base is unknown"
    )
    assert refused.value.annotate


def test_a_pull_requests_unread_event_names_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The event file's own refusal names what was being read."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.base()
    assert str(refused.value) == (
        "GITHUB_EVENT_PATH must be set (without it the pull request's base is"
        " unknown and unverified)"
    )


def test_a_merge_groups_base_is_its_base_sha(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry ahead of it, never where the group left origin/main."""
    repos = Repos(tmp_path, env=env)
    repos.branch("ahead", repos.base)
    repos.write("b.txt", "beta\n")
    ahead = repos.commit("the entry ahead")
    repos.write("a.txt", "one\nTWO\nthree\n")
    group = repos.commit("this entry")
    repos.clone()
    git(repos.checkout, "checkout", "-q", group, env=env)
    event_file(tmp_path, queue_ref(NUMBER, ahead), ahead, group)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    in_checkout(monkeypatch, repos, env=env)
    assert queue_head.base() == ahead


def test_a_pushs_base_is_its_before(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit the branch was at, where HEAD has not left origin/main."""
    repos = Repos(tmp_path, env=env)
    repos.write("b.txt", "beta\n")
    after = repos.commit("pushed")
    repos.clone()
    event: dict[str, object] = {"before": repos.base, "after": after}
    on_event(monkeypatch, tmp_path, "push", event)
    in_checkout(monkeypatch, repos, env=env)
    assert queue_head.base() == repos.base


@pytest.mark.parametrize(
    "event",
    [{"after": "b" * 40}, {"before": 7}],
    ids=["absent", "not-a-string"],
)
def test_a_push_with_no_before_is_refused(
    event: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `before`, or one that is not a commit's name: refused, by name."""
    path = on_event(monkeypatch, tmp_path, "push", event)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.before()
    assert str(refused.value) == (
        f"the event in {path} has no before, so the push's base is unknown"
    )
    assert refused.value.annotate


def test_a_pushs_unread_event_names_the_push(monkeypatch: pytest.MonkeyPatch) -> None:
    """The event file's own refusals name what was being read: the push's base."""
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.before()
    assert str(refused.value) == (
        "GITHUB_EVENT_PATH must be set (without it the push's base is unknown"
        " and unverified)"
    )


def test_a_base_not_in_the_checkout_is_refused(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event naming a commit this history lacks: refused, never guessed."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    on_event(monkeypatch, tmp_path, "push", {"before": "a" * 40})
    in_checkout(monkeypatch, repos, env=env)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.base()
    assert str(refused.value) == (
        f"the change's base {'a' * 40} is not in the checkout, so what it"
        " changed is unknown"
    )


@pytest.mark.parametrize("name", [None, "workflow_dispatch"])
def test_a_clones_base_is_where_it_left_main(
    name: str | None,
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No event, or one that names no base: the merge base with origin/main."""
    repos = Repos(tmp_path, env=env)
    repos.branch("feature", repos.base)
    repos.write("a.txt", "one\nTWO\nthree\n")
    head = repos.commit("mine")
    git(repos.origin, "checkout", "-q", "main", env=env)
    repos.write("b.txt", "beta\n")
    repos.commit("main moved")
    repos.clone()
    git(repos.checkout, "checkout", "-q", head, env=env)
    if name is None:
        monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    else:
        monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    in_checkout(monkeypatch, repos, env=env)
    assert queue_head.base() == repos.base


def test_a_clone_with_no_main_is_refused(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No origin/main: refused, naming the ref the checkout lacks."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    git(repos.checkout, "update-ref", "-d", "refs/remotes/origin/main", env=env)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    in_checkout(monkeypatch, repos, env=env)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.base()
    assert str(refused.value) == (
        "HEAD has no merge base with origin/main, so the change has no base to"
        " be measured from"
    )
    assert refused.value.detail == ("the checkout has no refs/remotes/origin/main",)


def test_a_history_apart_from_main_is_refused(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEAD shares no commit with origin/main, which is there: git's no (#3063)."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    git(repos.checkout, "checkout", "-q", "--orphan", "lone", env=env)
    git(repos.checkout, "commit", "-q", "-m", "a root of its own", env=env)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    in_checkout(monkeypatch, repos, env=env)
    with pytest.raises(findings.RefusedError) as refused:
        queue_head.base()
    assert (str(refused.value), refused.value.detail) == (
        (
            "HEAD has no merge base with origin/main, so the change has no base to"
            " be measured from"
        ),
        (),
    )


# The head of a change (#3156): the event says it, never HEAD's parents.
@pytest.mark.parametrize(
    ("name", "revision"),
    [
        ("pull_request", "HEAD^2"),
        ("merge_group", "HEAD"),
        ("push", "HEAD"),
        (None, "HEAD"),
    ],
)
def test_a_changes_head_is_named_by_the_event(
    name: str | None, revision: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub's merge of a pull request alone is read by its second parent."""
    if name is None:
        monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    else:
        monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    assert queue_head.head() == revision


# A checkout git cannot read is never one that lacks a commit (#3063).
UNREADABLE: dict[str, tuple[Callable[[], str], str]] = {
    "base": (queue_head.base, f"say whether '{'a' * 40}' is a commit"),
    "commit": (
        lambda: queue_head.commit("b" * 40, "group"),
        f"say whether '{'b' * 40}' is a commit",
    ),
    "left": (
        lambda: queue_head.left("main"),
        "say whether refs/remotes/origin/main exists",
    ),
    "check": (
        lambda: queue_head.check("a" * 40, "b" * 40, NUMBER, "c" * 40, None),
        f"say whether {'c' * 40} merges onto {'a' * 40}",
    ),
    "layer_below": (
        lambda: str(queue_head.layer_below("a" * 40, "b" * 40, None)),
        f"name the queue branch at {'a' * 40}",
    ),
}


@pytest.mark.parametrize("asked", UNREADABLE)
def test_a_checkout_git_cannot_read_is_gits_finding(
    asked: str, tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A broken config: git's words, never a missing commit or a conflict."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    on_event(monkeypatch, tmp_path, "push", {"before": "a" * 40})
    in_checkout(monkeypatch, repos, env=env)
    with (repos.checkout / ".git" / "config").open("a") as config:
        config.write("[core\n")
    ask, what = UNREADABLE[asked]
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not {what} \(exit 128\): fatal: bad config line ",
    ):
        ask()


def test_a_head_git_cannot_follow_has_no_unknown_base(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """origin/main is there and HEAD names nothing: git's words (#3063)."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    git(repos.checkout, "symbolic-ref", "HEAD", "refs/heads/unborn", env=env)
    in_checkout(monkeypatch, repos, env=env)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether HEAD shares a commit with"
            r" refs/remotes/origin/main \(exit 128\): fatal: "
        ),
    ):
        queue_head.left("main")


def test_a_group_whose_tree_git_cannot_name_is_not_a_moved_head(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The merge is clean and the group is no commit: never an empty tree (#3063)."""
    repos = Repos(tmp_path, env=env)
    repos.clone()
    in_checkout(monkeypatch, repos, env=env)
    absent = "f" * 40
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not name {absent}'s tree \(exit 128\): ",
    ):
        queue_head.check(repos.base, absent, NUMBER, repos.base, None)


def test_a_head_git_cannot_follow_is_not_apart_from_the_entry_ahead(
    stack: Stack, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry ahead is there and the head is no commit: git's words (#3063)."""
    stack.grow("5")
    ahead = stack.queue(stack.repos.base, "5")
    in_checkout(monkeypatch, stack.repos, env=env)
    queue_head.fetch_head(
        "pull request",
        "5",
        None,
        f"+refs/heads/gh-readonly-queue/*:{queue_head.QUEUE_BRANCHES}*",
    )
    absent = "f" * 40
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            rf"^git could not say whether {stack.heads[0]} is an ancestor of"
            rf" {absent} \(exit 128\): fatal: "
        ),
    ):
        queue_head.layer_below(ahead.group, absent, None)
