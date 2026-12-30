"""The forge calls the release path makes (#633, #1260, #1897).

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
- `listed(endpoint)`: every page of a listing, for the commands that
  judge a repository's releases by it (`belt burn-records`, #1948) and
  for `belt audit-drafts`, which walks the org's.
- `sign_off(slug)`: the trailer a commit the App writes carries. Any
  commit signs itself off (OSPS-LE-01.01; `lint:dco` admits no
  exemption list), this one as the App's bot user, which differs per
  installation.
- `signed_commit(...)`: the one way a canon command writes a commit to
  a branch (#1897). The commit is created through GitHub's API rather
  than with `git commit`, because org repositories require signed
  commits and a runner has no signing key: a locally made commit is
  `verified: false`, and the pull request is then unmergeable. GitHub
  signs a commit created through its API with its own key, and
  createCommitOnBranch writes every file in a single commit, which the
  REST contents endpoint cannot do. The commit is read back and its
  signature proved rather than assumed.
- `head()`, `place_branch()` and `delete_branch()`: a branch read, put
  at a commit and removed. An absent branch is an answer, not a refused
  call, so `head` never reads a forge that could not answer as "no
  branch". `place_branch` is the one way a caller points a branch at a
  commit (#3474): moved by force where it exists, created where not.
- `merge_base()`: the commit where a branch left another.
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

Needs `gh` on PATH and `GH_TOKEN`, which `gh` reads.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import decoded, findings, inputs, pinned, workflow_command

if TYPE_CHECKING:
    from collections.abc import Iterable

# What `gh api --include` prints of a refusal that names it (#633).
_SAID = re.compile(
    r"^(HTTP/|x-github-request-id:|x-accepted-github-permissions:)", re.IGNORECASE
)
_OID = re.compile(r"[0-9a-f]{40}")


class RefusedError(findings.RefusedError):
    """A forge call failed, carrying its finding and the forge's answer (#2675)."""

    def __init__(self, message: str, answer: str, detail: Iterable[str] = ()) -> None:
        """Keep the finding's words and the forge's whole answer."""
        super().__init__(message, detail)
        self.answer = answer

    def says(self, pattern: str) -> bool:
        """Whether the forge's answer has a line matching an ERE.

        Returns:
            True when a line of the answer matches `pattern`.

        """
        return any(re.search(pattern, line) for line in decoded.lines(self.answer))


class MovedError(RuntimeError):
    """The default branch moved while the run was planning: write nothing."""


