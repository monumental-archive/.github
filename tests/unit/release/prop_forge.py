"""forge.py's calls, on any answer `gh` gives.

The properties of `test_forge.py`'s fixed rows (#3649):

- V: `api` gives the body `gh api --include` prints after its headers,
  whatever the lines of either; `quietly` says whether the call came;
  `listed` gives every page's rows in order.
- V: a refused call says, of the forge's answer, the lines that name the
  refusal and no other, and `says` finds any line of it.
- V: `planned_head` is the commit planned from only where the forge
  answers that commit; another one is a move; anything else a refusal.
- V: a commit is the forge's only where it is reported signed, and a
  branch is moved where it is and created where it is not.
- R: whatever the status and the bytes, each answers or refuses in the
  belt's words, never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from __future__ import annotations

import contextlib
import io
import re
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import forge
from tests.support import answering, prop_gh
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

NAME = st.from_regex(r"[A-Za-z0-9_.-]{1,12}", fullmatch=True)
REPO = st.builds("{}/{}".format, NAME, NAME)
OID = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
WHAT = "read the thing"
ENDPOINT = "repos/org/repo/releases"
# A line of an answer: any character but a newline, and a carriage return,
# which is no part of a line that ends in one before a newline.
LINE = st.text(st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=20)
# The lines gh names a refusal by, however the server spells the case.
NAMING = st.builds(
    "{}{}".format,
    st.sampled_from([
        "HTTP/2.0 ",
        "HTTP/1.1 ",
        "X-Github-Request-Id: ",
        "x-github-request-id: ",
        "X-Accepted-Github-Permissions: ",
    ]),
    LINE,
)
HEADER = st.builds("{}: {}".format, st.sampled_from(["Date", "Via", "X-Other"]), LINE)
ROWS: st.SearchStrategy[list[object]] = st.lists(
    st.dictionaries(st.text(max_size=6), JSON, max_size=3), max_size=5
)


def answered(given_: prop_gh.Answer) -> answering.Answer:
    """Hand a drawn answer to the stand-in.

    Returns:
        The same answer, as the stand-in takes it.

    """
    return answering.Answer(given_.status, given_.out, given_.err)


def included(headers: list[str], body: str) -> bytes:
    """Write what `gh api --include` prints.

    Returns:
        The headers, CRLF-terminated, a blank line and the body.

    """
    return ("".join(f"{line}\r\n" for line in headers) + f"\r\n{body}").encode()


# V: the body is what follows the first blank line.
@given(st.lists(NAMING | HEADER, max_size=4), st.lists(LINE, max_size=4), prop_gh.SAID)
def test_api_gives_the_body(headers: list[str], lines: list[str], said: bytes) -> None:
    """Its lines, its trailing newlines dropped, as `$(...)` reads it."""
    body = "\n".join(lines)
    answer = answering.Answer(0, included(headers, body), said)
    with answering.answering(lambda _: answer) as tools:
        assert forge.api(WHAT, ENDPOINT) == body.rstrip("\n")
    assert [call.argv for call in tools.calls] == [["gh", "api", ENDPOINT, "--include"]]


# V: a refusal carries the lines that name it, and the whole answer.
@given(st.integers(1, 255), st.lists(NAMING | HEADER, max_size=4), st.lists(LINE), LINE)
def test_a_refused_call_carries_the_forges_words(
    status: int, headers: list[str], body: list[str], other: str
) -> None:
    """The status, request and permission lines; `says` reads every line."""
    answer = answering.Answer(status, included(headers, "\n".join(body)))
    with (
        answering.answering(lambda _: answer),
        pytest.raises(forge.RefusedError) as refused,
    ):
        forge.api(WHAT, ENDPOINT)
    naming = ("http/", "x-github-request-id:", "x-accepted-github-permissions:")
    assert str(refused.value) == f"could not {WHAT}"
    assert list(refused.value.detail) == [
        line for line in [*headers, *body] if line.lower().startswith(naming)
    ]
    lines = [*headers, "", *body]
    for line in [*lines, other]:
        whole = f"^{re.escape(line)}$"
        assert refused.value.says(whole) == (line in lines)


# R: any status over any bytes.
@given(st.integers(0, 255), st.binary())
@example(0, b"HTTP/2.0 200 OK\r\n\r\n\xff")
@example(1, b"\xff")
def test_api_answers_or_refuses(status: int, out: bytes) -> None:
    """A body under a 0, or the refusal that names the call."""
    with answering.answering(lambda _: answering.Answer(status, out)):
        try:
            forge.api(WHAT, ENDPOINT)
        except forge.RefusedError as refused:
            said = str(refused)
        else:
            assert status == 0
            return
    assert said == f"could not {WHAT}"


@given(prop_gh.answers(st.binary()))
def test_quietly_says_whether_the_call_came(answer: prop_gh.Answer) -> None:
    """True for a status of 0 and no other, whatever was printed."""
    with answering.answering(lambda _: answered(answer)):
        assert forge.quietly(ENDPOINT) == (answer.status == 0)


# V: a listing that came is every page's rows, in order.
@given(ROWS, st.data())
def test_a_listing_is_every_row(rows: list[object], data: st.DataObject) -> None:
    """However the forge cut the pages."""
    answer = data.draw(prop_gh.served(prop_gh.paged(st.just(rows))))
    with answering.answering(lambda _: answered(answer)):
        assert forge.listed(ENDPOINT) == rows


# R: any answer to a listing, rows and pages of any shape among them.
@given(prop_gh.answers(prop_gh.single(JSON | st.lists(JSON | st.lists(JSON)))))
def test_a_listing_answers_or_refuses(answer: prop_gh.Answer) -> None:
    """Rows that are objects, under a 0; else the belt's refusal."""
    with answering.answering(lambda _: answered(answer)):
        try:
            rows = forge.listed(ENDPOINT)
        except findings.RefusedError:
            return
    assert answer.status == 0
    assert all(decoded.is_object(row) for row in rows)


