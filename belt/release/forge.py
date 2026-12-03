"""The forge calls the release path writes with (#633, #1260, #1897).

Org canon; docs/release.md says where each call sits. A library, not a
command: `belt release-pr` imports it, and so may any other canon
command that writes a commit to a branch.

- `api(what, *args)`: one `gh api` call a run cannot survive. A call
  the forge refuses names itself, `could not <what>`, with what the
  forge said about the refusal: the status, the request id GitHub
  support can look up, and the permissions the endpoint would have
  accepted. Four runs died on `gh: Resource not accessible by
  integration (HTTP 403)` and nothing else, so a red that reads as a
  permissions fact could not be traced to a call (#633). This is not a
  retry: a refused call still fails the run, raising `RefusedError`,
  which carries the forge's whole answer for the one caller that tells
  one refusal from another.
- `signed_commit(...)`: the one way a canon command writes a commit to
  a branch (#1897). The commit is created through GitHub's API rather
  than with `git commit`, because org repositories require signed
  commits and a runner has no signing key: a locally made commit is
  `verified: false`, and the pull request is then unmergeable. GitHub
  signs a commit created through its API with its own key, and
  createCommitOnBranch writes every file in a single commit, which the
  REST contents endpoint cannot do. The commit is read back and its
  signature proved rather than assumed.
- `planned_head()`: the head check both Release-PR writers make before
  their first write (#1260). A run acts only for the commit the default
  branch is at. The plan was made when the job started, and the job
  measures the tree, so it runs for minutes; if the branch moves in that
  time (the Release PR itself being merged is the case measured on
  edtf) the plan is stale. Opened from it, a PR names a version that
  already exists; closing from it, a run could close a PR a newer run
  just opened. The run for the newer commit maintains the PR, so this
  one writes nothing. The concurrency group cannot say this: it
  serialises runs, it does not tell a run its commit is stale. The
  window left between this read and the first write is backstopped by
  `belt tag-release`, which refuses to mint on a stale path; no second
  lock.

Needs `gh` on PATH, `GH_TOKEN` and `GITHUB_REPOSITORY`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

from belt import findings, typed_std

# What `gh api --include` prints of a refusal that names it (#633).
_SAID = re.compile(
    r"^(HTTP/|x-github-request-id:|x-accepted-github-permissions:)", re.IGNORECASE
)
_OID = re.compile(r"[0-9a-f]{40}")


class RefusedError(RuntimeError):
    """A forge call failed; its finding has been written."""

    def __init__(self, what: str, answer: str) -> None:
        """Keep the call's name and the forge's whole answer."""
        super().__init__(f"could not {what}")
        self.answer = answer

    def said(self, pattern: str) -> bool:
        """Whether the forge's answer has a line matching an ERE.

        Returns:
            True when a line of the answer matches `pattern`.

        """
        return any(re.search(pattern, line) for line in self.answer.splitlines())


class MovedError(RuntimeError):
    """The default branch moved while the run was planning: write nothing."""


def gh(
    *args: str, capture: bool = True, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the `gh` CLI, its standard error the run's own.

    Returns:
        The completed process, never raising on a non-zero status.

    """
    sys.stdout.flush()
    return subprocess.run(
        [typed_std.on_path("gh"), *args],
        input=stdin,
        stdout=subprocess.PIPE if capture else None,
        text=True,
        check=False,
    )


def output(text: str) -> str:
    """Read a captured output as `$(...)` would: trailing newlines dropped.

    Returns:
        The text without its trailing newlines.

    """
    return text.rstrip("\n")


def api(what: str, *args: str, stdin: str | None = None) -> str:
    """Make one `gh api` call a run cannot survive.

    `--include` goes last so the call still reads as the call; gh
    prints the response headers, a blank line, then the body any
    `--jq` has filtered.

    Returns:
        The body, as `$(...)` would read it.

    Raises:
        RefusedError: the forge refused the call; its finding names
            `what` and carries the status and request lines.

    """
    done = gh("api", *args, "--include", stdin=stdin)
    out = done.stdout or ""
    if done.returncode != 0:
        said = [
            line
            for line in (raw.replace("\r", "") for raw in out.splitlines())
            if _SAID.match(line)
        ]
        findings.finding("", f"could not {what}", said)
        raise RefusedError(what, out)
    lines = out.splitlines()
    blank = next((i for i, line in enumerate(lines) if not line.rstrip("\r")), None)
    body = [] if blank is None else lines[blank + 1 :]
    return output("\n".join(body))


