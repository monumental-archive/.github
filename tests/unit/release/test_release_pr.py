"""`belt release-pr` against a stubbed forge (#1260, #633, #1504).

The command is plumbing: its one decision past validation (is this
plan still for the commit the default branch is at, #1260) is read
from the forge. So each row runs `main` in process against a stubbed
`gh` first on PATH and asserts the forge calls it made, in order, and
what it said, not only how it exited.
"""

from __future__ import annotations

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt.release import release_pr
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

COMMAND = "release-pr"


def commit_input(request: Path) -> dict[str, object]:
    """Read the createCommitOnBranch input a run sent the forge.

    Returns:
        The mutation's `variables.input` object.

    """
    sent = decoded.as_object(decoded.load_json(request.read_bytes()), "the request")
    variables = decoded.as_object(sent["variables"], "variables")
    return decoded.as_object(variables["input"], "variables.input")


# `gh` for the Release-PR rows: a forge that answers every call
# `belt release-pr` makes and records each one's argv, NUL-separated,
# in ${STATE}/call-<n>, so a row asserts exactly what was asked of the
# forge and in what order. A read of a branch's head answers nothing,
# the forge's word for an absent branch, unless its path is listed in
# ${STATE}/exists, so a run that proceeds creates both branches; the
# open pull requests are a state file. A call listed in
# ${STATE}/queued is refused the way the forge refuses to move the
# branch of a pull request in the merge queue (#1472).
RELEASE_FORGE_STUB = """#!/usr/bin/env bash
set -uo pipefail
n=$(($(cat "${STATE}/count" 2> /dev/null || echo 0) + 1))
printf '%s' "${n}" > "${STATE}/count"
printf '%s\\0' "$@" > "${STATE}/call-$(printf '%03d' "${n}")"
# A call made with --include gets what the real gh prints first: the
# status line and headers, CRLF-terminated, then a blank line. A call
# named in ${STATE}/refuse is refused the way the forge refused #633.
headers() {
  [[ " $* " == *" --include "* ]] || return 0
  printf 'HTTP/2.0 %s\r\nX-Github-Request-Id: STUB:633\r\n' "${status:-200 OK}"
  printf 'X-Accepted-Github-Permissions: contents=write\r\n\r\n'
}
refused() {
  [[ -f ${STATE}/refuse ]] && grep -qxF "$1" "${STATE}/refuse" || return 1
  status="403 Forbidden" headers "${@:2}"
  echo '{"message":"Resource not accessible by integration","status":"403"}'
  echo "gh: Resource not accessible by integration (HTTP 403)" >&2
  exit 1
}
queued() {
  [[ -f ${STATE}/queued ]] && grep -qxF "$1" "${STATE}/queued" || return 1
  status="422 Unprocessable Entity" headers "${@:2}"
  printf '%s' '{"message":"A pull request for this branch has been added to'
  printf '%s' ' a merge queue. Branches that are queued for merging cannot be'
  printf '%s' ' updated. To modify this branch, dequeue the associated'
  printf '%s\n' ' pull request.","status":"422"}'
  printf '%s' "gh: A pull request for this branch has been added" >&2
  printf '%s\n' " to a merge queue. (HTTP 422)" >&2
  exit 1
}
# A call listed in ${STATE}/unprocessable gets a 422 of another cause.
unprocessable() {
  [[ -f ${STATE}/unprocessable ]] && grep -qxF "$1" "${STATE}/unprocessable" || return 1
  status="422 Unprocessable Entity" headers "${@:2}"
  echo '{"message":"Reference update failed","status":"422"}'
  echo "gh: Reference update failed (HTTP 422)" >&2
  exit 1
}
if [[ ${1:-} == api && ${2:-} == graphql ]]; then
  # The dequeue (#1504): accepted, it takes the branch out of the queue
  # so the next move succeeds, and a call listed in
  # ${STATE}/refuse-after-dequeue is refused from then on.
  # ${STATE}/dequeue says how the forge answers otherwise, each refusal
  # carrying one mark of a permission refusal: "forbidden" as GraphQL
  # types it (HTTP 200, errors[].type FORBIDDEN), "403" as a status,
  # "inaccessible" as the integration's message, and "fails" as a 502.
  if [[ "$*" == *dequeuePullRequest* ]]; then
    case "$(cat "${STATE}/dequeue" 2> /dev/null)" in
      forbidden)
        headers "$@"
        echo '{"errors":[{"type":"FORBIDDEN","message":"denied"}]}'
        exit 1
        ;;
      403)
        status="403 Forbidden" headers "$@"
        echo '{"message":"denied"}'
        exit 1
        ;;
      inaccessible)
        headers "$@"
        printf '%s' '{"errors":[{"message":"Resource not accessible'
        printf '%s\n' ' by integration"}]}'
        exit 1
        ;;
      fails)
        status="502 Bad Gateway" headers "$@"
        echo "gh: HTTP 502" >&2
        exit 1
        ;;
    esac
    rm -f "${STATE}/queued"
    if [[ -f ${STATE}/refuse-after-dequeue ]]; then
      mv "${STATE}/refuse-after-dequeue" "${STATE}/refuse"
    fi
    headers "$@"
    echo '{"data":{"dequeuePullRequest":{"mergeQueueEntry":{"id":"MQE_1"}}}}'
    exit 0
  fi
  if [[ "$*" == *defaultBranchRef* ]]; then
    [[ -f ${STATE}/head ]] || { echo "gh: HTTP 502" >&2; exit 1; }
    cat "${STATE}/head"
    exit 0
  fi
  request=$(cat)
  if grep -q createCommitOnBranch <<< "${request}"; then
    printf '%s' "${request}" > "${STATE}/commit-request"
    refused "graphql createCommitOnBranch" "$@"
    headers "$@"
    echo "${OID}"
    exit 0
  fi
fi
if [[ ${1:-} == api ]]; then
  path=$2 method=GET
  args=("$@")
  shift 2
  while [[ $# -gt 0 ]]; do
    if [[ $1 == --method ]]; then method=$2; fi
    shift
  done
  refused "${method} ${path}" "${args[@]}"
  queued "${method} ${path}" "${args[@]}"
  unprocessable "${method} ${path}" "${args[@]}"
  headers "${args[@]}"
  case "${method} ${path}" in
    "GET users/"*) echo 4242 ;;
    "GET repos/"*"/commits/"*)
      if [[ -f ${STATE}/unsigned ]]; then echo false; else echo true; fi
      ;;
    "GET repos/"*"/compare/"*) cat "${STATE}/ahead" 2> /dev/null || echo 2 ;;
    "GET repos/"*"/git/matching-refs/heads/"*)
      [[ ! -f ${STATE}/exists ]] || ! grep -qxF "${path}" "${STATE}/exists" \
        || echo "${GITHUB_SHA}"
      ;;
  esac
  exit 0
fi
if [[ ${1:-} == pr ]]; then
  # A body comes on standard input, and is kept as the call's last word.
  if [[ " $* " == *" --body-file - "* ]]; then
    { cat; printf '\\0'; } >> "${STATE}/call-$(printf '%03d' "${n}")"
  fi
  case "${2:-}" in
    list)
      [[ ! -f ${STATE}/list-fails ]] || { echo "gh: HTTP 502" >&2; exit 1; }
      [[ ! -f ${STATE}/open ]] || cat "${STATE}/open"
      ;;
    close)
      [[ ! -f ${STATE}/close-fails ]] || { echo "gh: HTTP 502" >&2; exit 1; }
      ;;
    view)
      [[ ! -f ${STATE}/view-fails ]] || { echo "gh: HTTP 502" >&2; exit 1; }
      cat "${STATE}/view"
      ;;
  esac
  exit 0
fi
echo "gh stub: refusing '$*'" >&2
exit 1
"""


