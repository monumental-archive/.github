"""Keep exactly one Release PR, or none (release phase 1; docs/release.md).

`belt release-pr open` executes the release plan: it puts the plan's
commit on its branch and keeps exactly one Release PR open against it.
`belt release-pr close` is the nothing-to-release leg: it closes a
Release PR the default branch no longer backs (#1260). Both first make
the head check (belt/release/forge.py's `planned_head`), so a stale run
writes nothing.

OPEN makes no release decisions (stele#155). The version, the commit
subject, the files the commit carries, the branch it lands on and the
staging ref it is built through are all read from the plan document
`belt prepare-release` emitted. What remains is API plumbing, and it is here
rather than in the engine because it is capability, not judgment. Its
inputs, from the environment as the step sets them: `PLAN`, `GH_TOKEN`
(the tag-mint App token), `GITHUB_REPOSITORY`, `GITHUB_SHA`, `APP_SLUG`,
and `EXTRA_FILES`.

ONE BRANCH, not one per version: the plan names it. Keying the branch on
the computed version looks tidier and is a bug: when new commits change
the bump, a version-keyed branch opens a SECOND pull request and
abandons the first. Observed in the lab: a v0.7.1 PR stranded when the
range grew a feat and the bump moved to v0.8.0.

ONE MOVE. The branch is updated to the commit being released on every
run, so the PR always shows the release that would happen if it were
merged now, in one move from its old release commit straight to the new
one, via a staging ref. The obvious two-step (reset the branch to main,
then commit) leaves the branch momentarily identical to main, and GitHub
closes a pull request whose diff is empty; that churns the PR number and
throws away its review thread. The staging ref is disposable, no pull
request points at it, and it is deleted when the run ends.

A QUEUED RELEASE PR is taken out of the queue and regenerated (#1504).
The forge refuses to move a branch whose pull request is in the merge
queue (HTTP 422, "Branches that are queued for merging cannot be
updated"). Left there, the queue removes it for landing past its plan
(lint:release-planned, #1472), and nothing regenerates it until another
push: v1.69.4's Release PR was queued and removed four times in an hour.
So the run dequeues it, moves the branch as for any other, and says so
on the pull request. It never queues it again: merging a release stays a
person's act. A dequeue the forge refuses for want of permission exits 0
with nothing moved, saying the next push to the default branch
regenerates it. Every other refusal is a failure by name.

CLOSE: merging a Release PR is the commitment point, and its title names
a version. When the plan says there is nothing to release, a Release PR
still open is stale by definition (opened before its own merge landed,
or for a fix since reverted), and merging it would tag a version that
exists or one main no longer holds. So it is closed, with one comment
saying why. The branch is left; the next release overwrites it. The
branch name is `RELEASE_BRANCH`, `belt prepare-release`'s step output, never
the plan's: a nothing plan names no branch (stele v0.22.0 emits
`{"schema":7,"release":false}`).
"""

from __future__ import annotations

import argparse
import base64
import os
import re
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings
from belt.release import forge

_PLANNED_AT = re.compile(r"^Planned-At: ([0-9a-f]{40})$", re.MULTILINE)

OPEN_INPUTS = (
    ("PLAN", "the plan document belt prepare-release emitted"),
    ("GH_TOKEN", "the tag-mint App token, not GITHUB_TOKEN"),
    ("GITHUB_REPOSITORY", ""),
    ("GITHUB_SHA", ""),
    ("APP_SLUG", "the create-github-app-token app-slug output"),
)
CLOSE_INPUTS = (
    ("RELEASE_BRANCH", "the prepare step branch output"),
    ("GH_TOKEN", "the tag-mint App token, not GITHUB_TOKEN"),
    ("GITHUB_REPOSITORY", ""),
    ("GITHUB_SHA", ""),
)


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    leg: str


class FailedError(RuntimeError):
    """A step failed, and what said so has been said."""


def unset(inputs: tuple[tuple[str, str], ...]) -> bool:
    """Name the first input the step did not set, as a finding.

    Returns:
        True when an input is unset or empty.

    """
    for name, why in inputs:
        if not os.environ.get(name):
            findings.finding("", f"{name} must be set" + (f" ({why})" if why else ""))
            return True
    return False


