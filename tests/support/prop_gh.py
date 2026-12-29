"""What `gh` answers, drawn (#3567, #3687).

A belt module that asks GitHub starts `gh` and reads three things: its
exit status, the bytes on its standard output, and its words on standard
error. A property of such a module draws all three from here, whatever
stands in for the process.

- `single(bodies)` and `paged(rows)` are the bytes of an answer: one JSON
  document, and the array of pages `--paginate --slurp` prints. What a
  `--jq` prints is no JSON, and is the caller's own strategy of bytes.
- `served(out)` is a call that came with these bytes, and `failed(out)`
  one that failed: a property whose outcome depends on which draws from
  the one it means.
- `answers(out)` is any answer: either of the two, or a status of 0 over
  those bytes cut short or over any others.

What it promises is held below: every status gh documents is drawn, the
output of a call that came is the caller's strategy's, the bytes of a
document decode to it, and the pages hold every row in order.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from dataclasses import dataclass

import pytest
from hypothesis import find, given
from hypothesis import strategies as st

from belt import decoded


@dataclass(frozen=True)
class Answer:
    """What one call gave: its status, its output and its words."""

    status: int
    out: bytes
    err: bytes


# The statuses gh documents for a call that did not succeed (`gh help
# exit-codes`, and `gh pr checks --help` for the last): it failed, it was
# cancelled, it needs a login, a check is pending.
FAILURES = (1, 2, 4, 8)
# What GitHub says of a request it refuses, as gh repeats it.
WORDS: st.SearchStrategy[str] = st.sampled_from([
    "Not Found",
    "Branch not protected",
    "Bad credentials",
    "Resource not accessible by personal access token",
]) | st.text(max_size=20)
HTTP_FAILURE = st.integers(400, 599)


def _complaint(words: str, code: int, more: str) -> bytes:
    """Write what gh says of an answer that is an HTTP failure.

    Returns:
        Its lines.

    """
    return f"gh: {words} (HTTP {code})\n{more}".encode()


SAID: st.SearchStrategy[bytes] = st.one_of(
    st.builds(
        _complaint,
        WORDS,
        HTTP_FAILURE,
        st.sampled_from(["", "gh: This API operation needs another scope.\n"]),
    ),
    st.sampled_from([b"", b"error connecting to api.github.com\n"]),
    st.binary(max_size=30),
)


def _printed(body: object, separators: tuple[str, str], *, ascii_only: bool) -> bytes:
    """Write a JSON document as a server may.

    Returns:
        Its bytes.

    """
    return json.dumps(body, separators=separators, ensure_ascii=ascii_only).encode()


def single(bodies: st.SearchStrategy[object]) -> st.SearchStrategy[bytes]:
    """Draw one JSON document as gh prints it.

    Returns:
        Its bytes, its spaces and its escapes as a server may write them.

    """
    return st.builds(
        _printed,
        bodies,
        st.sampled_from([(",", ":"), (", ", ": ")]),
        ascii_only=st.booleans(),
    )


def _pages(rows: list[object], cuts: list[int]) -> list[list[object]]:
    """Cut a listing into pages.

    Returns:
        The pages, which hold every row in order; one may be empty.

    """
    ends = sorted(min(cut, len(rows)) for cut in cuts)
    starts = [0, *ends]
    return [
        rows[start:end] for start, end in zip(starts, [*ends, len(rows)], strict=True)
    ]


def paged(rows: st.SearchStrategy[list[object]]) -> st.SearchStrategy[bytes]:
    """Draw a listing as `gh api --paginate --slurp` prints it.

    Returns:
        The bytes of an array of pages.

    """
    return single(st.builds(_pages, rows, st.lists(st.integers(0, 6), max_size=2)))


def served(out: st.SearchStrategy[bytes]) -> st.SearchStrategy[Answer]:
    """Draw a call that came, with these bytes.

    Returns:
        The answer, its status 0; gh may have said something all the same.

    """
    return st.builds(Answer, st.just(0), out, SAID)


def _refusal(words: str, code: int) -> dict[str, object]:
    """Lay out the body GitHub sends with an HTTP failure.

    Returns:
        Its object.

    """
    return {"message": words, "status": str(code)}


def failed(out: st.SearchStrategy[bytes]) -> st.SearchStrategy[Answer]:
    """Draw a call that failed.

    gh prints the body of an HTTP failure as it prints any other, so the
    output is GitHub's own error, nothing, or what `out` gives.

    Returns:
        The answer, its status any but 0.

    """
    refusal = single(st.builds(_refusal, WORDS, HTTP_FAILURE))
    return st.builds(
        Answer,
        st.sampled_from(FAILURES) | st.integers(1, 255),
        st.one_of(st.just(b""), refusal, out),
        SAID,
    )


def _torn(whole: bytes, kept: int) -> bytes:
    """Cut bytes short.

    Returns:
        The first `kept` of them.

    """
    return whole[:kept]


def answers(out: st.SearchStrategy[bytes]) -> st.SearchStrategy[Answer]:
    """Draw any answer to a call that should print `out`.

    Returns:
        One that came, one that came torn or as other bytes, or a failure.

    """
    other = st.builds(_torn, out, st.integers(0, 60)) | st.binary(max_size=20)
    return st.one_of(served(out), served(other), failed(out))


ROW: st.SearchStrategy[object] = st.fixed_dictionaries({"name": st.text(max_size=5)})
ROWS: st.SearchStrategy[list[object]] = st.lists(ROW, max_size=5)


# The bytes are the document's, however they are spelled and cut.
@given(ROWS, st.data())
def test_the_bytes_hold_the_document(rows: list[object], data: st.DataObject) -> None:
    """One document decodes to itself, and pages to every row in order."""
    assert decoded.load_json(data.draw(single(st.just(rows)))) == rows
    pages = decoded.as_array(
        decoded.load_json(data.draw(paged(st.just(rows)))), "the pages"
    )
    held = [row for page in pages for row in decoded.as_array(page, "a page")]
    assert held == rows


# A status of 0 is a call that came, and no other is.
@given(st.binary(), st.data())
def test_the_status_says_whether_the_call_came(out: bytes, data: st.DataObject) -> None:
    """`served` keeps the caller's bytes under a 0; `failed` never has one."""
    came = data.draw(served(st.just(out)))
    assert (came.status, came.out) == (0, out)
    assert data.draw(failed(st.just(out))).status


@pytest.mark.parametrize("status", [0, *FAILURES])
def test_every_documented_status_is_drawn(status: int) -> None:
    """Any answer may end with any of them."""
    drawn = find(answers(st.just(b"[]")), lambda answer: answer.status == status)
    assert drawn.status == status