def gh(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """Run the `gh` CLI, its standard error the run's own.

    Returns:
        The completed process, never raising on a non-zero status.

    Raises:
        RefusedError: an argument holds a NUL, which no program can be
            given; it is quoted, and `gh` is not started.

    """
    unsayable = next((word for word in args if "\0" in word), None)
    if unsayable is not None:
        message = f"gh cannot be given {unsayable!r}: an argument holds no NUL"
        raise RefusedError(message, "")
    return subprocess.run(
        [pinned.tool("gh"), *args],
        input=stdin,
        stdout=subprocess.PIPE,
    )


def output(text: str) -> str:
    """Read a captured output as `$(...)` would: trailing newlines dropped.

    Returns:
        The text without its trailing newlines.

    """
    return text.rstrip("\n")


def printed(what: str, done: subprocess.CompletedProcess[bytes]) -> str:
    """Read what a `gh` call printed, or refuse the call by name.

    Returns:
        The text, its line breaks as `decoded.load_text` reads them.

    Raises:
        RefusedError: the bytes are not UTF-8.

    """
    try:
        return decoded.load_text(done.stdout)
    except decoded.UndecodableError as err:
        message = f"could not {what}"
        raise RefusedError(message, "", [f"gh's answer is {err}"]) from None


def api(what: str, *args: str, stdin: bytes | None = None) -> str:
    """Make one `gh api` call a run cannot survive.

    `--include` goes last so the call still reads as the call; gh
    prints the response headers, a blank line, then the body any
    `--jq` has filtered.

    Returns:
        The body, as `$(...)` would read it.

    Raises:
        RefusedError: the forge refused the call; its finding names
            `what` and carries the status and request lines. An answer
            that is not text is `printed`'s refusal.

    """
    done = gh("api", *args, "--include", stdin=stdin)
    if done.returncode != 0:
        answer = decoded.shown_text(done.stdout)
        message = f"could not {what}"
        said = [line for line in decoded.lines(answer) if _SAID.match(line)]
        raise RefusedError(message, answer, said)
    lines = decoded.lines(printed(what, done))
    body = lines[lines.index("") + 1 :] if "" in lines else []
    return output("\n".join(body))


def quietly(*args: str) -> bool:
    """Make a `gh api` call whose answer and complaint go unsaid.

    Returns:
        True when the call succeeds.

    """
    return (
        subprocess.run(
            [pinned.tool("gh"), "api", *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def listed(endpoint: str) -> list[dict[str, object]]:
    """Read every page of a forge listing, whole.

    Read whole, never piped into a reader that closes early: `gh
    --paginate` dies on SIGPIPE (the audit:source-vsa lesson).

    Returns:
        The listing's objects, every page's, in order.

    Raises:
        findings.RefusedError: the listing errored (gh's own words on
            stderr above) or is not a list of objects: unreadable is
            never clean.

    """
    argv = ("api", endpoint, "--paginate", "--slurp")
    done = gh(*argv)
    if done.returncode != 0:
        raise findings.RefusedError(f"gh {' '.join(argv)} exited {done.returncode}")
    pages = decoded.as_array(decoded.load_json(done.stdout), endpoint)
    return [
        decoded.as_object(item, endpoint)
        for page in pages
        for item in decoded.as_array(page, endpoint)
    ]


def planned_head(repo: str, sha: str) -> str:
    """Check the default branch is still at the commit the run planned from.

    `sha` is the run's `GITHUB_SHA`, which every run plans from: each is a
    push to the default branch or a dispatch on it (#3543).

    A read that cannot be completed is a failure by name, never
    "unchanged": reading an error as a match is exactly the stale write
    this guards.

    Returns:
        The head: the commit the run planned from.

    Raises:
        RefusedError: the head could not be read. A `repo` that is not
            `owner/name` is the reader's refusal.
        MovedError: the branch has moved; its reason has been said.

    """
    owner, name = inputs.repository(repo)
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
    what = f"read the default branch head of {repo}"
    head = output(printed(what, done))
    if done.returncode != 0 or not _OID.fullmatch(head):
        message = f"could not {what}"
        raise RefusedError(message, "")
    if head != sha:
        workflow_command.say(
            f"main moved to {head} while this run was planning;"
            " the run for that commit maintains the Release PR"
        )
        raise MovedError(head)
    return head


def commit_id(what: str, answer: str) -> str:
    """Hold the answer to `what` to a commit's id.

    Returns:
        The id.

    Raises:
        RefusedError: the answer is anything else.

    """
    if not _OID.fullmatch(answer):
        message = f"could not {what}"
        detail = [f"gh's answer is no commit id: {answer!r}"]
        raise RefusedError(message, answer, detail)
    return answer


def head(repo: str, branch: str) -> str:
    """Read the commit a branch is at.

    An answer that is not a commit is `commit_id`'s refusal.

    Returns:
        Its oid, or the empty string where there is no such branch.

    """
    what = f"read the head of {branch}"
    answer = api(
        what,
        f"repos/{repo}/git/matching-refs/heads/{branch}",
        "--jq",
        f'.[] | select(.ref == "refs/heads/{branch}") | .object.sha',
    )
    return commit_id(what, answer) if answer else ""


def merge_base(repo: str, base: str, head: str) -> str:
    """Read the commit where two commits' histories part.

    An answer that is not a commit is `commit_id`'s refusal.

    Returns:
        The oid of their merge base.

    """
    what = f"read the merge base of {base} and {head}"
    answer = api(
        what,
        f"repos/{repo}/compare/{base}...{head}",
        "--jq",
        ".merge_base_commit.sha",
    )
    return commit_id(what, answer)


def place_branch(repo: str, branch: str, oid: str) -> None:
    """Point a branch at a commit, creating the branch where it is absent.

    A head the forge refuses to read raises, and nothing is written.
    """
    if head(repo, branch):
        _move_branch(repo, branch, oid)
    else:
        _create_branch(repo, branch, oid)


def _create_branch(repo: str, branch: str, oid: str) -> None:
    """Create a branch at a commit."""
    api(
        f"create {branch} at {oid}",
        f"repos/{repo}/git/refs",
        "--method",
        "POST",
        "-f",
        f"ref=refs/heads/{branch}",
        "-f",
        f"sha={oid}",
    )


def _move_branch(repo: str, branch: str, oid: str) -> None:
    """Move an existing branch to a commit, by force."""
    api(
        f"move {branch} to {oid}",
        f"repos/{repo}/git/refs/heads/{branch}",
        "--method",
        "PATCH",
        "-f",
        f"sha={oid}",
        "-F",
        "force=true",
    )


def delete_branch(repo: str, branch: str) -> None:
    """Delete an existing branch."""
    api(
        f"delete {branch}",
        f"repos/{repo}/git/refs/heads/{branch}",
        "--method",
        "DELETE",
    )


def sign_off(slug: str) -> str:
    """Word the sign-off of a commit written as the App `slug`'s bot user.

    Not via `gh api user`: an App installation token has no user
    context, and that endpoint answers 403. The slug is the token
    action's own output, and the numeric id is read from the public
    users endpoint. The bracketed `[bot]` suffix is part of the login
    and of the address: `lint:dco` matches the sign-off against the
    commit author verbatim.

    Returns:
        The `Signed-off-by:` trailer.

    """
    login = f"{slug}[bot]"
    bot_id = api(
        f"read the bot user of {slug}", f"users/{slug}%5Bbot%5D", "--jq", ".id"
    )
    return f"Signed-off-by: {login} <{bot_id}+{login}@users.noreply.github.com>"


@dataclass(frozen=True)
class Commit:
    """One commit to write: where, on what, saying what, carrying what."""

    noun: str
    branch: str
    head: str
    headline: str
    body: str
    changes: dict[str, object]


def signed_commit(repo: str, commit: Commit) -> str:
    """Write one commit onto a branch of `repo` through the API; prove it signed.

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
    what = f"create the {commit.noun} on {commit.branch}"
    oid = api(
        what,
        "graphql",
        "--input",
        "-",
        "--jq",
        ".data.createCommitOnBranch.commit.oid",
        stdin=json.dumps(request).encode(),
    )
    if not oid:
        message = "the API returned no commit"
        raise RefusedError(message, "")
    commit_id(what, oid)
    verified = api(
        f"read back the {commit.noun} {oid}",
        f"repos/{repo}/commits/{oid}",
        "--jq",
        ".commit.verification.verified",
    )
    if verified != "true":
        message = f"{commit.noun} {oid} is unsigned; the PR would be unmergeable"
        raise RefusedError(message, "")
    return oid
