"""Refuse a merge group not built from its pull request's current head.

The gate job's merge-group step calls this as its one command (#1422).

WHY. On edtf#265 the head was force-pushed in the same second the pull
request was queued, and the queue built its group from the head as it
was before the push. The gate ran green on that, the squash took the new
title, and the default branch got the new title over the old tree.
Nothing was red at any point. The same race is open to every armed pull
request.

THE CHECK. A queue squashes, merges or rebases, and each lands the same
tree: the pull request's head merged onto the group's base. A squash
never makes the head an ancestor of the group commit, so the check
compares TREES: `git merge-tree <base> <current head>` must equal the
group commit's tree. A difference means the pull request moved after it
was queued, and the step is red with both heads (the group's and the
pull request's). The queue removes the entry, and the next enqueue is
built from the real head. Each entry of a batch has its own queue ref
and run, and its base is the entry ahead of it, which is what `base_sha`
says.

A STACK (#3408) is a batch where a pull request was built on the entry
ahead of it. Its head still holds the lower layer's own commits, and its
base holds them squashed, so git's own merge base would count the lower
layer's lines twice and call them a conflict. The queue applies the
layer's own change alone, and so does the check: where the entry ahead's
pull request head is an ancestor of this one's, the merge is taken from
that head (`git merge-tree --merge-base`). The entry ahead is the queue
branch at `base_sha`. Where no queue branch is there, or its pull
request is no ancestor, the merge base is git's own.

UNVERIFIED IS RED, each by name: no event file, one that cannot be read
or decoded, an event with no `merge_group` or without its `base_sha`,
`head_sha` or `head_ref`, a `head_ref` that is not a queue ref, a base
or group commit missing from the checkout, a fetch of either pull
request's head that fails or leaves no commit, a merge that conflicts.
A git that cannot answer for the checkout is `tracked`'s one refusal, in
git's words (#3063).

THE BASE OF A CHANGE (`base()`, #2977) is read here too, for whatever
judges only what a change touches:

- a pull request: where HEAD left the branch the event says it targets.
  The gate checks out the merge commit, so that is the commit it was
  merged onto; the event's own `base.sha` can lag it, and would charge
  the change with lines other pull requests merged;
- a merge group: its `base_sha`;
- a push: its `before`, the commit the branch was at;
- anything else, a clone above all: where HEAD left origin/main.

THE HEAD OF A CHANGE (`head()`, #3156) is read here too, for the lints
that judge its own commits: on a pull request's run the head is the
merge's second parent; everywhere else it is HEAD. The event decides,
never the shape of the commit: a branch that merged main in has a HEAD
with two parents as well, and its second is main.

INPUTS. The event is read from the file the runner names in
`GITHUB_EVENT_PATH`, by `event()`, the one reader of it: `lint:commits`
takes the queue entry's base from `group()` too (#2454). Its
`merge_group`:

- `base_sha`: the commit the entry merges onto;
- `head_sha`: the group commit;
- `head_ref`: `refs/heads/gh-readonly-queue/<base>/pr-<n>-<sha>`, the
  one place the pull request's number appears.

And from the environment, as the step sets it:

- `ORG_QUEUE_TOKEN`: the job's own token. The checkout keeps no
  credentials and a private repository refuses an anonymous fetch, so
  the token is handed to each `git fetch` through git's environment
  config, never its argv. Unset, the fetch is anonymous.

It fetches `refs/pull/<n>/head` and the queue's branches from `origin`
with git, then the entry ahead's `refs/pull/<n>/head` where there is
one: no API request.
It names no organisation, repository or branch.

stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings, inputs, tracked

# The queue's branch for one entry. The base branch may hold slashes;
# the entry's own segment is the last one.
QUEUE_REF = re.compile(
    r"^refs/heads/gh-readonly-queue/.+/pr-(?P<number>[1-9][0-9]*)-[0-9a-f]{40,64}$"
)
# Where the command keeps the queue's branches it fetched, each under its
# own name below `refs/`, whatever the checkout itself brought.
QUEUE_BRANCHES = "refs/queue-head/heads/gh-readonly-queue/"


class Group(NamedTuple):
    """A merge group, as its event names it."""

    base: str
    head: str
    ref: str


def event(subject: str) -> tuple[str, dict[str, object]]:
    """Read the event file the runner names.

    No event file named is the reader's refusal.

    Returns:
        The file's path and the event it holds.

    Raises:
        findings.RefusedError: The event file cannot be read or decoded;
            it says that `subject` is unknown.

    """
    path = inputs.required(
        "GITHUB_EVENT_PATH",
        f"without it {subject} is unknown and unverified",
        annotate=True,
    )
    try:
        found = decoded.as_object(decoded.json_file(Path(path)), "the event")
    except OSError as err:
        raise findings.RefusedError(
            f"the event file cannot be read, so {subject} is"
            f" unknown and unverified: {err.strerror}",
            subject=path,
            annotate=True,
        ) from None
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"the event file cannot be decoded, so {subject} is"
            f" unknown and unverified: {err}",
            subject=path,
            annotate=True,
        ) from None
    return path, found


def group() -> Group:
    """Read the merge group from the event file the runner names.

    Returns:
        The group's base, head (the group commit) and queue ref.

    Raises:
        findings.RefusedError: The event names no merge group with all three.

    """
    path, queued = event("the merge group")
    found = queued.get("merge_group")
    if not decoded.is_object(found):
        raise findings.RefusedError(
            f"the event in {path} has no merge_group, so the merge group is"
            " unknown and unverified",
            annotate=True,
        )
    fields: list[str] = []
    for key in ("base_sha", "head_sha", "head_ref"):
        value = found.get(key)
        if not isinstance(value, str):
            raise findings.RefusedError(
                f"the event in {path} has no merge_group.{key}, so the merge"
                " group is unverified",
                annotate=True,
            )
        fields.append(value)
    base, head, ref = fields
    return Group(base=base, head=head, ref=ref)


def before() -> str:
    """Read a push's base, its `before`, from the event file the runner names.

    Returns:
        The commit the branch was at before the push.

    Raises:
        findings.RefusedError: The event names no `before`.

    """
    path, pushed = event("the push's base")
    found = pushed.get("before")
    if not isinstance(found, str):
        raise findings.RefusedError(
            f"the event in {path} has no before, so the push's base is unknown",
            annotate=True,
        )
    return found


def target() -> str:
    """Read the branch a pull request targets from the event file.

    Returns:
        The branch's name.

    Raises:
        findings.RefusedError: The event names no `pull_request.base.ref`.

    """
    path, opened = event("the pull request's base")
    found: object = opened
    for key in ("pull_request", "base", "ref"):
        found = found.get(key) if decoded.is_object(found) else None
    if not isinstance(found, str):
        raise findings.RefusedError(
            f"the event in {path} has no pull_request.base.ref, so the pull"
            " request's base is unknown",
            annotate=True,
        )
    return found


def left(branch: str) -> str:
    """Find where HEAD left a branch of `origin`.

    Returns:
        Their merge base.

    Raises:
        findings.RefusedError: The checkout has no such branch, or HEAD
            shares no commit with it.

    """
    ref = f"refs/remotes/origin/{branch}"
    held = tracked.ref(ref)
    shared = (
        tracked.asked(f"HEAD shares a commit with {ref}", ["merge-base", ref, "HEAD"])
        if held
        else None
    )
    if shared is None:
        raise findings.RefusedError(
            f"HEAD has no merge base with origin/{branch}, so the change has no"
            " base to be measured from",
            [] if held else [f"the checkout has no {ref}"],
        )
    return shared.decode().strip()


def base() -> str:
    """Name the commit a change is measured from.

    Returns:
        The base's commit id, held by the checkout.

    Raises:
        findings.RefusedError: The base the event names is not in the
            checkout.

    """
    match os.environ.get("GITHUB_EVENT_NAME"):
        case "pull_request":
            return left(target())
        case "merge_group":
            named = group().base
        case "push":
            named = before()
        case _:
            return left("main")
    held = tracked.commit(named)
    if held is None:
        raise findings.RefusedError(
            f"the change's base {named} is not in the checkout, so what it"
            " changed is unknown"
        )
    return held


def head() -> str:
    """Name the change's own last commit.

    `HEAD^2` when `GITHUB_EVENT_NAME` is `pull_request`: the run sits on
    GitHub's merge of the pull request, and `ci.yml` checks out no other
    ref. `HEAD` for every other event and for none.

    Returns:
        A revision naming it.

    """
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        return "HEAD^2"
    return "HEAD"


def git(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Ask `origin`, under an environment that holds the token.

    What is asked of the checkout goes through `tracked` (#3063).

    Returns:
        The run.

    """
    return subprocess.run(["git", *args], env=env, capture_output=True, text=True)