def run(*args: str) -> str:
    """Run one `gh` command the run cannot survive; gh says why it failed.

    Returns:
        Its output, as `$(...)` would read it.

    Raises:
        FailedError: gh exited non-zero.

    """
    done = forge.gh(*args)
    if done.returncode != 0:
        raise FailedError
    return forge.output(done.stdout.decode())


def text(document: dict[str, object], key: str, where: str) -> str:
    """Read a string field of `where`, an absent or null one as empty.

    Returns:
        The string; empty for an absent or null field.

    """
    value = document.get(key)
    return "" if value is None else decoded.as_str(value, f"{where}'s {key}")


def part(document: dict[str, object], key: str) -> dict[str, object]:
    """Read an object of the plan, an absent or null one as empty.

    Returns:
        The object.

    """
    value = document.get(key)
    return {} if value is None else decoded.as_object(value, f"the plan's {key}")


def paths(commit: dict[str, object], key: str) -> list[str]:
    """Read a list of paths of the plan's commit, an absent or null one as empty.

    Returns:
        The paths.

    """
    value = commit.get(key)
    where = f"the plan's commit's {key}"
    if value is None:
        return []
    return [
        decoded.as_str(path, f"a path in {where}")
        for path in decoded.as_array(value, where)
    ]


def changes(plan: dict[str, object], extra: str) -> dict[str, object]:
    """Build the release commit's `fileChanges` from the plan.

    The commit's contents are the plan's, plus whatever a later
    derivation step produced that the plan could not have known about:
    the pgrx upgrade scripts, derived against the published release
    after the plan was made. A plan addition that no longer exists on
    disk is the old half of a rename and rides the commit as a deletion;
    the plan already states deletions of its own.

    Returns:
        `{"additions": [...], "deletions": [...]}`.

    """
    commit = part(plan, "commit")
    added = paths(commit, "additions")
    for path in extra.split():
        if path not in added:
            added.append(path)
    deletions: list[object] = [{"path": path} for path in paths(commit, "deletions")]
    additions: list[object] = []
    for path in added:
        if not Path(path).exists():
            deletions.append({"path": path})
            continue
        contents = base64.b64encode(Path(path).read_bytes()).decode()
        additions.append({"path": path, "contents": contents})
    return {"additions": additions, "deletions": deletions}


def body(version: str, head: str) -> str:
    """Word the Release PR's body.

    It ends in the default-branch commit the release was planned from:
    the squash carries it into the release commit, and the gate refuses
    to land that commit anywhere else (lint:release-planned, #1472).

    Returns:
        The body.

    """
    return f"""\
Merging this PR is the commitment point: it tags `v{version}` and cuts a
draft GitHub release, which triggers this repository's publish workflow to
build, prove, sign and attach the release artifacts.

Nothing is published until this is merged, and nothing outside this path
publishes at all.

- Version bumped to `{version}` across the workspace and its internal
  dependency constraints
- `CHANGELOG.md` regenerated from the conventional commits since the last
  tag

Review the changelog as release notes: this text is what the GitHub release
will carry.

The line below is the default-branch commit this release was planned
from. The squash carries it into the release commit, and the gate refuses
to land that commit anywhere else (lint:release-planned).

Planned-At: {head}"""


class Dequeued(NamedTuple):
    """A Release PR the run took out of the merge queue."""

    number: int
    line: str