REPO = "monumental-archive/under-test"
PLANNED = "a" * 40
MOVED = "b" * 40
BRANCH = "release/next"
STAGING = "release-staging/next"
TITLE = "chore: release v1.0.0"
OID = "c" * 40
OLD_PLAN = "d" * 40
# Each leg's inputs in the order it reads them, with the refusal of each.
OPEN_INPUTS = {
    "PLAN": "PLAN must be set (the plan document belt prepare-release emitted)",
    "GH_TOKEN": "GH_TOKEN must be set (the release App token, not GITHUB_TOKEN)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "GITHUB_SHA": "GITHUB_SHA must be set",
    "APP_SLUG": "APP_SLUG must be set (the create-github-app-token app-slug output)",
    "EXTRA_FILES": (
        "EXTRA_FILES must be set (the files later steps derived, or blank)"
    ),
}
CLOSE_INPUTS = {
    "RELEASE_BRANCH": "RELEASE_BRANCH must be set (the prepare step branch output)",
    "GH_TOKEN": "GH_TOKEN must be set (the release App token, not GITHUB_TOKEN)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "GITHUB_SHA": "GITHUB_SHA must be set",
}

# One forge call: the argv `gh` was given.
Call = tuple[str, ...]


def head_read(ref: str) -> Call:
    """Read the commit a branch is at.

    Returns:
        The call.

    """
    return (
        "api",
        f"repos/{REPO}/git/matching-refs/heads/{ref}",
        "--jq",
        f'.[] | select(.ref == "refs/heads/{ref}") | .object.sha',
        "--include",
    )


def create(ref: str, sha: str) -> Call:
    """Create a branch at a commit.

    Returns:
        The call.

    """
    return (
        "api",
        f"repos/{REPO}/git/refs",
        "--method",
        "POST",
        "-f",
        f"ref=refs/heads/{ref}",
        "-f",
        f"sha={sha}",
        "--include",
    )


def move(ref: str, sha: str) -> Call:
    """Move a branch to a commit, by force.

    Returns:
        The call.

    """
    return (
        "api",
        f"repos/{REPO}/git/refs/heads/{ref}",
        "--method",
        "PATCH",
        "-f",
        f"sha={sha}",
        "-F",
        "force=true",
        "--include",
    )


def edit(number: str) -> Call:
    """Update an open Release PR's title and body.

    Returns:
        The call.

    """
    return ("pr", "edit", number, "--title", TITLE, "--body-file", "-", BODY)


def close(number: str) -> Call:
    """Close a stale Release PR, saying why.

    Returns:
        The call.

    """
    why = f"main holds nothing to release at {PLANNED}"
    return (
        "pr",
        "close",
        number,
        "--repo",
        REPO,
        "--comment",
        f"{why}; closed by the release workflow",
    )


