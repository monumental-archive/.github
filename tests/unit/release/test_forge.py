"""The forge calls the release path makes, in process (#633, #1897).

WHAT RUNS. `belt.release.forge`'s functions, called in this process,
with a stub `gh` (and, for a release event, a stub `git`) first on
PATH. Each stub records its argv, and its stdin where the call sends
one with `--input -`, then answers the next answer the row planted, in
call order: the bytes it prints and the status it exits with.

THE ANSWERS ARE GH'S SHAPE: a call made with `--include` is answered
with the status line and headers, CRLF-terminated, a blank line, then
the body `--jq` filtered, as `gh api --include` prints them.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from belt.release import forge

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

COMMAND = "release-pr"
REPO = "org/repo"
LISTING = f"repos/{REPO}/releases"
OID = "a" * 40
MOVED = "b" * 40
QUERY = (
    'query={ repository(owner: "org", name: "repo")'
    " { defaultBranchRef { target { oid } } } }"
)
HEAD_READ = [
    "gh",
    "api",
    "graphql",
    "-f",
    QUERY,
    "--jq",
    ".data.repository.defaultBranchRef.target.oid",
]
HEAD_OF_NEXT = [
    "gh",
    "api",
    f"repos/{REPO}/git/matching-refs/heads/next",
    "--jq",
    '.[] | select(.ref == "refs/heads/next") | .object.sha',
    "--include",
]
HEADERS = "HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n"
REFUSAL = (
    "HTTP/2.0 403 Forbidden\r\n"
    "Content-Type: application/json\r\n"
    "X-Github-Request-Id: STUB:633\r\n"
    "X-Accepted-Github-Permissions: contents=write\r\n"
    "\r\n"
    '{"message":"Resource not accessible by integration","status":"403"}\n'
)

STUB = """#!/usr/bin/env bash
n=$(($(cat "${STUB}/count") + 1))
echo "${n}" > "${STUB}/count"
printf '%s\\0' "$(basename "$0")" "$@" > "${STUB}/${n}.argv"
if [[ " $* " == *" --input - "* ]]; then cat > "${STUB}/${n}.stdin"; fi
if [[ -f ${STUB}/${n}.out ]]; then cat "${STUB}/${n}.out"; fi
if [[ -f ${STUB}/${n}.err ]]; then cat "${STUB}/${n}.err" >&2; fi
exit "$(cat "${STUB}/${n}.status")"
"""


@dataclass
class Call:
    """One call a stub saw: its argv, the tool's name first, and its stdin."""

    argv: list[str]
    stdin: bytes | None


@dataclass
class Forge:
    """The stub tools' state: the answers planted, the calls made."""

    root: Path
    planted: int = 0

    def answer(self, out: str = "", status: int = 0, err: str = "") -> None:
        """Plant the next call's answer, and what it says on standard error."""
        self.planted += 1
        (self.root / f"{self.planted}.err").write_text(err)
        (self.root / f"{self.planted}.out").write_bytes(out.encode())
        (self.root / f"{self.planted}.status").write_text(f"{status}\n")

    def calls(self) -> list[Call]:
        """Read the calls the stubs saw, in order.

        Returns:
            Each call's argv and stdin.

        """
        made = int((self.root / "count").read_text())
        seen = []
        for n in range(1, made + 1):
            argv = (self.root / f"{n}.argv").read_bytes().decode().split("\0")[:-1]
            stdin = self.root / f"{n}.stdin"
            seen.append(Call(argv, stdin.read_bytes() if stdin.exists() else None))
        return seen


@pytest.fixture
def stub(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store
) -> Forge:
    """Put the stub `gh` and `git` first on PATH, named as a run outside mise.

    Returns:
        The stubs' state, with no answer planted.

    """
    bin_dir, state = tmp_path / "bin", tmp_path / "state"
    state.mkdir()
    (state / "count").write_text("0\n")
    for name in ("gh", "git"):
        store.plant(bin_dir / name, STUB)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB", str(state))
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")
    return Forge(state)


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("oid\n\n", "oid"),
        ("oid \n", "oid "),
        ("oidX\n", "oidX"),
        ("\nHEAD\n", "\nHEAD"),
        ("", ""),
    ],
)
def test_output_drops_only_trailing_newlines(text: str, read: str) -> None:
    """As `$(...)` reads: every trailing newline goes, and nothing else."""
    assert forge.output(text) == read