def number_of(ref: str) -> str:
    """Read the pull request's number from the group's queue ref.

    Returns:
        The number, as written in the ref.

    Raises:
        findings.RefusedError: The ref is not a merge-queue ref.

    """
    match = QUEUE_REF.match(ref)
    if match is None:
        raise findings.RefusedError(
            f"the merge group's head_ref {ref!r} is not a merge-queue ref"
            " (refs/heads/gh-readonly-queue/<base>/pr-<n>-<sha>), so the pull"
            " request it came from is unknown and the group is unverified",
            annotate=True,
        )
    return match["number"]


def commit(sha: str, what: str) -> str:
    """Resolve a commit the checkout must already hold.

    Returns:
        The full commit id.

    Raises:
        findings.RefusedError: The commit is not in the checkout.

    """
    held = tracked.commit(sha)
    if held is None:
        raise findings.RefusedError(
            f"the merge group's {what} commit {sha!r} is not in the checkout,"
            " so the group is unverified",
            annotate=True,
        )
    return held


def fetch_head(whose: str, number: str, token: str | None, *beside: str) -> str:
    """Fetch a pull request's current head from `origin`.

    `whose` names the pull request's part in a refusal, and `beside` holds
    the refspecs the same fetch also brings.

    Returns:
        The head's commit id.

    Raises:
        findings.RefusedError: The fetch fails, or left no commit.

    """
    ref = f"refs/queue-head/pr-{number}"
    env = dict(os.environ)
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        count = int(env.get("GIT_CONFIG_COUNT", "0"))
        env["GIT_CONFIG_COUNT"] = str(count + 1)
        env[f"GIT_CONFIG_KEY_{count}"] = (
            "http.extraheader"  # pragma: no mutate -- git reads a config key's section and name without case, so HTTP.EXTRAHEADER is this key
        )
        env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic}"
    done = git(
        "fetch",
        "--no-tags",
        "origin",
        f"+refs/pull/{number}/head:{ref}",
        *beside,
        env=env,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"fetching {whose} #{number}'s head (refs/pull/{number}/head)"
            f" from origin failed, so the group is unverified: {done.stderr.strip()}",
            annotate=True,
        )
    head = tracked.commit(ref)
    if head is None:
        raise findings.RefusedError(
            f"fetching {whose} #{number}'s head (refs/pull/{number}/head)"
            " from origin left no commit, so the group is unverified",
            annotate=True,
        )
    return head