# The Release PR's body for 1.0.0 planned from PLANNED, as body() words it.
BODY = f"""\
Merging this PR is the commitment point: it tags `v1.0.0` and cuts a
draft GitHub release, which triggers this repository's publish workflow to
build, prove, sign and attach the release artifacts.

Nothing is published until this is merged, and nothing outside this path
publishes at all.

- Version bumped to `1.0.0` across the workspace and its internal
  dependency constraints
- `CHANGELOG.md` regenerated from the conventional commits since the last
  tag

Review the changelog as release notes: this text is what the GitHub release
will carry.

The line below is the default-branch commit this release was planned
from. The squash carries it into the release commit, and the gate refuses
to land that commit anywhere else (lint:release-planned).

Planned-At: {PLANNED}"""
HEAD: Call = (
    "api",
    "graphql",
    "-f",
    (
        'query={ repository(owner: "monumental-archive", name: "under-test")'
        " { defaultBranchRef { target { oid } } } }"
    ),
    "--jq",
    ".data.repository.defaultBranchRef.target.oid",
)
DROP: Call = ("api", f"repos/{REPO}/git/refs/heads/{STAGING}", "--method", "DELETE")
LIST: Call = (
    "pr",
    "list",
    "--head",
    BRANCH,
    "--state",
    "open",
    "--json",
    "number",
    "--jq",
    ".[0].number // empty",
)
PROCEEDED: tuple[Call, ...] = (
    HEAD,
    head_read(STAGING),
    create(STAGING, PLANNED),
    ("api", "users/org-tag-mint%5Bbot%5D", "--jq", ".id", "--include"),
    (
        "api",
        "graphql",
        "--input",
        "-",
        "--jq",
        ".data.createCommitOnBranch.commit.oid",
        "--include",
    ),
    (
        "api",
        f"repos/{REPO}/commits/{OID}",
        "--jq",
        ".commit.verification.verified",
        "--include",
    ),
    head_read(BRANCH),
    create(BRANCH, OID),
    LIST,
    (
        "pr",
        "create",
        "--head",
        BRANCH,
        "--base",
        "main",
        "--title",
        TITLE,
        "--body-file",
        "-",
        BODY,
    ),
    DROP,
)
VIEW: Call = ("pr", "view", BRANCH, "--json", "number,id,body")
COMPARE: Call = (
    "api",
    f"repos/{REPO}/compare/{OLD_PLAN}...{PLANNED}",
    "--jq",
    ".ahead_by",
    "--include",
)
DEQUEUE: Call = (
    "api",
    "graphql",
    "-f",
    (
        'query=mutation { dequeuePullRequest(input: {id: "PR_kwDOqueued"})'
        " { mergeQueueEntry { id } } }"
    ),
    "--include",
)
CLOSE_LIST: Call = (
    "pr",
    "list",
    "--repo",
    REPO,
    "--head",
    BRANCH,
    "--state",
    "open",
    "--json",
    "number",
    "--jq",
    ".[].number",
)


class ReleaseForge:
    """A fixture directory with the stubbed forge first on PATH."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
    ) -> None:
        """Lay out a fixture with a stub on PATH and no call made."""
        self.monkeypatch = monkeypatch
        self.root = tmp_path
        self.state = self.root / "state"
        self.state.mkdir()
        bindir = self.root / "stubbin"
        store.plant(bindir / "gh", RELEASE_FORGE_STUB)
        self.plan = self.root / "plan.json"
        self.plan.write_text(
            '{"release": true, "version": "1.0.0",'
            ' "commit": {"subject": "chore: release v1.0.0",'
            ' "additions": [], "deletions": []},'
            ' "branch": {"name": "release/next",'
            ' "staging": "release-staging/next"}}'
        )
        self.inputs = {
            "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
            "STATE": str(self.state),
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_SHA": PLANNED,
            "OID": OID,
            "PLAN": str(self.plan),
            "APP_SLUG": "org-tag-mint",
            # As the step sets it when no step derived a file.
            "EXTRA_FILES": " ",
            "RELEASE_BRANCH": BRANCH,
            "ORG_FINDINGS": "",
        }
        monkeypatch.chdir(self.root)
        monkeypatch.setattr(sys, "argv", [COMMAND])

    def forge(self, head: str | None) -> None:
        """Set the default branch head the forge reports; None fails the read."""
        marker = self.state / "head"
        if head is None:
            marker.unlink(missing_ok=True)
        else:
            marker.write_text(head + "\n")

    def calls(self) -> list[Call]:
        """Read back the forge calls the run made, in order.

        Returns:
            Each call's argv, then the body it was given on standard
            input; empty when it made none.

        """
        return [
            tuple(call.read_text().split("\0")[:-1])
            for call in sorted(self.state.glob("call-*"))
        ]

    def run(
        self, leg: str, capfd: pytest.CaptureFixture[str], *unset: str, **env: str
    ) -> tuple[int, str, str]:
        """Run one leg for a push of PLANNED, with `unset` inputs left out.

        Returns:
            The status, and what it printed to stdout and stderr.

        """
        for call in [*self.state.glob("call-*"), self.state / "count"]:
            call.unlink(missing_ok=True)
        capfd.readouterr()
        for name, value in (self.inputs | env).items():
            if name in unset:
                self.monkeypatch.delenv(name, raising=False)
            else:
                self.monkeypatch.setenv(name, value)
        status = launcher.ended(lambda: release_pr.main([leg]))
        out, err = capfd.readouterr()
        return status, out, err

    def exist(self, *refs: str) -> None:
        """Make branches exist, so the run moves them rather than creating them."""
        (self.state / "exists").write_text(
            "".join(f"repos/{REPO}/git/matching-refs/heads/{ref}\n" for ref in refs)
        )

    def queue_release_pr(
        self, body: str = f"Notes.\n\nPlanned-At: {OLD_PLAN}\n"
    ) -> list[Call]:
        """Queue the open Release PR #77, its body `body`.

        Returns:
            The calls a run makes up to and including the move the
            queue refuses.

        """
        self.exist(BRANCH)
        refused = f"PATCH repos/{REPO}/git/refs/heads/{BRANCH}"
        (self.state / "queued").write_text(refused + "\n")
        (self.state / "open").write_text("77\n")
        view: dict[str, object] = {"number": 77, "id": "PR_kwDOqueued", "body": body}
        (self.state / "view").write_text(json.dumps(view))
        return [*PROCEEDED[:7], move(BRANCH, OID)]


@pytest.fixture
def forge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> ReleaseForge:
    """Give each row its own ReleaseForge.

    Returns:
        The row's ReleaseForge.

    """
    return ReleaseForge(tmp_path, monkeypatch, store)


# Each leg is plumbing, and refuses to plumb blind.
@pytest.mark.parametrize(
    ("leg", "inputs", "first"),
    [
        *(("open", OPEN_INPUTS, name) for name in OPEN_INPUTS),
        *(("close", CLOSE_INPUTS, name) for name in CLOSE_INPUTS),
    ],
)
def test_the_first_input_not_set_is_the_one_named(
    forge: ReleaseForge,
    capfd: pytest.CaptureFixture[str],
    leg: str,
    inputs: dict[str, str],
    first: str,
) -> None:
    """An input and every later one unset: it is named, before any call."""
    forge.forge(PLANNED)
    names = list(inputs)
    status, out, err = forge.run(leg, capfd, *names[names.index(first) :])
    assert (status, out, err) == (1, "", f"{COMMAND}: {inputs[first]}\n")
    assert forge.calls() == []


def test_extra_files_stated_empty_adds_no_file(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A release no later step derived a file for: the plan's files alone."""
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd, EXTRA_FILES="")
    assert status == 0, err
    sent = commit_input(forge.state / "commit-request")
    assert sent["fileChanges"] == {"additions": [], "deletions": []}