def test_a_listing_is_read_whole_every_page(stub: Forge) -> None:
    """One paginated, slurped call; every page's objects, in order."""
    stub.answer('[[{"a": 1}], [{"b": 2}, {"c": 3}]]')
    assert forge.listed(LISTING) == [{"a": 1}, {"b": 2}, {"c": 3}]
    assert [c.argv for c in stub.calls()] == [
        ["gh", "api", LISTING, "--paginate", "--slurp"]
    ]


@pytest.mark.parametrize(
    ("status", "out", "cause"),
    [
        pytest.param(
            1,
            "",
            f"gh api {LISTING} --paginate --slurp exited 1",
            id="the call failed",
        ),
        pytest.param(0, "{}", f"{LISTING} is not a list", id="not a list"),
        pytest.param(0, "[1]", f"{LISTING} is not a list", id="a page not a list"),
        pytest.param(0, "[[1]]", f"{LISTING} is not an object", id="an item"),
    ],
)
def test_an_unreadable_listing_is_blind_naming_it(
    stub: Forge, status: int, out: str, cause: str
) -> None:
    """A reader's refusal names the endpoint in its own words."""
    stub.answer(out, status=status)
    with pytest.raises(findings.RefusedError) as blind:
        forge.listed(LISTING)
    assert (str(blind.value), blind.value.status) == (cause, 1)


def test_gh_returns_the_status_and_output_unraised(stub: Forge) -> None:
    """A failing `gh` is a status to read, not an exception."""
    stub.answer("listed\n", status=4)
    done = forge.gh("pr", "list", "--head", "x")
    assert (done.returncode, done.stdout) == (4, b"listed\n")
    assert [c.argv for c in stub.calls()] == [["gh", "pr", "list", "--head", "x"]]


@pytest.mark.parametrize(
    ("answer", "body"),
    [
        (f"{HEADERS}first\nsecond\n\n", "first\nsecond"),
        (f"{HEADERS}\n", ""),
        ("HTTP/2.0 204 No Content\r\n\r\n", ""),
        ("", ""),
    ],
    ids=["body", "blank-body", "no-content", "nothing"],
)
def test_api_returns_the_body_after_the_headers(
    answer: str, body: str, stub: Forge
) -> None:
    """The headers and the blank line go; the body reads as `$(...)` would."""
    stub.answer(answer)
    assert forge.api("read x", "repos/org/repo/x", "--jq", ".x") == body
    assert stub.calls() == [
        Call(["gh", "api", "repos/org/repo/x", "--jq", ".x", "--include"], None)
    ]


def test_a_refused_call_is_named_with_what_the_forge_said(
    capfd: pytest.CaptureFixture[str], stub: Forge
) -> None:
    """The finding names the call and quotes the status and request lines."""
    stub.answer(REFUSAL, status=1)
    with pytest.raises(forge.RefusedError) as refused:
        forge.api("read x", "repos/org/repo/x")
    refused.value.write()
    assert (str(refused.value), refused.value.answer) == (
        "could not read x",
        REFUSAL.replace("\r\n", "\n"),
    )
    assert refused.value.says(r"^HTTP/[0-9.]+ 403")
    assert not refused.value.says("queued for merging")
    assert capfd.readouterr() == (
        "",
        (
            f"{COMMAND}: could not read x\n"
            "  HTTP/2.0 403 Forbidden\n"
            "  X-Github-Request-Id: STUB:633\n"
            "  X-Accepted-Github-Permissions: contents=write\n"
        ),
    )


def test_an_answer_that_is_no_text_is_refused_by_name(stub: Forge) -> None:
    """A call that came with bytes that are not UTF-8 names itself (#3649)."""
    stub.answer(HEADERS)
    (stub.root / "1.out").write_bytes(HEADERS.encode() + b"\xff")
    with pytest.raises(forge.RefusedError) as refused:
        forge.api("read x", "repos/org/repo/x")
    assert (str(refused.value), refused.value.answer) == ("could not read x", "")
    assert list(refused.value.detail) == [
        f"gh's answer is not UTF-8: byte {len(HEADERS)} cannot be decoded"
    ]