def layer_below(base: str, head: str, token: str | None) -> str | None:
    """Name the head of the entry ahead, where this pull request is built on it.

    The entry ahead is the queue branch at the group's base, among those
    already fetched.

    Returns:
        The commit the merge is taken from; None where git's own merge
        base is the one: no entry ahead, or one that is no ancestor.

    """
    branch = tracked.answer(
        f"name the queue branch at {base}",
        [
            "for-each-ref",
            f"--points-at={base}",
            "--format=refs/%(refname:lstrip=2)",
            QUEUE_BRANCHES,
        ],
    )
    ahead = QUEUE_REF.match(branch.decode())
    if ahead is None:
        return None
    below = fetch_head("the entry ahead, pull request", ahead["number"], token)
    stacked = tracked.asked(
        f"{below} is an ancestor of {head}",
        ["merge-base", "--is-ancestor", below, head],
    )
    return None if stacked is None else below


def check(base: str, group: str, number: str, head: str, below: str | None) -> str:
    """Hold the group's tree to the current head merged onto the base.

    The merge is taken from `below`, the layer below's head, or from git's
    own merge base where there is none.

    Returns:
        The tree both agree on.

    Raises:
        findings.RefusedError: The merge conflicts, or the trees differ.

    """
    since = [] if below is None else [f"--merge-base={below}"]
    merged = tracked.asked(
        f"{head} merges onto {base}", ["merge-tree", *since, base, head]
    )
    if merged is None:
        raise findings.RefusedError(
            f"pull request #{number}'s current head {head} conflicts with the"
            f" group's base {base}, so the group is unverified",
            annotate=True,
        )
    want = merged.decode().strip()
    tree = tracked.answer(f"name {group}'s tree", ["rev-parse", f"{group}^{{tree}}"])
    have = tree.decode().strip()
    if want != have:
        raise findings.RefusedError(
            f"the merge group {group} was not built from pull request #{number}'s"
            f" current head {head}: the pull request moved after it was queued."
            f" The group's tree is {have}; {head} merged onto the base {base} is"
            f" {want}. Re-queue it, and the group is built from the real head",
            annotate=True,
        )
    return want


def verified() -> str:
    """Verify the merge group the event names.

    Returns:
        The step's closing line.

    """
    queued = group()
    number = number_of(queued.ref)
    base = commit(queued.base, "base")
    built = commit(queued.head, "group")
    token = os.environ.get("ORG_QUEUE_TOKEN")
    head = fetch_head(
        "pull request",
        number,
        token,
        f"+refs/heads/gh-readonly-queue/*:{QUEUE_BRANCHES}*",
    )
    below = layer_below(base, head, token)
    tree = check(base, built, number, head, below)
    since = "" if below is None else f" from the layer below's head {below}"
    return (
        f"queue-head: merge group {built} is pull request #{number}'s current"
        f" head {head} merged onto {base}{since} (tree {tree})"
    )


def main(argv: list[str]) -> int:
    """Verify the merge group against its pull request's current head.

    A group that is unverified is refused, annotated, where it is found.

    Returns:
        0 when the group is the current head merged onto its base.

    """
    argparse.ArgumentParser(
        prog="belt queue-head",
        description="Verify the merge group against its pull request's current head",
    ).parse_args(argv)
    print(verified())
    return 0