@pytest.mark.parametrize("field", ["version", "title", "branch", "staging"])
def test_a_plan_that_states_no_field_is_refused_by_field(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], field: str
) -> None:
    """The branch, staging ref, version and subject are all the plan's.

    A plan missing any of them is not a plan this command may
    improvise around: it names the field and stops, before any call.
    """
    plan = decoded.as_object(decoded.load_json(forge.plan.read_bytes()), "plan")
    where = {
        "version": plan,
        "title": decoded.as_object(plan["commit"], "commit"),
        "branch": decoded.as_object(plan["branch"], "branch"),
        "staging": decoded.as_object(plan["branch"], "branch"),
    }[field]
    key = {"title": "subject", "branch": "name"}.get(field, field)
    del where[key]
    forge.plan.write_text(json.dumps(plan))
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out, err) == (1, "", f"{COMMAND}: the plan states no {field}\n")
    assert forge.calls() == []


@pytest.mark.parametrize(
    ("plan", "refused"),
    [
        ("[]", "the plan is not an object"),
        ('{"version": 1}', "the plan's version is not a string"),
        ('{"branch": "release/next"}', "the plan's branch is not an object"),
        ('{"branch": {"name": 1}}', "the plan's branch's name is not a string"),
        ('{"branch": {"staging": 1}}', "the plan's branch's staging is not a string"),
        ('{"commit": {"subject": 1}}', "the plan's commit's subject is not a string"),
    ],
)
def test_a_plan_field_that_does_not_decode_is_refused_by_name(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], plan: str, refused: str
) -> None:
    """A field of the wrong type is named, never read as one left out (#1676)."""
    forge.plan.write_text(plan)
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out, err) == (1, "", f"{COMMAND}: {refused}\n")
    assert forge.calls() == []


def test_a_plan_that_does_not_decode_is_red_on_its_file(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The plan is the finding's subject, by its path (#3116)."""
    forge.plan.write_text('{"a": ')
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out, err) == (
        1,
        "",
        f"{COMMAND}: {forge.plan}: Expecting value: line 1 column 7 (char 6)\n",
    )
    assert forge.calls() == []


@pytest.mark.parametrize(
    ("paths", "refused"),
    [
        ("gone.sql", "the plan's commit's deletions is not a list"),
        ([1], "a path in the plan's commit's deletions is not a string"),
    ],
)
def test_a_planned_path_that_does_not_decode_is_refused_by_name(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], paths: object, refused: str
) -> None:
    """The commit's paths are strings; anything else is named, and no commit."""
    plan = decoded.as_object(decoded.load_json(forge.plan.read_bytes()), "plan")
    commit = decoded.as_object(plan["commit"], "commit")
    commit["deletions"] = paths
    forge.plan.write_text(json.dumps(plan))
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out, err) == (1, "", f"{COMMAND}: {refused}\n")
    assert [*PROCEEDED[:4], DROP] == forge.calls()


def test_head_at_the_planned_commit_proceeds_as_today(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The branch has not moved: the PR is opened exactly as before."""
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert out == (
        f"committed {OID} to release/next, signature verified\n"
        "opened the release PR for v1.0.0\n"
    )
    assert list(PROCEEDED) == forge.calls()


def test_a_refused_call_names_itself_and_what_the_forge_said(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 403 says which call was refused and carries the headers (#633).

    Four runs died on the forge's one-line refusal with nothing to
    say which of the script's calls it answered. Each row refuses
    one call and asserts the run still fails, names that call, and
    stops exactly there.
    """
    rows = (
        (
            f"POST repos/{REPO}/git/refs",
            "create release-staging/next at " + PLANNED,
            list(PROCEEDED[:3]),
        ),
        (
            "GET users/org-tag-mint%5Bbot%5D",
            "read the bot user of org-tag-mint",
            [*PROCEEDED[:4], DROP],
        ),
        (
            "graphql createCommitOnBranch",
            "create the release commit on release-staging/next",
            [*PROCEEDED[:5], DROP],
        ),
        (
            f"GET repos/{REPO}/commits/{OID}",
            "read back the release commit " + OID,
            [*PROCEEDED[:6], DROP],
        ),
    )
    for refuse, what, calls in rows:
        (forge.state / "refuse").write_text(refuse + "\n")
        forge.forge(PLANNED)
        status, out, err = forge.run("open", capfd)
        assert status == 1, out
        assert (
            "gh: Resource not accessible by integration (HTTP 403)\n"
            f"{COMMAND}: could not {what}\n"
            "  HTTP/2.0 403 Forbidden\n"
            "  X-Github-Request-Id: STUB:633\n"
            "  X-Accepted-Github-Permissions: contents=write\n"
        ) == err
        assert not out
        assert calls == forge.calls()


def test_a_commit_the_api_does_not_return_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """An answer with no commit is a failure by name; staging goes."""
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd, OID="")
    assert (status, out) == (1, "")
    assert err == f"{COMMAND}: the API returned no commit\n"
    assert [*PROCEEDED[:5], DROP] == forge.calls()