# V: only the planned commit, whole and alone, lets the run go on.
@given(
    REPO,
    OID,
    st.integers(0, 2),
    st.sampled_from(["same", "moved", "torn", "none", "bytes"]),
    st.data(),
)
def test_the_planned_head(
    repo: str, sha: str, status: int, kind: str, data: st.DataObject
) -> None:
    """The commit, a move to another, or a head that could not be read."""
    out = {
        "same": f"{sha}\n".encode(),
        "moved": f"{data.draw(OID)}\n".encode(),
        "torn": sha[: data.draw(st.integers(0, 39))].encode(),
        "none": b"null\n",
        "bytes": data.draw(st.binary()),
    }[kind]
    text = out.decode(errors="replace").rstrip("\n")
    read = status == 0 and re.fullmatch(r"[0-9a-f]{40}", text) is not None
    said: BaseException | str
    with (
        answering.answering(lambda _: answering.Answer(status, out)) as tools,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        try:
            said = forge.planned_head(repo, sha)
        except (forge.MovedError, forge.RefusedError) as ending:
            said = ending
    if read and text == sha:
        assert said == sha
    elif read:
        assert isinstance(said, forge.MovedError)
        assert str(said) == text
    else:
        assert isinstance(said, forge.RefusedError)
        assert str(said) == f"could not read the default branch head of {repo}"
    owner, name = repo.split("/")
    assert f'(owner: "{owner}", name: "{name}")' in tools.calls[0].argv[4]


def said(*bodies: str) -> Callable[[answering.Call], answering.Answer]:
    """Answer each call in turn with a body under its headers.

    Returns:
        The answers, a call past the last a failure.

    """
    left = iter(bodies)

    def answer(_: answering.Call) -> answering.Answer:
        body = next(left, None)
        if body is None:
            return answering.Answer(1)
        return answering.Answer(0, included(["HTTP/2.0 200 OK"], f"{body}\n"))

    return answer


COMMIT = forge.Commit("release commit", "next", "a" * 40, "chore: x", "why", {})


# V: a commit is written only where the forge names it and says it signed.
@given(st.just("") | OID, st.sampled_from(["true", "false", ""]) | LINE)
def test_a_commit_is_proved_signed(oid: str, verified: str) -> None:
    """No commit, or an unsigned one, is a refusal that says which."""
    with answering.answering(said(oid, verified)):
        try:
            made = forge.signed_commit("org/repo", COMMIT)
        except forge.RefusedError as refused:
            words = str(refused)
        else:
            assert (made, verified) == (oid, "true")
            return
    if oid:
        assert verified != "true"
        assert words == f"release commit {oid} is unsigned; the PR would be unmergeable"
    else:
        assert words == "the API returned no commit"


# V: a branch is moved where the forge has it, and created where not.
@given(st.just("") | OID, OID)
def test_a_branch_is_placed(head: str, oid: str) -> None:
    """The write follows the read, and carries the commit."""
    with answering.answering(said(head, "")) as tools:
        forge.place_branch("org/repo", "next", oid)
    _, write = tools.calls
    assert write.after("--method") == ("PATCH" if head else "POST")
    assert f"sha={oid}" in write.argv


# V: a branch's head, a merge base and a new commit are each a commit's id.
@given(OID | LINE | OID.map("{}\0".format))
@example("")
def test_only_a_commit_is_an_answer(answer: str) -> None:
    """Whatever else the forge says is refused by the call's name."""
    empty = not answer.strip("\n")
    reads: tuple[tuple[Callable[[], str], str], ...] = (
        (lambda: forge.head("org/repo", "next"), "read the head of next"),
        (
            lambda: forge.merge_base("org/repo", "main", "next"),
            "read the merge base of main and next",
        ),
        (
            lambda: forge.signed_commit("org/repo", COMMIT),
            "create the release commit on next",
        ),
    )
    for read, what in reads:
        with answering.answering(said(answer, "true")):
            try:
                got = read()
            except forge.RefusedError as refused:
                got = str(refused)
        if re.fullmatch(r"[0-9a-f]{40}", answer):
            assert got == answer
        elif empty and "head" in what:
            assert got == ""
        elif empty and "create" in what:
            assert got == "the API returned no commit"
        else:
            assert got == f"could not {what}"


# V: a branch is deleted by its whole name, and a merge base is the forge's.
@given(OID)
def test_a_branch_is_deleted_and_a_merge_base_read(oid: str) -> None:
    """One call each."""
    with answering.answering(said("", oid)) as tools:
        forge.delete_branch("org/repo", "next")
        assert forge.merge_base("org/repo", "main", "next") == oid
    delete, _ = tools.calls
    assert delete.argv[2] == "repos/org/repo/git/refs/heads/next"