def test_a_refusal_in_words_that_are_no_text_keeps_them(stub: Forge) -> None:
    """The forge's own words are said, the odd byte as its escape (#3649)."""
    stub.answer(REFUSAL, status=1)
    (stub.root / "1.out").write_bytes(b"HTTP/2.0 403 \xff\r\n\r\n")
    with pytest.raises(forge.RefusedError) as refused:
        forge.api("read x", "repos/org/repo/x")
    assert str(refused.value) == "could not read x"
    assert list(refused.value.detail) == ["HTTP/2.0 403 \\xff"]
    assert refused.value.says(r"^HTTP/[0-9.]+ 403")


def test_a_word_no_program_can_be_given_is_refused_by_name(stub: Forge) -> None:
    """A NUL in an argument is quoted, and `gh` is not started (#3649)."""
    with pytest.raises(forge.RefusedError) as refused:
        forge.gh("pr", "close", "17\0")
    assert (str(refused.value), refused.value.answer) == (
        "gh cannot be given '17\\x00': an argument holds no NUL",
        "",
    )
    assert not stub.calls()


def test_quietly_says_only_whether_the_call_succeeded(
    capfd: pytest.CaptureFixture[str], stub: Forge
) -> None:
    """Its answer and its complaint go unsaid."""
    ref = "repos/org/repo/git/ref/heads/x"
    stub.answer(f"{HEADERS}{{}}\n")
    stub.answer(REFUSAL, status=1, err="gh: Forbidden (HTTP 403)\n")
    assert (forge.quietly(ref), forge.quietly(ref)) == (True, False)
    assert capfd.readouterr() == ("", "")
    assert [c.argv for c in stub.calls()] == [["gh", "api", ref]] * 2


def test_the_planned_head_is_returned_when_main_is_still_there(stub: Forge) -> None:
    """The plan is the sha's; one GraphQL read of the head."""
    stub.answer(f"{OID}\n")
    assert forge.planned_head(REPO, OID) == OID
    assert [c.argv for c in stub.calls()] == [HEAD_READ]


def test_a_moved_branch_writes_nothing_and_says_why(
    capfd: pytest.CaptureFixture[str], stub: Forge
) -> None:
    """MovedError carries the new head; the reason goes to stdout."""
    stub.answer(f"{MOVED}\n")
    with pytest.raises(forge.MovedError) as moved:
        forge.planned_head(REPO, OID)
    assert str(moved.value) == MOVED
    assert capfd.readouterr() == (
        (
            f"main moved to {MOVED} while this run was planning;"
            " the run for that commit maintains the Release PR\n"
        ),
        "",
    )


@pytest.mark.parametrize(
    ("out", "status"),
    [(f"{OID}\n", 1), ("null\n", 0), ("", 0), (f"{OID} \n", 0)],
    ids=["failed-naming-the-plan", "null", "nothing", "not-whole"],
)
def test_a_head_that_cannot_be_read_is_refused_by_name(
    out: str, status: int, capfd: pytest.CaptureFixture[str], stub: Forge
) -> None:
    """Never "unchanged": a failed read is refused even when it named the plan."""
    stub.answer(out, status=status)
    message = f"could not read the default branch head of {REPO}"
    with pytest.raises(forge.RefusedError) as refused:
        forge.planned_head(REPO, OID)
    refused.value.write()
    assert (str(refused.value), refused.value.answer) == (message, "")
    assert capfd.readouterr() == ("", f"{COMMAND}: {message}\n")


def test_a_head_that_is_no_text_is_refused_by_name(stub: Forge) -> None:
    """Bytes that are not UTF-8 are no commit (#3649)."""
    stub.answer("")
    (stub.root / "1.out").write_bytes(b"\xff")
    with pytest.raises(forge.RefusedError) as refused:
        forge.planned_head(REPO, OID)
    assert str(refused.value) == f"could not read the default branch head of {REPO}"
    assert list(refused.value.detail) == [
        "gh's answer is not UTF-8: byte 0 cannot be decoded"
    ]