def quietly(*args: str) -> bool:
    """Make a `gh api` call whose answer and complaint go unsaid.

    Returns:
        True when the call succeeds.

    """
    sys.stdout.flush()
    return (
        subprocess.run(
            [typed_std.on_path("gh"), "api", *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )


def repository() -> str:
    """Name the repository the run writes to.

    Returns:
        `GITHUB_REPOSITORY`.

    """
    return os.environ["GITHUB_REPOSITORY"]


def planned_head() -> str:
    """Check the default branch is still at the commit the run planned from.

    On a push the run planned from `GITHUB_SHA`. On a release-published
    refresh `GITHUB_SHA` is the tagged commit and the checkout is the
    default branch, so the commit the plan was made from is the one
    checked out.

    A read that cannot be completed is a failure by name, never
    "unchanged": reading an error as a match is exactly the stale write
    this guards.

    Returns:
        The head: the commit the run planned from.

    Raises:
        RefusedError: the head could not be read.
        MovedError: the branch has moved; its reason has been said.

    """
    repo = repository()
    planned = os.environ["GITHUB_SHA"]
    if os.environ.get("GITHUB_EVENT_NAME") == "release":
        planned = subprocess.run(
            [typed_std.on_path("git"), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    owner, _, name = repo.partition("/")
    query = (
        f'{{ repository(owner: "{owner}", name: "{name}")'
        " { defaultBranchRef { target { oid } } } }"
    )
    done = gh(
        "api",
        "graphql",
        "-f",
        f"query={query}",
        "--jq",
        ".data.repository.defaultBranchRef.target.oid",
    )
    head = output(done.stdout or "") if done.returncode == 0 else ""
    if not _OID.fullmatch(head):
        what = f"read the default branch head of {repo}"
        findings.finding("", f"could not {what}")
        raise RefusedError(what, "")
    if head != planned:
        print(
            f"main moved to {head} while this run was planning;"
            " the run for that commit maintains the Release PR",
            flush=True,
        )
        raise MovedError(head)
    return head


@dataclass(frozen=True)
class Commit:
    """One commit to write: where, on what, saying what, carrying what."""

    noun: str
    branch: str
    head: str
    headline: str
    body: str
    changes: dict[str, object]


def signed_commit(commit: Commit) -> str:
    """Write one commit onto a branch through the API, and prove it signed.

    The branch's head must be `commit.head`; `commit.changes` is
    createCommitOnBranch's `fileChanges` object, `{"additions": [...],
    "deletions": [...]}`. The message is the headline, then the body.

    Returns:
        The new commit's oid, once GitHub reports it signed.

    Raises:
        RefusedError: the forge refused the commit, answered with no
            commit, or reported the commit unsigned; each names the
            commit by its noun.

    """
    repo = repository()
    request = {
        "query": (
            "mutation($input: CreateCommitOnBranchInput!) {"
            "  createCommitOnBranch(input: $input) { commit { oid } }"
            "}"
        ),
        "variables": {
            "input": {
                "branch": {
                    "repositoryNameWithOwner": repo,
                    "branchName": commit.branch,
                },
                "message": {"headline": commit.headline, "body": commit.body},
                "fileChanges": commit.changes,
                "expectedHeadOid": commit.head,
            }
        },
    }
    oid = api(
        f"create the {commit.noun} on {commit.branch}",
        "graphql",
        "--input",
        "-",
        "--jq",
        ".data.createCommitOnBranch.commit.oid",
        stdin=json.dumps(request),
    )
    if not oid:
        message = "the API returned no commit"
        findings.finding("", message)
        raise RefusedError(message, "")
    verified = api(
        f"read back the {commit.noun} {oid}",
        f"repos/{repo}/commits/{oid}",
        "--jq",
        ".commit.verification.verified",
    )
    if verified != "true":
        message = f"{commit.noun} {oid} is unsigned; the PR would be unmergeable"
        findings.finding("", message)
        raise RefusedError(message, "")
    return oid
