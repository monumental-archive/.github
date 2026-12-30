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
was queued, or the queue's merge dropped a change of its own, and the
step is red with the group and the pull request's head. The queue
removes the entry, and the next enqueue is built from the real head.
Each entry of a batch has its own queue ref and run, and its base is the
entry ahead of it, which is what `base_sha` says.

A STACK (#3408) is a pull request built on another, its layer below. Its
head holds the commits of the layers below, and once they land its base
holds them too, as squashes, which git cannot know: it would count their
lines as added twice, and call that a conflict. So the check tells it.
GitHub ends the subject of each squash with its pull request's number,
`(#<n>)`; a pull request that the base landed since the two parted, and
whose current head is among this head's own commits, is a layer below.
The base's tree is committed with the base and each such head as its
parents, a commit nothing refers to, and the merge is onto that: git
finds the merge base itself. With no layer below, it is onto the base.

UNVERIFIED IS RED, each by name: no event file, one that cannot be read
or decoded, an event with no `merge_group` or without its `base_sha`,
`head_sha` or `head_ref`, a `head_ref` that is not a queue ref, a base
or group commit missing from the checkout, a fetch that fails or leaves
no commit, an `origin` that cannot answer for the pull requests the base
landed, a merge that conflicts. A git that cannot answer for the
checkout is `tracked`'s one refusal, in git's words (#3063).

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
  credentials and a private repository refuses an anonymous request, so
  the token is handed to `git fetch` and `git ls-remote` through git's
  environment config, never their argv. Unset, both are anonymous.

It fetches `refs/pull/<n>/head` from `origin` with git, and asks it for
the heads of the pull requests the base landed: no API request.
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

from belt import decoded, findings, inputs, tracked, workflow_command

# The queue's branch for one entry. The base branch may hold slashes;
# the entry's own segment is the last one.
QUEUE_REF = re.compile(
    r"refs/heads/gh-readonly-queue/.+/pr-(?P<number>[1-9][0-9]*)-[0-9a-f]{40,64}"
)
# The pull request each squash landed, as GitHub ends its subject, one
# subject a line. A title may name others: GitHub's own is the last.
LANDED = re.compile(r"\(#(?P<number>[1-9][0-9]*)\)$", re.MULTILINE)


class Group(NamedTuple):
    """A merge group, as its event names it."""

    base: str
    head: str
    ref: str


def spelled(value: object) -> str | None:
    """Take an event's field that a git command is to hold.

    JSON can spell a NUL, and no argument can hold one, so a string with one
    names no commit and no branch.

    Returns:
        The string; None for what is not one, or not one git can be handed.

    """
    return value if isinstance(value, str) and "\0" not in value else None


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
    except decoded.UnreadableError as err:
        raise findings.RefusedError(
            f"the event file cannot be read, so {subject} is"
            f" unknown and unverified: {err.why.strerror}",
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
        value = spelled(found.get(key))
        if value is None:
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
    found = spelled(pushed.get("before"))
    if found is None:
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
    branch = spelled(found)
    if branch is None:
        raise findings.RefusedError(
            f"the event in {path} has no pull_request.base.ref, so the pull"
            " request's base is unknown",
            annotate=True,
        )
    return branch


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
    return decoded.load_text(shared).strip()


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


def git(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
    """Ask `origin`, under an environment that holds the token.

    What is asked of the checkout goes through `tracked` (#3063). What git
    prints is bytes: a remote's own words are in any encoding.

    Returns:
        The run.

    """
    return subprocess.run(["git", *args], env=env, capture_output=True)


def number_of(ref: str) -> str:
    """Read the pull request's number from the group's queue ref.

    Returns:
        The number, as written in the ref.

    Raises:
        findings.RefusedError: The ref is not a merge-queue ref.

    """
    match = QUEUE_REF.fullmatch(ref)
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


def authorized(token: str | None) -> dict[str, str]:
    """Add the token, where there is one, to git's environment config.

    Returns:
        The environment to ask `origin` under.

    """
    env = dict(os.environ)
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # Set and empty is a count of none, as git reads it.
        count = int(env.get("GIT_CONFIG_COUNT") or "0")
        env["GIT_CONFIG_COUNT"] = str(count + 1)
        env[f"GIT_CONFIG_KEY_{count}"] = (
            "http.extraheader"  # pragma: no mutate -- git reads a config key's section and name without case, so HTTP.EXTRAHEADER is this key
        )
        env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic}"
    return env


def fetch_head(number: str, token: str | None) -> str:
    """Fetch the pull request's current head from `origin`.

    Returns:
        The head's commit id.

    Raises:
        findings.RefusedError: The fetch fails, or left no commit.

    """
    ref = f"refs/queue-head/pr-{number}"
    done = git(
        "fetch",
        "--no-tags",
        "origin",
        f"+refs/pull/{number}/head:{ref}",
        env=authorized(token),
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"fetching pull request #{number}'s head (refs/pull/{number}/head)"
            " from origin failed, so the group is unverified:"
            f" {decoded.shown_text(done.stderr).strip()}",
            annotate=True,
        )
    head = tracked.commit(ref)
    if head is None:
        raise findings.RefusedError(
            f"fetching pull request #{number}'s head (refs/pull/{number}/head)"
            " from origin left no commit, so the group is unverified",
            annotate=True,
        )
    return head


def current_heads(numbers: list[str], token: str | None) -> list[str]:
    """Ask `origin` for the current heads of pull requests.

    A number that is no pull request's has none.

    Returns:
        Their commit ids.

    Raises:
        findings.RefusedError: `origin` cannot answer.

    """
    refs = [f"refs/pull/{number}/head" for number in numbers]
    done = git("ls-remote", "origin", *refs, env=authorized(token))
    if done.returncode != 0:
        raise findings.RefusedError(
            "asking origin for the heads of the pull requests the base landed"
            " failed, so the group is unverified:"
            f" {decoded.shown_text(done.stderr).strip()}",
            annotate=True,
        )
    # git matches a ref by its end too: a branch named refs/pull/<n>/head is listed.
    lines = decoded.lines(decoded.load_text(done.stdout))
    listed = (line.split("\t") for line in lines)
    return [head for head, ref in listed if ref in refs]


def joined(base: str, head: str, token: str | None) -> str:
    """Name the commit to merge the head onto: the base, and what it holds.

    Returns:
        The base where it landed no layer below; otherwise a commit of
        its tree whose parents are the base and each such layer's head.

    """
    met = tracked.asked(f"{base} and {head} share a commit", ["merge-base", base, head])
    if met is None:
        return base
    shared = decoded.load_text(met).strip()
    subjects = tracked.answer(
        f"read what {base} landed since {shared}",
        [
            *("rev-list", "--first-parent", "--no-commit-header", "--format=%s"),
            f"{shared}..{base}",
        ],
    )
    numbers = [
        landed.group("number") for landed in LANDED.finditer(os.fsdecode(subjects))
    ]
    if not numbers:
        return base
    held = tracked.answer(
        f"list the commits of {head} since {shared}", ["rev-list", f"{shared}..{head}"]
    )
    own = decoded.load_text(held).split()
    layers = [layer for layer in current_heads(numbers, token) if layer in own]
    if not layers:
        return base
    commit = tracked.answer(
        f"join {base} to the layers it holds",
        [
            *("-c", "user.name=queue-head", "-c", "user.email=queue-head@invalid"),
            *("commit-tree", f"{base}^{{tree}}", "-m", f"{base} and its layers"),
            *(f"-p{parent}" for parent in (base, *layers)),
        ],
    )
    return decoded.load_text(commit).strip()


def check(base: str, onto: str, group: str, number: str, head: str) -> str:
    """Hold the group's tree to the current head merged onto the base.

    `onto` is the commit that stands for the base in the merge, `joined`'s.

    Returns:
        The tree both agree on.

    Raises:
        findings.RefusedError: The merge conflicts, or the trees differ.

    """
    merged = tracked.asked(f"{head} merges onto {base}", ["merge-tree", onto, head])
    if merged is None:
        raise findings.RefusedError(
            f"pull request #{number}'s current head {head} conflicts with the"
            f" group's base {base}, so the group is unverified",
            annotate=True,
        )
    want = decoded.load_text(merged).strip()
    tree = tracked.answer(f"name {group}'s tree", ["rev-parse", f"{group}^{{tree}}"])
    have = decoded.load_text(tree).strip()
    if want != have:
        raise findings.RefusedError(
            f"the merge group {group} is not pull request #{number}'s current"
            f" head {head} landed on its base {base}: the group's tree is {have},"
            f" and the head landed on the base is {want}. Either the pull request"
            " moved after it was queued, or the queue's merge dropped a change of"
            " its own. Re-queue it; if it is refused again, merge the base branch"
            " in and queue it then",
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
    head = fetch_head(number, token)
    tree = check(base, joined(base, head, token), built, number, head)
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
    workflow_command.say(verified())
    return 0
