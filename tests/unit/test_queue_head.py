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
import os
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

from belt import decoded, findings, launcher, queue_head, tracked
from tests.support import histories
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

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

    def squash(self, base: str, head: str) -> str:
        """Squash a head onto a base in the checkout, as a squash queue does.

        Returns:
            The group commit.

        """
        return self.land(self.merged(base, head), base, "squash")

    def merged(self, onto: str, head: str, *since: str) -> str:
        """Merge a head onto a commit, `since` a merge base where one is given.

        Returns:
            The tree.

        """
        merge_base = [f"--merge-base={commit}" for commit in since]
        command = ("merge-tree", "--write-tree", *merge_base, onto, head)
        return git(self.checkout, *command, env=self.make_env)

    def land(self, tree: str, base: str, subject: str) -> str:
        """Commit a tree onto a base in the checkout, as the queue's group.

        Returns:
            The group commit.

        """
        command = ("commit-tree", tree, "-p", base, "-m", subject)
        return git(self.checkout, *command, env=self.make_env)

    def tree(self, commit: str) -> str:
        """Name a commit's tree, as the checkout holds it.

        Returns:
            The tree.

        """
        return git(self.checkout, "rev-parse", f"{commit}^{{tree}}", env=self.make_env)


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


def another_tree(number: str, queued: Queued, head: str, have: str, want: str) -> str:
    """Word the refusal of a group that is not the head landed on its base.

    Returns:
        The message.

    """
    return (
        f"the merge group {queued.group} is not pull request #{number}'s current"
        f" head {head} landed on its base {queued.base}: the group's tree is"
        f" {have}, and the head landed on the base is {want}. Either the pull"
        " request moved after it was queued, or the queue's merge dropped a"
        " change of its own. Re-queue it; if it is refused again, merge the base"
        " branch in and queue it then"
    )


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
    status = launcher.ended(lambda: queue_head.main([]))
    out, err = capfd.readouterr()
    have = git(repos.checkout, "rev-parse", f"{group}^{{tree}}", env=env)
    want = git(
        repos.checkout, "merge-tree", "--write-tree", repos.base, current, env=env
    )
    refused(
        (status, out, err),
        another_tree(NUMBER, Queued("", repos.base, group), current, have, want),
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
    message = another_tree(
        "265",
        Queued("", EDTF_BASE, EDTF_GROUP),
        EDTF_HEAD,
        EDTF_MERGED_TREE,
        EDTF_HEAD_TREE,
    )
    assert err == f"::error::{STEP}: {message}\n"


def test_a_queue_ref_with_a_line_end_after_it_is_refused() -> None:
    """The whole ref is read: a newline after the sha is part of it."""
    ref = queue_ref(NUMBER, "a" * 40)
    assert queue_head.number_of(ref) == NUMBER
    with pytest.raises(findings.RefusedError, match="is not a merge-queue ref"):
        queue_head.number_of(f"{ref}\n")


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


@pytest.mark.parametrize(
    "ask",
    [
        lambda: queue_head.fetch_head(NUMBER, None),
        lambda: queue_head.current_heads([NUMBER], None),
    ],
    ids=["fetch", "ls-remote"],
)
def test_origins_words_in_another_encoding_are_a_refusal(
    ask: Callable[[], object], tmp_path: Path
) -> None:
    """A byte of a remote's message that is not UTF-8 is its escape (#3653)."""
    history = histories.History(tmp_path)
    history.origin("\udce9t\udce9")
    with (
        histories.standing(tmp_path, {}),
        pytest.raises(findings.RefusedError, match=r"'\\xe9t\\xe9'"),
    ):
        ask()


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
    """A pull request, #7, built on another, #5, its layer below.

    Origin holds no queue branch: GitHub deletes one as its entry lands,
    and the check needs none.
    """

    def __init__(self, root: pathlib.Path, *, env: support.Env) -> None:
        """Open the layer below, which appends a line to a.txt."""
        self.make_env = env
        self.repos = Repos(root, env=env)
        self.text = "one\ntwo\nthree\n"
        self.repos.branch("stack", self.repos.base)
        self.lower = self.append("5", "lower")

    def append(self, number: str, line: str) -> str:
        """Append a line to a.txt, and publish it as a pull request's head.

        Returns:
            The head.

        """
        self.text += f"{line}\n"
        self.repos.write("a.txt", self.text)
        head = self.repos.commit(line)
        self.repos.publish(number, head)
        return head

    def move_main(self) -> str:
        """Land another change of b.txt on main, and go back to the stack.

        Returns:
            Main's new commit.

        """
        git(self.repos.origin, "checkout", "-q", "main", env=self.make_env)
        self.repos.write("b.txt", "main\n")
        moved = self.repos.commit("main moved")
        git(self.repos.origin, "checkout", "-q", "stack", env=self.make_env)
        return moved

    def merge(self, commit: str) -> None:
        """Merge a commit into the stack's branch."""
        command = ("merge", "-q", "-m", "merge main in", commit)
        git(self.repos.origin, *command, env=self.make_env)

    def land_lower(self, base: str) -> str:
        """Land the layer below on a base, as GitHub names it.

        Returns:
            The commit.

        """
        tree = self.repos.merged(base, self.lower)
        return self.repos.land(tree, base, "lower, as in (#1) (#5)")


@pytest.fixture
def stack(tmp_path: Path, env: support.Env) -> Stack:
    """Give each row its own Stack.

    Returns:
        The row's Stack.

    """
    return Stack(tmp_path, env=env)


class Step:
    """The step, run on a group of a scratch checkout."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
    ) -> None:
        """Hold what the step is run with."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env

    def world(self, repos: Repos, base: str, group: str) -> None:
        """Set the step's world for a group of pull request #7."""
        queued = Queued(queue_ref(NUMBER, base), base, group)
        as_the_step(self.monkeypatch, repos.checkout, queued, env=self.make_env)

    def ended(self) -> tuple[int, str, str]:
        """Run the step.

        Returns:
            Its status, and what it wrote.

        """
        status = launcher.ended(lambda: queue_head.main([]))
        return (status, *self.capfd.readouterr())

    def run(self, repos: Repos, base: str, group: str) -> tuple[int, str, str]:
        """Run the step on a group of pull request #7.

        Returns:
            Its status, and what it wrote.

        """
        self.world(repos, base, group)
        return self.ended()


@pytest.fixture
def step(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Step:
    """Give each row the step to run.

    Returns:
        The step.

    """
    return Step(monkeypatch, capfd, env)


def test_the_second_layer_of_a_stack_that_changes_the_same_lines_passes(
    stack: Stack, step: Step
) -> None:
    """Both layers append to one place: release-lab#538 and #539 (#3408)."""
    head = stack.append(NUMBER, "upper")
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(base, head, stack.lower)
    group = stack.repos.land(tree, base, "upper (#7)")
    passed(step.run(stack.repos, base, group), group, head, base)


def test_the_third_layer_of_a_stack_passes(stack: Stack, step: Step) -> None:
    """The base holds two layers below, each a squash."""
    middle = stack.append("6", "middle")
    head = stack.append(NUMBER, "upper")
    stack.repos.clone()
    first = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(first, middle, stack.lower)
    base = stack.repos.land(tree, first, "middle (#6)")
    group = stack.repos.land(stack.repos.merged(base, head, middle), base, "upper (#7)")
    passed(step.run(stack.repos, base, group), group, head, base)


def test_a_layer_passes_when_another_pull_request_landed_between(
    stack: Stack, step: Step
) -> None:
    """The base names the other one, and the layer below is behind it."""
    head = stack.append(NUMBER, "upper")
    stack.repos.branch("other", stack.repos.base)
    stack.repos.write("b.txt", "other\n")
    other = stack.repos.commit("other")
    stack.repos.publish("6", other)
    stack.repos.clone()
    first = stack.land_lower(stack.repos.base)
    base = stack.repos.land(stack.repos.merged(first, other), first, "other (#6)")
    group = stack.repos.land(
        stack.repos.merged(base, head, stack.lower), base, "upper (#7)"
    )
    passed(step.run(stack.repos, base, group), group, head, base)


@pytest.mark.parametrize("line", ["", "lower, changed\n"], ids=["alone", "and-lower"])
def test_a_layer_that_merged_main_in_and_edits_its_line_passes(
    line: str, stack: Stack, step: Step
) -> None:
    """Main's change is on both sides, and the layer below is ahead of it.

    The first is release-lab#503's shape. The second changes the lower
    layer's line as well, so neither head alone is a merge base.
    """
    moved = stack.move_main()
    stack.merge(moved)
    stack.repos.write("b.txt", "main, changed\n")
    if line:
        stack.repos.write("a.txt", stack.text.replace("lower\n", line))
    head = stack.repos.commit("upper")
    stack.repos.publish(NUMBER, head)
    stack.repos.clone()
    base = stack.land_lower(moved)
    # Everything the base holds is in the head, so its tree is what lands.
    group = stack.repos.land(stack.repos.tree(head), base, "upper (#7)")
    passed(step.run(stack.repos, base, group), group, head, base)


def test_a_layer_that_merged_its_landed_layer_in_passes(
    stack: Stack, step: Step
) -> None:
    """The layer below has landed, and the head holds the commit it landed as."""
    moved = stack.move_main()
    stack.repos.clone()
    base = stack.land_lower(moved)
    command = ("push", "-q", "origin", f"{base}:refs/heads/landed")
    git(stack.repos.checkout, *command, env=stack.make_env)
    stack.merge("landed")
    stack.repos.write("b.txt", "main, changed\n")
    head = stack.repos.commit("upper")
    stack.repos.publish(NUMBER, head)
    git(stack.repos.checkout, "fetch", "-q", "origin", "stack", env=stack.make_env)
    group = stack.repos.land(stack.repos.tree(head), base, "upper (#7)")
    passed(step.run(stack.repos, base, group), group, head, base)


def test_a_group_that_dropped_a_layers_removal_is_refused(
    stack: Stack, step: Step
) -> None:
    """Git's own merge keeps the lower layer's line the upper one removes."""
    stack.repos.write("a.txt", "one\ntwo\nthree\n")
    stack.repos.write("b.txt", "upper\n")
    head = stack.repos.commit("upper")
    stack.repos.publish(NUMBER, head)
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    group = stack.repos.squash(base, head)
    have, want = stack.repos.tree(group), stack.repos.tree(head)
    assert have != want
    refused(
        step.run(stack.repos, base, group),
        another_tree(NUMBER, Queued("", base, group), head, have, want),
    )


def test_a_stacked_layer_built_from_an_older_head_is_refused(
    stack: Stack, step: Step
) -> None:
    """A layer that moved after it was queued is red as any entry is."""
    older = stack.append(NUMBER, "upper")
    head = stack.append(NUMBER, "pushed after it was queued")
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(base, older, stack.lower)
    group = stack.repos.land(tree, base, "upper (#7)")
    want = stack.repos.tree(head)
    refused(
        step.run(stack.repos, base, group),
        another_tree(NUMBER, Queued("", base, group), head, tree, want),
    )


def test_a_layer_whose_layer_below_moved_is_refused(stack: Stack, step: Step) -> None:
    """The layer below holds a commit this one does not: it is no layer of it."""
    head = stack.append(NUMBER, "upper")
    git(stack.repos.origin, "checkout", "-q", stack.lower, env=stack.make_env)
    stack.repos.write("b.txt", "pushed\n")
    stack.repos.publish("5", stack.repos.commit("the layer below moved"))
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(base, head, stack.lower)
    group = stack.repos.land(tree, base, "upper (#7)")
    refused(
        step.run(stack.repos, base, group),
        f"pull request #{NUMBER}'s current head {head} conflicts with the group's"
        f" base {base}, so the group is unverified",
    )


@pytest.mark.parametrize("number", ["5", "9"], ids=["pull-request", "issue"])
def test_a_number_that_is_no_layer_below_joins_nothing(
    number: str, stack: Stack, step: Step
) -> None:
    """A base naming an unrelated pull request, or an issue: today's merge."""
    stack.repos.branch("alone", stack.repos.base)
    stack.repos.write("b.txt", "alone\n")
    head = stack.repos.commit("alone")
    stack.repos.publish(NUMBER, head)
    stack.repos.clone()
    tree = stack.repos.merged(stack.repos.base, stack.lower)
    base = stack.repos.land(tree, stack.repos.base, f"lower (#{number})")
    group = stack.repos.squash(base, head)
    passed(step.run(stack.repos, base, group), group, head, base)
    assert queue_head.joined(base, head, None) == base


def test_a_branch_named_as_a_pull_requests_head_is_no_layer(
    stack: Stack, step: Step
) -> None:
    """Git lists `refs/heads/refs/pull/<n>/head` for `refs/pull/<n>/head` too."""
    head = stack.append(NUMBER, "upper")
    named = "refs/heads/refs/pull/5/head"
    git(stack.repos.origin, "update-ref", named, head, env=stack.make_env)
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(base, head, stack.lower)
    group = stack.repos.land(tree, base, "upper (#7)")
    passed(step.run(stack.repos, base, group), group, head, base)


def test_only_the_refs_asked_for_are_read(tmp_path: Path) -> None:
    """A branch no pull request is in, in any encoding, is not origin's answer.

    git's own rule gives the one ref asked for, and any ref that ends as it
    does: a branch whose name holds a no-break space is one name still.
    """
    history = histories.History(tmp_path)
    head, other = history.commit(histories.Commit(), histories.Commit(b"other"))
    ending = "refs/heads/a\u00a0b/refs/pull/5/head"
    history.refs({"refs/pull/5/head": head, ending: other})
    (history.store / "packed-refs").write_bytes(
        b"%s refs/heads/\xff\n" % other.encode()
    )
    with histories.standing(tmp_path, {}):
        assert queue_head.current_heads(["5"], None) == [head]


def test_the_joined_commit_is_made_where_git_has_no_identity(
    stack: Stack, step: Step
) -> None:
    """A runner's git has none: the commit's own is handed to the one call."""
    head = stack.append(NUMBER, "upper")
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    step.world(stack.repos, base, base)
    for who in ("AUTHOR", "COMMITTER"):
        for what in ("NAME", "EMAIL"):
            step.monkeypatch.delenv(f"GIT_{who}_{what}")
    onto = queue_head.joined(base, head, None)
    shown = git(
        stack.repos.checkout,
        *("show", "--no-patch", "--format=%an <%ae>%n%cn <%ce>%n%P%n%T%n%B", onto),
        env=stack.make_env,
    )
    assert shown.splitlines() == [
        "queue-head <queue-head@invalid>",
        "queue-head <queue-head@invalid>",
        f"{base} {stack.lower}",
        stack.repos.tree(base),
        f"{base} and its layers",
    ]


# A git that refuses one command, named by the row, and says what each
# request to origin was sent.
GIT = f"""#!{sys.executable}
import os, sys
said = " ".join(sys.argv[1:])
if os.environ["GIT_REFUSES"] in said:
    sys.exit("fatal: told to")
if sys.argv[1] in ("fetch", "ls-remote"):
    with open(os.environ["GIT_SENT"], "a") as sent:
        print(sys.argv[1], os.environ.get("GIT_CONFIG_VALUE_0"), file=sent)
os.environ["PATH"] = os.environ["PATH"].partition(os.pathsep)[2]
os.execvp("git", sys.argv)
"""


@pytest.fixture
def layer(stack: Stack, step: Step, store: standins.Store) -> tuple[Stack, str, str]:
    """Queue a second layer, for a step whose git is the stand-in.

    Returns:
        The stack, the layer's head and its base.

    """
    head = stack.append(NUMBER, "upper")
    stack.repos.clone()
    base = stack.land_lower(stack.repos.base)
    tree = stack.repos.merged(base, head, stack.lower)
    step.world(stack.repos, base, stack.repos.land(tree, base, "upper (#7)"))
    bins = stack.repos.origin.parent / "bins"
    store.plant(bins / "git", GIT)
    step.monkeypatch.setenv("PATH", str(bins), prepend=os.pathsep)
    step.monkeypatch.setenv("GIT_SENT", str(bins / "sent"))
    step.monkeypatch.setenv("GIT_REFUSES", "nothing")
    return stack, head, base


def test_each_request_to_origin_carries_the_job_s_token(
    layer: tuple[Stack, str, str], step: Step
) -> None:
    """The fetch and the question about the layers, one of each."""
    stack, _, _ = layer
    status, out, err = step.ended()
    assert status == 0, out + err
    basic = base64.b64encode(b"x-access-token:not-a-real-token").decode()
    sent = (stack.repos.origin.parent / "bins" / "sent").read_text()
    assert sent.splitlines() == [
        f"fetch AUTHORIZATION: basic {basic}",
        f"ls-remote AUTHORIZATION: basic {basic}",
    ]


def test_an_origin_that_cannot_answer_for_the_layers_is_refused(
    layer: tuple[Stack, str, str], step: Step
) -> None:
    """Without the landed pull requests' heads no layer is ruled out."""
    assert layer
    step.monkeypatch.setenv("GIT_REFUSES", "ls-remote")
    refused(
        step.ended(),
        "asking origin for the heads of the pull requests the base landed failed,"
        " so the group is unverified: fatal: told to",
    )


@pytest.mark.parametrize(
    ("refuses", "what"),
    [
        ("--first-parent", "read what {base} landed since {shared}"),
        ("rev-list {shared}..{head}", "list the commits of {head} since {shared}"),
        ("commit-tree", "join {base} to the layers it holds"),
    ],
    ids=["subjects", "commits", "join"],
)
def test_a_git_that_cannot_find_the_layers_is_gits_finding(
    refuses: str, what: str, layer: tuple[Stack, str, str], step: Step
) -> None:
    """Never a stack read as none: git's words (#3063)."""
    stack, head, base = layer
    names = {"base": base, "head": head, "shared": stack.repos.base}
    step.monkeypatch.setenv("GIT_REFUSES", refuses.format(**names))
    assert step.ended() == (
        1,
        "",
        f"{STEP}: git could not {what.format(**names)} (exit 1): fatal: told to\n",
    )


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
@pytest.mark.parametrize(
    "value",
    [None, 7, "a\0"],
    ids=["absent", "not-a-string", "nul"],
)
def test_a_merge_group_without_a_field_is_refused(
    key: str,
    value: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each of base_sha, head_sha and head_ref is needed, as text git can take."""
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
    """A tag on the head stays on origin: the step writes one ref."""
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


def test_a_count_set_empty_is_a_count_of_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git reads an empty GIT_CONFIG_COUNT as 0, and so does the token's place."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "")
    env = queue_head.authorized("a-token")
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.extraheader"


@pytest.mark.parametrize("token", [None, "a-token"], ids=["unset", "set"])
@pytest.mark.parametrize(
    "ask",
    [
        lambda token: queue_head.fetch_head(NUMBER, token),
        lambda token: queue_head.current_heads([NUMBER], token),
    ],
    ids=["fetch", "ls-remote"],
)
def test_the_token_reaches_origin_beside_the_callers_config(
    ask: Callable[[str | None], object],
    token: str | None,
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is git's basic auth header, added after any config set.

    Each request is refused by an origin that holds nothing; what it was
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
            ask(token)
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
        {"pull_request": {"base": {"ref": "a\0"}}},
    ],
    ids=["absent", "no-object", "no-base", "not-a-string", "nul"],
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
    [{"after": "b" * 40}, {"before": 7}, {"before": "a\0"}],
    ids=["absent", "not-a-string", "nul"],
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
        lambda: queue_head.check("a" * 40, "a" * 40, "b" * 40, NUMBER, "c" * 40),
        f"say whether {'c' * 40} merges onto {'a' * 40}",
    ),
    "joined": (
        lambda: queue_head.joined("a" * 40, "b" * 40, None),
        f"say whether {'a' * 40} and {'b' * 40} share a commit",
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
        queue_head.check(repos.base, repos.base, absent, NUMBER, repos.base)


# What a stand-in git answers each question, `aa` naming any commit or tree.
ANSWERS = {
    "show-ref": b"",
    "merge-base": b"aa\n",
    "--first-parent": b"lower (#5)\n",
    "rev-list": b"aa\n",
    "ls-remote": b"aa\trefs/pull/5/head\n",
    "commit-tree": b"aa\n",
    "merge-tree": b"aa\n",
    "rev-parse": b"aa\n",
}


@pytest.mark.parametrize(
    ("asked", "read"),
    [
        pytest.param("merge-base", lambda: queue_head.left("main"), id="left"),
        *(
            pytest.param(
                asked, lambda: queue_head.joined("base", "head", None), id=asked
            )
            for asked in ("merge-base", "rev-list", "commit-tree")
        ),
        *(
            pytest.param(
                asked,
                lambda: queue_head.check("base", "base", "group", NUMBER, "head"),
                id=asked,
            )
            for asked in ("merge-tree", "rev-parse")
        ),
    ],
)
def test_an_id_that_is_not_utf8_is_refused(asked: str, read: Callable[[], str]) -> None:
    """Each of git's answers is read by the belt's one rule (#3679)."""

    def git(call: Call) -> Answer:
        question = next(word for word in ANSWERS if word in call.argv)
        return Answer(out=b"\xff\n" if question == asked else ANSWERS[question])

    with (
        answering(git),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        read()
