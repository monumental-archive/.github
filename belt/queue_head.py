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
built from the real head. A batch needs nothing more:
each entry has its own queue ref and run, and its base is the entry
ahead of it, which is what `base_sha` says.

UNVERIFIED IS RED, each by name: no event file, one that cannot be read
or decoded, an event with no `merge_group` or without its `base_sha`,
`head_sha` or `head_ref`, a `head_ref` that is not a queue ref, a base
or group commit missing from the checkout, a fetch that fails, a merge
that conflicts.

INPUTS. The merge group is read from the event file the runner names in
`GITHUB_EVENT_PATH`, by `event()`, the one reader of it: `lint:commits`
takes the queue entry's base from `group()` too (#2454), and the Python
mutation gate a push's base from `before()` (#2698). Its `merge_group`:

- `base_sha`: the commit the entry merges onto;
- `head_sha`: the group commit;
- `head_ref`: `refs/heads/gh-readonly-queue/<base>/pr-<n>-<sha>`, the
  one place the pull request's number appears.

And from the environment, as the step sets it:

- `ORG_QUEUE_TOKEN`: the job's own token. The checkout keeps no
  credentials and a private repository refuses an anonymous fetch, so
  the token is handed to the one `git fetch` through git's environment
  config, never its argv. Unset, the fetch is anonymous.

It fetches `refs/pull/<n>/head` from `origin` with git: no API request.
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

from belt import decoded, findings

# The queue's branch for one entry. The base branch may hold slashes;
# the entry's own segment is the last one.
QUEUE_REF = re.compile(
    r"^refs/heads/gh-readonly-queue/.+/pr-(?P<number>[1-9][0-9]*)-[0-9a-f]{40,64}$"
)


class Group(NamedTuple):
    """A merge group, as its event names it."""

    base: str
    head: str
    ref: str


def event(subject: str) -> tuple[str, dict[str, object]]:
    """Read the event file the runner names.

    Returns:
        The file's path and the event it holds.

    Raises:
        findings.RefusedError: There is no event file, or it cannot be
            read or decoded; each says that `subject` is unknown.

    """
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        raise findings.RefusedError(
            f"GITHUB_EVENT_PATH is not set, so {subject} is unknown and unverified",
            annotate=True,
        )
    try:
        found = decoded.as_object(
            decoded.load_json(Path(path).read_bytes()), "the event"
        )
    except OSError as err:
        raise findings.RefusedError(
            f"the event file {path} cannot be read, so {subject} is"
            f" unknown and unverified: {err.strerror}",
            annotate=True,
        ) from None
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"the event file {path} cannot be decoded, so {subject} is"
            f" unknown and unverified: {err}",
            annotate=True,
        ) from None
    return path, found


def group() -> Group:
    """Read the merge group from the event file the runner names.

    Returns:
        The group's base, head (the group commit) and queue ref.

    Raises:
        findings.RefusedError: There is no event file, it cannot be read or decoded,
            or it names no merge group with all three.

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
        The commit the default branch was at before the push.

    Raises:
        findings.RefusedError: There is no event file, it cannot be read
            or decoded, or it names no `before`.

    """
    path, pushed = event("the push's base")
    found = pushed.get("before")
    if not isinstance(found, str):
        raise findings.RefusedError(
            f"the event in {path} has no before, so the push's base is unknown",
            annotate=True,
        )
    return found


def git(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run one git command and capture it.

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
    done = git("rev-parse", "--verify", f"{sha}^{{commit}}")
    if done.returncode != 0:
        raise findings.RefusedError(
            f"the merge group's {what} commit {sha!r} is not in the checkout,"
            " so the group is unverified",
            annotate=True,
        )
    return done.stdout.strip()


def fetch_head(number: str, token: str | None) -> str:
    """Fetch the pull request's current head from `origin`.

    Returns:
        The head's commit id.

    Raises:
        findings.RefusedError: The fetch fails.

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
        env=env,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"fetching pull request #{number}'s head (refs/pull/{number}/head)"
            f" from origin failed, so the group is unverified: {done.stderr.strip()}",
            annotate=True,
        )
    return git("rev-parse", ref).stdout.strip()


def check(base: str, group: str, number: str, head: str) -> str:
    """Hold the group's tree to the current head merged onto the base.

    Returns:
        The tree both agree on.

    Raises:
        findings.RefusedError: The merge conflicts, or the trees differ.

    """
    merged = git("merge-tree", base, head)
    if merged.returncode == 1:
        raise findings.RefusedError(
            f"pull request #{number}'s current head {head} conflicts with the"
            f" group's base {base}, so the group is unverified",
            annotate=True,
        )
    if merged.returncode != 0:
        raise findings.RefusedError(
            f"merging pull request #{number}'s current head {head} onto the"
            f" group's base {base} failed, so the group is unverified:"
            f" {merged.stderr.strip()}",
            annotate=True,
        )
    want = merged.stdout.splitlines()[0].strip()
    have = git("rev-parse", f"{group}^{{tree}}").stdout.strip()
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
    head = fetch_head(number, os.environ.get("ORG_QUEUE_TOKEN"))
    tree = check(base, built, number, head)
    return (
        f"queue-head: merge group {built} is pull request #{number}'s current"
        f" head {head} merged onto {base} (tree {tree})"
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