class Release:
    """One run of the open leg: the plan and its branch."""

    def __init__(self, plan: dict[str, object]) -> None:
        """Read what the run needs from the plan and the environment."""
        self.repo = forge.repository()
        self.plan = plan
        self.version = text(plan, "version", "the plan")
        branch = part(plan, "branch")
        self.branch = text(branch, "name", "the plan's branch")
        self.staging = text(branch, "staging", "the plan's branch")
        self.title = text(part(plan, "commit"), "subject", "the plan's commit")

    def ref(self, name: str) -> str:
        """Name a branch's ref path in the repository.

        Returns:
            `repos/<repo>/git/refs/heads/<name>`.

        """
        return f"repos/{self.repo}/git/refs/heads/{name}"

    def place(self, name: str, sha: str, what: str) -> None:
        """Point a branch at a commit, creating the branch where it is absent."""
        if forge.quietly(f"repos/{self.repo}/git/ref/heads/{name}"):
            self.patch(name, sha, f"move {what} to {sha}")
        else:
            self.create(name, sha, f"create {what} at {sha}")

    def patch(self, name: str, sha: str, what: str) -> None:
        """Move an existing branch to a commit, by force."""
        forge.api(
            what,
            self.ref(name),
            "--method",
            "PATCH",
            "-f",
            f"sha={sha}",
            "-F",
            "force=true",
        )

    def create(self, name: str, sha: str, what: str) -> None:
        """Create a branch at a commit."""
        forge.api(
            what,
            f"repos/{self.repo}/git/refs",
            "--method",
            "POST",
            "-f",
            f"ref=refs/heads/{name}",
            "-f",
            f"sha={sha}",
        )

    def commit(self) -> str:
        """Write the release commit onto the staging ref, signed off.

        The release commit signs itself off like any other
        (OSPS-LE-01.01; `lint:dco` admits no exemption list), as the
        App's bot user, which differs per installation. Not via `gh api
        user`: an App installation token has no user context, and that
        endpoint answers 403. The slug is the token action's own output,
        and the numeric id is read from the public users endpoint. The
        bracketed `[bot]` suffix is part of the login and of the
        address: `lint:dco` matches the sign-off against the commit
        author verbatim.

        Returns:
            The release commit's oid.

        """
        slug = os.environ["APP_SLUG"]
        login = f"{slug}[bot]"
        bot_id = forge.api(
            f"read the bot user of {slug}", f"users/{slug}%5Bbot%5D", "--jq", ".id"
        )
        signoff = f"Signed-off-by: {login} <{bot_id}+{login}@users.noreply.github.com>"
        return forge.signed_commit(
            forge.Commit(
                noun="release commit",
                branch=self.staging,
                head=os.environ["GITHUB_SHA"],
                headline=self.title,
                body=signoff,
                changes=changes(self.plan, os.environ["EXTRA_FILES"]),
            )
        )

    def move(self, oid: str, head: str) -> Dequeued | None:
        """Move the release branch to the release commit, in one move.

        Returns:
            The pull request taken out of the merge queue, if one was.

        Raises:
            RefusedError: the forge refused a move other than a queued
                branch's.

        """
        if not forge.quietly(f"repos/{self.repo}/git/ref/heads/{self.branch}"):
            self.create(
                self.branch, oid, f"create {self.branch} at the release commit {oid}"
            )
            return None
        what = f"move {self.branch} to the release commit {oid}"
        try:
            self.patch(self.branch, oid, what)
        except forge.RefusedError as refused:
            if not (
                refused.said(r"^HTTP/[0-9.]+ 422")
                and refused.said("queued for merging cannot be updated")
            ):
                raise
            dequeued = self.dequeue(head)
            self.patch(self.branch, oid, what)
            return dequeued
        return None

    def dequeue(self, head: str) -> Dequeued:
        """Take the Release PR out of the merge queue (#1504).

        Returns:
            The pull request, and the line the run logs and comments
            once it is regenerated at `head`.

        Raises:
            FailedError: the queued pull request could not be read.
            DequeueRefusedError: the forge refused the dequeue for want of
                permission; said, and the run exits 0.
            RefusedError: a forge call failed otherwise, by name.

        """
        done = forge.gh("pr", "view", self.branch, "--json", "number,id,body")
        if done.returncode != 0:
            findings.finding(
                "", f"could not read the queued pull request for {self.branch}"
            )
            raise FailedError
        where = "the pull request"
        pr = decoded.as_object(decoded.load_json(done.stdout), where)
        number = decoded.as_int(pr.get("number"), f"{where}'s number")
        node = decoded.as_str(pr.get("id"), f"{where}'s id")
        found = _PLANNED_AT.search(decoded.as_str(pr.get("body"), f"{where}'s body"))
        planned = "an older commit"
        landed = "commits landed"
        if found:
            planned = found.group(1)
            ahead = forge.api(
                f"compare {planned} with {head}",
                f"repos/{self.repo}/compare/{planned}...{head}",
                "--jq",
                ".ahead_by",
            )
            landed = "1 commit landed" if ahead == "1" else f"{ahead} commits landed"
        mutation = (
            f'mutation {{ dequeuePullRequest(input: {{id: "{node}"}})'
            " { mergeQueueEntry { id } } }"
        )
        try:
            forge.api(
                f"take #{number} out of the merge queue",
                "graphql",
                "-f",
                f"query={mutation}",
            )
        except forge.RefusedError as refused:
            if refused.said(
                r'^HTTP/[0-9.]+ 403|"type": *"FORBIDDEN"'
                "|Resource not accessible by integration"
            ):
                print(
                    f"the forge refused to take #{number} out of the merge queue;"
                    f" it stays planned at {planned};"
                    " the next push to the default branch regenerates it"
                )
                raise DequeueRefusedError from refused
            raise
        return Dequeued(
            number,
            f"taken out of the merge queue: {landed} after this release"
            f" was planned; regenerated at {head}; queue it again",
        )

    def propose(self, dequeued: Dequeued | None, head: str) -> None:
        """Open the Release PR, or update the open one."""
        title, words = self.title, body(self.version, head)
        existing = run(
            "pr",
            "list",
            "--head",
            self.branch,
            "--state",
            "open",
            "--json",
            "number",
            "--jq",
            ".[0].number // empty",
        )
        if existing:
            run("pr", "edit", existing, "--title", title, "--body", words)
            print(f"updated PR #{existing}")
            if dequeued is not None:
                number, line = dequeued
                run("pr", "comment", str(number), "--body", line)
                print(f"#{number} {line}")
        else:
            run(
                "pr",
                "create",
                "--head",
                self.branch,
                "--base",
                "main",
                "--title",
                title,
                "--body",
                words,
            )
            print(f"opened the release PR for v{self.version}")