def test_the_head_of_no_repository_is_refused_by_name(stub: Forge) -> None:
    """The reader's refusal, before the forge is asked anything (#3723)."""
    with pytest.raises(
        findings.RefusedError, match=r"^'repo' is not a repository's owner/name$"
    ):
        forge.planned_head("repo", OID)
    assert not stub.calls()


@pytest.mark.parametrize("said", [f"{OID}\0", "null", OID[:39]])
@pytest.mark.parametrize(
    ("read", "what"),
    [
        (lambda _: forge.head(REPO, "next"), "read the head of next"),
        (
            lambda _: forge.merge_base(REPO, "main", "next"),
            "read the merge base of main and next",
        ),
        (
            lambda commit: forge.signed_commit(REPO, commit),
            "create the release commit on release-please",
        ),
    ],
    ids=["head", "merge-base", "new-commit"],
)
def test_an_answer_that_is_no_commit_is_refused_by_name(
    stub: Forge,
    commit: forge.Commit,
    read: Callable[[forge.Commit], str],
    what: str,
    said: str,
) -> None:
    """It is not handed on, to end the next call in a traceback (#3649)."""
    stub.answer(HEADERS + said)
    with pytest.raises(forge.RefusedError) as refused:
        read(commit)
    assert str(refused.value) == f"could not {what}"
    assert list(refused.value.detail) == [f"gh's answer is no commit id: {said!r}"]
    assert refused.value.answer == said


@pytest.mark.parametrize("said", [f"{OID}\n", ""])
def test_a_branch_s_head_is_read_and_an_absent_one_is_an_answer(
    stub: Forge, said: str
) -> None:
    """No ref of that whole name is the empty string, never a refusal."""
    stub.answer(HEADERS + said)
    assert forge.head(REPO, "next") == said.strip()


@pytest.mark.parametrize(
    ("call", "what", "argv"),
    [
        (
            lambda: forge.head(REPO, "next"),
            "read the head of next",
            [
                f"repos/{REPO}/git/matching-refs/heads/next",
                "--jq",
                '.[] | select(.ref == "refs/heads/next") | .object.sha',
            ],
        ),
        (
            lambda: forge.merge_base(REPO, OID, MOVED),
            f"read the merge base of {OID} and {MOVED}",
            [
                f"repos/{REPO}/compare/{OID}...{MOVED}",
                "--jq",
                ".merge_base_commit.sha",
            ],
        ),
        (
            lambda: forge.delete_branch(REPO, "next"),
            "delete next",
            [f"repos/{REPO}/git/refs/heads/next", *("--method", "DELETE")],
        ),
    ],
)
def test_a_branch_call_is_made_and_a_refused_one_named(
    stub: Forge, call: Callable[[], object], what: str, argv: list[str]
) -> None:
    """Each call's argv, and the finding when the forge refuses it."""
    stub.answer(REFUSAL, 1)
    with pytest.raises(forge.RefusedError, match=f"^could not {what}$"):
        call()
    assert stub.calls()[0].argv == ["gh", "api", *argv, "--include"]


@pytest.mark.parametrize(
    ("held", "what", "argv"),
    [
        pytest.param(
            f"{MOVED}\n",
            f"move next to {OID}",
            [
                f"repos/{REPO}/git/refs/heads/next",
                *("--method", "PATCH"),
                *("-f", f"sha={OID}"),
                *("-F", "force=true"),
            ],
            id="exists",
        ),
        pytest.param(
            "",
            f"create next at {OID}",
            [
                f"repos/{REPO}/git/refs",
                *("--method", "POST"),
                *("-f", "ref=refs/heads/next"),
                *("-f", f"sha={OID}"),
            ],
            id="absent",
        ),
    ],
)
def test_a_branch_is_placed_by_a_move_where_it_exists_and_a_create_where_it_does_not(
    stub: Forge, held: str, what: str, argv: list[str]
) -> None:
    """One read, then the one write, which a refusal names (#3474)."""
    stub.answer(HEADERS + held)
    stub.answer(HEADERS)
    forge.place_branch(REPO, "next", OID)
    stub.answer(HEADERS + held)
    stub.answer(REFUSAL, 1)
    with pytest.raises(forge.RefusedError, match=f"^could not {what}$"):
        forge.place_branch(REPO, "next", OID)
    placed = [Call(HEAD_OF_NEXT, None), Call(["gh", "api", *argv, "--include"], None)]
    assert stub.calls() == placed * 2