def test_an_unsigned_commit_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """GitHub's signature is proved, not assumed: unsigned is unmergeable."""
    (forge.state / "unsigned").write_text("")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert err == (
        f"{COMMAND}: release commit {OID} is unsigned; the PR would be unmergeable\n"
    )
    assert [*PROCEEDED[:6], DROP] == forge.calls()


def test_the_staging_ref_is_moved_when_it_exists(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A staging ref left by an earlier run is moved, not created again."""
    forge.exist(STAGING)
    (forge.state / "refuse").write_text(
        f"PATCH repos/{REPO}/git/refs/heads/{STAGING}\n"
    )
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert f"{COMMAND}: could not move release-staging/next to {PLANNED}\n" in err
    assert [*PROCEEDED[:2], move(STAGING, PLANNED)] == forge.calls()


def test_a_release_branch_the_forge_will_not_create_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The release branch's create is named by the commit it was for."""
    forge.exist(STAGING)
    (forge.state / "refuse").write_text(f"POST repos/{REPO}/git/refs\n")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert f"{COMMAND}: could not create release/next at {OID}\n" in err
    assert [
        HEAD,
        head_read(STAGING),
        move(STAGING, PLANNED),
        *PROCEEDED[3:8],
        DROP,
    ] == forge.calls()


@pytest.mark.parametrize(
    ("branch", "calls"),
    [
        pytest.param(STAGING, PROCEEDED[:2], id="staging"),
        pytest.param(
            BRANCH,
            (HEAD, head_read(STAGING), move(STAGING, PLANNED), *PROCEEDED[3:7], DROP),
            id="release",
        ),
    ],
)
def test_a_branch_read_that_fails_is_never_read_as_absent(
    forge: ReleaseForge,
    capfd: pytest.CaptureFixture[str],
    branch: str,
    calls: tuple[Call, ...],
) -> None:
    """The read that failed is the one named, and no branch is made (#3338)."""
    forge.exist(STAGING)
    (forge.state / "refuse").write_text(
        f"GET repos/{REPO}/git/matching-refs/heads/{branch}\n"
    )
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert (
        "gh: Resource not accessible by integration (HTTP 403)\n"
        f"{COMMAND}: could not read the head of {branch}\n"
        "  HTTP/2.0 403 Forbidden\n"
        "  X-Github-Request-Id: STUB:633\n"
        "  X-Accepted-Github-Permissions: contents=write\n"
    ) == err
    assert list(calls) == forge.calls()


def test_the_sign_off_names_the_app_bot_without_the_user_endpoint(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The release commit signs off as the App's bot user (#58).

    An installation token has no user context, so `gh api user`
    answers 403 and the Release PR was never opened. The identity
    comes from APP_SLUG and the public users endpoint instead, and
    `lint:dco` matches it against the commit author verbatim.
    """
    forge.forge(PLANNED)
    _, _, err = forge.run("open", capfd)
    request = forge.state / "commit-request"
    assert request.exists(), "no release commit was requested:\n" + err
    sent = commit_input(request)
    message = decoded.as_object(sent["message"], "message")
    assert message == {
        "headline": "chore: release v1.0.0",
        "body": (
            "Signed-off-by: org-tag-mint[bot]"
            " <4242+org-tag-mint[bot]@users.noreply.github.com>"
        ),
    }
    assert sent["expectedHeadOid"] == PLANNED
    assert sent["branch"] == {
        "repositoryNameWithOwner": REPO,
        "branchName": "release-staging/next",
    }


def test_the_old_half_of_a_rename_rides_the_commit_as_a_deletion(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A planned path absent from disk is deleted, not read (#101).

    The bump renames an upgrade script, and the plan names both
    halves. The release lab's first run of the rename (run
    31408916140) died with FileNotFoundError reading the old path
    as an addition. The plan's own deletions ride first, and an extra
    file a later step derived rides once, after the plan's.
    """
    old = "sql/demo--1.0.0--next.sql"
    new = "sql/demo--1.0.0--1.1.0.sql"
    plan = decoded.as_object(decoded.load_json(forge.plan.read_bytes()), "plan")
    commit = decoded.as_object(plan["commit"], "commit")
    commit["additions"] = [old, new]
    commit["deletions"] = ["gone.sql"]
    forge.plan.write_text(json.dumps(plan))
    (forge.root / "sql").mkdir()
    (forge.root / new).write_text("-- upgrade\n")
    (forge.root / "floor.toml").write_text("floor\n")
    forge.forge(PLANNED)
    _, _, err = forge.run("open", capfd, EXTRA_FILES=f"{new} floor.toml floor.toml")
    request = forge.state / "commit-request"
    assert request.exists(), "no release commit was requested:\n" + err
    changes = decoded.as_object(commit_input(request)["fileChanges"], "fileChanges")
    assert changes == {
        "additions": [
            {"path": new, "contents": "LS0gdXBncmFkZQo="},
            {"path": "floor.toml", "contents": "Zmxvb3IK"},
        ],
        "deletions": [{"path": "gone.sql"}, {"path": old}],
    }


def test_head_moved_writes_nothing_and_says_why(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The measured race: the branch moved while the run was planning."""
    forge.forge(MOVED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert (
        f"main moved to {MOVED} while this run was planning;"
        " the run for that commit maintains the Release PR\n"
    ) == out
    assert forge.calls() == [HEAD]


def test_the_body_says_where_the_release_was_planned(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The PR body ends in `Planned-At: <planned commit>` (#1472).

    The squash takes the body, so the release commit carries the
    commit it was planned from, and lint:release-planned reads it.
    """
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert status == 0, err
    body = forge.calls()[-2][-1]
    assert f"Planned-At: {PLANNED}" == body.splitlines()[-1]
    assert body.count("Planned-At:") == 1
    assert body.startswith(
        "Merging this PR is the commitment point: it tags `v1.0.0` and cuts a\n"
    )


def test_a_release_after_a_burn_opens_on_the_warning(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """#1948: merged before the burn's cause is fixed, it burns the same way."""
    plan = decoded.as_object(decoded.load_json(forge.plan.read_bytes()), "the plan")
    plan |= {"base": "0.9.0", "tag": "v1.0.0", "bump": {"unpublished_base": True}}
    forge.plan.write_text(json.dumps(plan))
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert status == 0, err
    assert forge.calls()[-2][-1] == (
        "`v0.9.0` burned and never published. Merge this once the cause of\n"
        "that burn is fixed: merged before then, `v1.0.0` burns the same way.\n"
        f"\n{BODY}"
    )


@pytest.mark.parametrize("key", ["base", "tag"])
def test_a_burned_base_the_plan_misstates_is_refused_by_name(key: str) -> None:
    """The warning names both, so each is read as the plan's own text."""
    plan: dict[str, object] = {
        "base": "0.9.0",
        "tag": "v1.0.0",
        "bump": {"unpublished_base": True},
    }
    with pytest.raises(findings.RefusedError) as refused:
        release_pr.unpublished_base(plan | {key: 1})
    assert str(refused.value) == f"the plan's {key} is not a string"


def test_a_release_after_a_published_base_opens_as_ever(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A plan that states its bump and no unpublished base warns of nothing."""
    plan = decoded.as_object(decoded.load_json(forge.plan.read_bytes()), "the plan")
    plan |= {"base": "0.9.0", "tag": "v1.0.0", "bump": {"applied": "minor"}}
    forge.plan.write_text(json.dumps(plan))
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert status == 0, err
    assert forge.calls()[-2][-1] == BODY


def test_an_open_release_pr_is_updated_not_opened_again(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """One Release PR: an open one is edited in place, branch moved."""
    forge.exist(BRANCH)
    (forge.state / "open").write_text("76\n")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert out == (
        f"committed {OID} to release/next, signature verified\nupdated PR #76\n"
    )
    assert [
        *PROCEEDED[:7],
        move(BRANCH, OID),
        LIST,
        edit("76"),
        DROP,
    ] == forge.calls()


@pytest.mark.parametrize(("ahead", "landed"), [("3", "3 commits"), ("1", "1 commit")])
def test_a_queued_release_pr_is_dequeued_and_regenerated(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], ahead: str, landed: str
) -> None:
    """The 422 for a queued branch: dequeue, move, say so (#1504).

    Measured on the canon: Release PR #1476 was queued and removed four
    times in an hour, planned at a commit main had passed, because the
    run that met this 422 exited without moving it and no later push
    came. The 422 is handled: no finding, and 0 as production ends it
    (#2690).
    """
    before = forge.queue_release_pr()
    (forge.state / "ahead").write_text(ahead + "\n")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert f"{COMMAND}:" not in err
    said = (
        f"taken out of the merge queue: {landed} landed after this release"
        f" was planned; regenerated at {PLANNED}; queue it again"
    )
    assert out == (
        f"committed {OID} to release/next, signature verified\n"
        f"updated PR #77\n#77 {said}\n"
    )
    assert [
        *before,
        VIEW,
        COMPARE,
        DEQUEUE,
        head_read(BRANCH),
        move(BRANCH, OID),
        LIST,
        edit("77"),
        ("pr", "comment", "77", "--body-file", "-", said),
        DROP,
    ] == forge.calls()


@pytest.mark.parametrize("existing", ["", "77"], ids=["create", "edit"])
def test_a_nul_in_a_title_or_a_body_reaches_the_forge_as_its_mark(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], existing: str
) -> None:
    """No argument holds one: it ended the run in a traceback (#3649)."""
    plan = decoded.as_object(decoded.json_file(forge.plan), "the plan")
    commit = {"subject": "chore: release \0", "additions": []}
    forge.plan.write_text(json.dumps({**plan, "version": "1\0", "commit": commit}))
    (forge.state / "open").write_text(existing)
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert (status, err) == (0, "")
    written = forge.calls()[-2]
    assert written[written.index("--title") + 1] == "chore: release \ufffd"
    assert "it tags `v1\ufffd` and cuts" in written[-1]


def test_a_nul_in_a_comment_reaches_the_forge_as_its_mark(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The count the forge gave is in the comment, whatever it holds (#3649)."""
    forge.queue_release_pr()
    (forge.state / "ahead").write_text("3\0")
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert status == 0, err
    comment = forge.calls()[-2]
    assert comment[:5] == ("pr", "comment", "77", "--body-file", "-")
    assert "queue: 3\ufffd commits landed" in comment[-1]


def test_a_queued_pr_planned_nowhere_is_dequeued_without_a_count(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A body with no Planned-At line: no compare, and no count said."""
    before = forge.queue_release_pr(body="Notes.")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert f"{COMMAND}:" not in err
    assert out.endswith(
        "#77 taken out of the merge queue: commits landed after this release"
        f" was planned; regenerated at {PLANNED}; queue it again\n"
    )
    calls = [*before, VIEW, DEQUEUE, head_read(BRANCH), move(BRANCH, OID)]
    assert calls == forge.calls()[: len(calls)]


@pytest.mark.parametrize("answer", ["forbidden", "403", "inaccessible"])
@pytest.mark.parametrize(
    "queued",
    [
        pytest.param(
            (f"Planned-At: {OLD_PLAN}", OLD_PLAN, [VIEW, COMPARE, DEQUEUE]),
            id="planned",
        ),
        pytest.param(("Notes.", "an older commit", [VIEW, DEQUEUE]), id="unplanned"),
    ],
)
def test_a_refused_dequeue_takes_the_permitted_response(
    forge: ReleaseForge,
    capfd: pytest.CaptureFixture[str],
    answer: str,
    queued: tuple[str, str, list[Call]],
) -> None:
    """The forge refusing the App the dequeue: exit 0, by name (#1504).

    Each answer carries one mark of a refusal for want of permission,
    and each is enough. The pull request's body says where it stays
    planned, as far as it says. Handled: the printed line says why, no
    finding is written, and production ends it 0 (#2690).
    """
    body, planned, calls = queued
    before = forge.queue_release_pr(body)
    (forge.state / "dequeue").write_text(answer)
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 0, err
    assert f"{COMMAND}:" not in err
    assert (
        "the forge refused to take #77 out of the merge queue; it stays"
        f" planned at {planned}; the next push to the default branch"
        " regenerates it\n"
    ) == out
    assert [*before, *calls, DROP] == forge.calls()


def test_a_queued_pr_that_cannot_be_read_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The queued pull request unread: a failure by name, nothing moved."""
    forge.queue_release_pr()
    (forge.state / "view-fails").write_text("")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{COMMAND}: could not read the queued pull request for release/next\n"
    )


@pytest.mark.parametrize(
    ("view", "refused"),
    [
        ("[]", "the pull request is not an object"),
        (
            '{"number": "77", "id": "PR_kwDOqueued", "body": ""}',
            "the pull request's number is not an integer",
        ),
        (
            '{"number": 77, "id": 77, "body": ""}',
            "the pull request's id is not a string",
        ),
        (
            '{"number": 77, "id": "PR_kwDOqueued"}',
            "the pull request's body is not a string",
        ),
    ],
)
def test_a_queued_pr_that_does_not_decode_is_refused_by_name(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], view: str, refused: str
) -> None:
    """The pull request gh describes is read by name, never guessed at."""
    before = forge.queue_release_pr()
    (forge.state / "view").write_text(view)
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    queued = (
        "gh: A pull request for this branch has been added to a merge queue."
        " (HTTP 422)\n"
    )
    assert (status, out, err) == (1, "", f"{queued}{COMMAND}: {refused}\n")
    assert [*before, VIEW, DROP] == forge.calls()


def test_a_compare_that_fails_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The count of commits landed is read or the run fails by name."""
    before = forge.queue_release_pr()
    (forge.state / "refuse").write_text(
        f"GET repos/{REPO}/compare/{OLD_PLAN}...{PLANNED}\n"
    )
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert f"{COMMAND}: could not compare {OLD_PLAN} with {PLANNED}\n" in err
    assert [*before, VIEW, COMPARE, DROP] == forge.calls()


def test_a_dequeue_that_fails_otherwise_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 502 on the dequeue is a failure by name, not a permission."""
    forge.queue_release_pr()
    (forge.state / "dequeue").write_text("fails")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 1, out
    assert not out
    assert (
        f"{COMMAND}: could not take #77 out of the merge queue\n"
        "  HTTP/2.0 502 Bad Gateway\n"
    ) in err


def test_a_move_refused_after_the_dequeue_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Dequeued, the move is made once more, and a refusal of it is red."""
    before = forge.queue_release_pr()
    (forge.state / "refuse-after-dequeue").write_text(
        f"PATCH repos/{REPO}/git/refs/heads/{BRANCH}\n"
    )
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert (
        f"{COMMAND}: could not move release/next to {OID}\n  HTTP/2.0 403 Forbidden\n"
    ) in err
    assert [
        *before,
        VIEW,
        COMPARE,
        DEQUEUE,
        head_read(BRANCH),
        move(BRANCH, OID),
        DROP,
    ] == forge.calls()


def test_any_other_refusal_to_move_the_branch_still_fails(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only the queue's 422 is let through; a 403 on the move is red."""
    forge.exist(BRANCH)
    (forge.state / "refuse").write_text(f"PATCH repos/{REPO}/git/refs/heads/{BRANCH}\n")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 1, out
    assert not out
    assert (
        f"{COMMAND}: could not move release/next to {OID}\n  HTTP/2.0 403 Forbidden\n"
    ) in err


def test_a_422_the_queue_did_not_cause_still_fails(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only a 422 that says the branch is queued is a dequeue's to answer."""
    forge.exist(BRANCH)
    (forge.state / "unprocessable").write_text(
        f"PATCH repos/{REPO}/git/refs/heads/{BRANCH}\n"
    )
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert (status, out) == (1, "")
    assert (
        f"{COMMAND}: could not move release/next to {OID}\n"
        "  HTTP/2.0 422 Unprocessable Entity\n"
    ) in err
    assert [*PROCEEDED[:7], move(BRANCH, OID), DROP] == forge.calls()


def test_a_pr_list_that_fails_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A list gh cannot read stops the run, gh saying why; staging goes."""
    (forge.state / "list-fails").write_text("")
    forge.forge(PLANNED)
    status, out, err = forge.run("open", capfd)
    assert status == 1
    assert out == f"committed {OID} to release/next, signature verified\n"
    assert err == f"gh: HTTP 502\n{COMMAND}: gh pr list exited 1\n"
    assert [*PROCEEDED[:9], DROP] == forge.calls()


@pytest.mark.parametrize(
    "head",
    [
        pytest.param(head, id=label)
        for label, head in [("refused", None), ("null", "null"), ("empty", "")]
    ],
)
@pytest.mark.parametrize("leg", ["open", "close"])
def test_a_head_read_that_fails_is_never_read_as_unchanged(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str], head: str | None, leg: str
) -> None:
    """No answer, or an answer that is not a commit, fails by name."""
    forge.forge(head)
    (forge.state / "open").write_text("247\n")
    status, out, err = forge.run(leg, capfd)
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{COMMAND}: could not read the default branch head of {REPO}\n"
    )
    assert forge.calls() == [HEAD]


# The close leg: nothing to release means no Release PR (#1260). The
# second half of the edtf measurement: the later run that found nothing
# to release left the stale v1.3.4 PR standing.
def test_an_open_release_pr_is_closed_with_the_comment(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each stale PR is closed, once, saying why."""
    forge.forge(PLANNED)
    (forge.state / "open").write_text("245\n248\n")
    status, out, err = forge.run("close", capfd)
    assert status == 0, err
    assert forge.calls() == [HEAD, CLOSE_LIST, close("245"), close("248")]
    why = f"main holds nothing to release at {PLANNED}"
    assert out == f"closed PR #245: {why}\nclosed PR #248: {why}\n"


def test_no_open_release_pr_writes_nothing(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The quiet case says so and makes no write."""
    forge.forge(PLANNED)
    status, out, err = forge.run("close", capfd)
    assert status == 0, err
    assert f"no open Release PR on {BRANCH}; nothing to close\n" == out
    assert forge.calls() == [HEAD, CLOSE_LIST]


def test_head_moved_closes_nothing(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A stale run must not close a PR a newer run just opened."""
    forge.forge(MOVED)
    (forge.state / "open").write_text("246\n")
    status, out, err = forge.run("close", capfd)
    assert status == 0, err
    assert (
        f"main moved to {MOVED} while this run was planning;"
        " the run for that commit maintains the Release PR\n"
    ) == out
    assert forge.calls() == [HEAD]


def test_a_list_that_fails_is_never_read_as_none_open(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unread list would leave the stale PR looking like the quiet case."""
    forge.forge(PLANNED)
    (forge.state / "list-fails").write_text("")
    status, out, err = forge.run("close", capfd)
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{COMMAND}: could not list the open pull requests on {BRANCH}\n"
    )
    assert forge.calls() == [HEAD, CLOSE_LIST]


def test_a_list_that_is_no_text_is_never_read_as_none_open(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8 name no pull request (#3649)."""
    forge.forge(PLANNED)
    (forge.state / "open").write_bytes(b"245\n\xff\n")
    status, out, err = forge.run("close", capfd)
    assert (status, out) == (1, "")
    assert err == (
        f"{COMMAND}: could not list the open pull requests on {BRANCH}\n"
        "  gh's answer is not UTF-8: byte 4 cannot be decoded\n"
    )
    assert forge.calls() == [HEAD, CLOSE_LIST]


def test_a_pr_list_that_is_no_text_is_red(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The open leg names the command it could not read (#3649)."""
    (forge.state / "open").write_bytes(b"\xff\n")
    forge.forge(PLANNED)
    status, _, err = forge.run("open", capfd)
    assert status == 1
    assert err == (
        f"{COMMAND}: could not read what gh pr list printed\n"
        "  gh's answer is not UTF-8: byte 0 cannot be decoded\n"
    )


@pytest.mark.parametrize(
    ("path", "words"),
    [
        ("sql", "the release commit cannot carry sql: Is a directory"),
        ("a\0b", "a path of the release commit is not a path"),
    ],
)
def test_a_path_the_commit_cannot_carry_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, words: str
) -> None:
    """A directory and a name no file has are each named, not a traceback (#3649)."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sql").mkdir()
    with pytest.raises(findings.RefusedError) as refused:
        release_pr.changes({"commit": {"additions": [path]}}, "")
    assert str(refused.value) == words


def test_a_close_that_fails_stops_the_run(
    forge: ReleaseForge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A close gh cannot make is red, gh saying why, then its refusal."""
    forge.forge(PLANNED)
    (forge.state / "open").write_text("245\n248\n")
    (forge.state / "close-fails").write_text("")
    status, out, err = forge.run("close", capfd)
    said = f"gh: HTTP 502\n{COMMAND}: gh pr close exited 1\n"
    assert (status, out, err) == (1, "", said)
    assert forge.calls() == [HEAD, CLOSE_LIST, close("245")]


def test_a_leg_must_be_named(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no leg there is nothing to do: a usage error, not the close leg."""
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        release_pr.main([])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr() == (
        "",
        (
            "usage: belt release-pr [-h] {open,close} ...\n"
            "belt release-pr: error: the following arguments are required: leg\n"
        ),
    )