class DequeueRefusedError(Exception):
    """The forge refused the dequeue for want of permission: exit 0."""


def open_release(plan_path: str) -> int:
    """Execute the plan: commit, move the branch, keep one Release PR.

    Returns:
        The step's exit status.

    """
    plan = decoded.as_object(
        decoded.load_json(Path(plan_path).read_bytes()), "the plan"
    )
    release = Release(plan)
    stated = {
        "version": release.version,
        "title": release.title,
        "branch": release.branch,
        "staging": release.staging,
    }
    missing = next((field for field, value in stated.items() if not value), None)
    if missing:
        findings.finding("", f"the plan states no {missing}")
        return 1
    sha = os.environ["GITHUB_SHA"]
    try:
        head = forge.planned_head()
        release.place(release.staging, sha, f"the staging ref {release.staging}")
    except forge.MovedError:
        return 0
    except forge.RefusedError:
        return 1
    try:
        oid = release.commit()
        dequeued = release.move(oid, head)
        print(f"committed {oid} to {release.branch}, signature verified")
        release.propose(dequeued, head)
    except DequeueRefusedError:
        return 0
    except forge.RefusedError, FailedError:
        return 1
    finally:
        forge.quietly(release.ref(release.staging), "--method", "DELETE")
    return 0


def close_release() -> int:
    """Close every open Release PR on the branch, saying why.

    A list that cannot be read is a failure, never "none open": that
    would leave the stale PR standing and look exactly like the quiet
    case.

    Returns:
        The step's exit status.

    """
    repo, branch = forge.repository(), os.environ["RELEASE_BRANCH"]
    try:
        head = forge.planned_head()
    except forge.MovedError:
        return 0
    except forge.RefusedError:
        return 1
    done = forge.gh(
        "pr",
        "list",
        "--repo",
        repo,
        "--head",
        branch,
        "--state",
        "open",
        "--json",
        "number",
        "--jq",
        ".[].number",
    )
    if done.returncode != 0:
        findings.finding("", f"could not list the open pull requests on {branch}")
        return 1
    numbers = done.stdout.decode().split()
    if not numbers:
        print(f"no open Release PR on {branch}; nothing to close")
        return 0
    why = f"main holds nothing to release at {head}"
    for number in numbers:
        try:
            run(
                "pr",
                "close",
                number,
                "--repo",
                repo,
                "--comment",
                f"{why}; closed by the release workflow",
            )
        except FailedError:
            return 1
        print(f"closed PR #{number}: {why}")
    return 0


def main(argv: list[str]) -> int:
    """Open or close the Release PR.

    Returns:
        The step's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt release-pr", description="Keep exactly one Release PR, or none"
    )
    leg = parser.add_subparsers(dest="leg", required=True)
    leg.add_parser("open", help="execute the release plan and open its PR")
    leg.add_parser("close", help="close a Release PR left with nothing to release")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.leg == "open":
        if unset(OPEN_INPUTS):
            return 1
        return open_release(os.environ["PLAN"])
    if unset(CLOSE_INPUTS):
        return 1
    return close_release()