def test_a_head_read_the_forge_refuses_places_nothing(stub: Forge) -> None:
    """A failed read is never an absent branch: no write follows it (#3338)."""
    stub.answer(REFUSAL, 1)
    with pytest.raises(forge.RefusedError, match=r"^could not read the head of next$"):
        forge.place_branch(REPO, "next", OID)
    assert stub.calls() == [Call(HEAD_OF_NEXT, None)]


def test_the_sign_off_is_the_app_bot_s(stub: Forge) -> None:
    """The login and the address both carry `[bot]`; the id is the public one."""
    stub.answer(f"{HEADERS}4242\n")
    assert forge.sign_off("org-tag-mint") == (
        "Signed-off-by: org-tag-mint[bot]"
        " <4242+org-tag-mint[bot]@users.noreply.github.com>"
    )
    read = ["gh", "api", "users/org-tag-mint%5Bbot%5D", "--jq", ".id", "--include"]
    assert stub.calls() == [Call(read, None)]


CHANGES: dict[str, object] = {
    "additions": [{"path": "VERSION", "contents": "MS4yLjMK"}]
}
CREATE = [
    "gh",
    "api",
    "graphql",
    "--input",
    "-",
    "--jq",
    ".data.createCommitOnBranch.commit.oid",
    "--include",
]
READ_BACK = [
    "gh",
    "api",
    f"repos/{REPO}/commits/{MOVED}",
    "--jq",
    ".commit.verification.verified",
    "--include",
]


@pytest.fixture
def commit() -> forge.Commit:
    """Give a row a commit to write.

    Returns:
        A release commit on `release-please`.

    """
    return forge.Commit(
        noun="release commit",
        branch="release-please",
        head=OID,
        headline="chore: release v1.2.3",
        body="the notes",
        changes=CHANGES,
    )


def test_a_signed_commit_is_written_and_proved(
    stub: Forge, commit: forge.Commit
) -> None:
    """One createCommitOnBranch, then the commit read back verified."""
    stub.answer(f"{HEADERS}{MOVED}\n")
    stub.answer(f"{HEADERS}true\n")
    assert forge.signed_commit(REPO, commit) == MOVED
    create, read_back = stub.calls()
    assert (create.argv, read_back) == (CREATE, Call(READ_BACK, None))
    assert decoded.load_json(create.stdin or b"") == {
        "query": (
            "mutation($input: CreateCommitOnBranchInput!) {"
            "  createCommitOnBranch(input: $input) { commit { oid } }"
            "}"
        ),
        "variables": {
            "input": {
                "branch": {
                    "repositoryNameWithOwner": REPO,
                    "branchName": "release-please",
                },
                "message": {"headline": "chore: release v1.2.3", "body": "the notes"},
                "fileChanges": CHANGES,
                "expectedHeadOid": OID,
            }
        },
    }


@pytest.mark.parametrize(
    ("answers", "message"),
    [
        ([HEADERS], "the API returned no commit"),
        (
            [f"{HEADERS}{MOVED}\n", f"{HEADERS}false\n"],
            f"release commit {MOVED} is unsigned; the PR would be unmergeable",
        ),
    ],
    ids=["no-commit", "unsigned"],
)
def test_a_commit_not_proved_signed_is_refused_by_name(
    answers: list[str],
    message: str,
    capfd: pytest.CaptureFixture[str],
    stub: Forge,
    commit: forge.Commit,
) -> None:
    """The finding and the error say the same; the forge said nothing more."""
    for answer in answers:
        stub.answer(answer)
    with pytest.raises(forge.RefusedError) as refused:
        forge.signed_commit(REPO, commit)
    refused.value.write()
    assert (str(refused.value), refused.value.answer) == (message, "")
    assert capfd.readouterr() == ("", f"{COMMAND}: {message}\n")
    assert len(stub.calls()) == len(answers)
