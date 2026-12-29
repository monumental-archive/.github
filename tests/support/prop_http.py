"""What a host answers over HTTP, drawn as the bytes it sends (#3690).

A belt module that asks a host reads three things, all of them the
host's: the status, the headers and the body. `tests/support/hosting.py`
gives the bytes to the real `http.client`, and this draws them.

- `served(bodies)` is a 200 with one of the caller's bodies.
- `short(bodies)` is any status whose body ends before the length it
  announced.
- `answers(bodies)` is any answer: either of those, any other status over
  the same bodies, a redirect to anywhere, one that ends anywhere at all,
  a host that hangs up, or bytes that are no HTTP.

What it promises is held below, against `http.client` itself: an answer
drawn whole reads back as its status, its headers and its body, and one
cut short is the `IncompleteRead` it is on a socket.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import http.client
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.support import hosting

HOST = "host.invalid"
# A status whose answer has no body, whatever it announces (RFC 9110, 6.4.1).
BARE = frozenset({204, 304})
# A media type, and any other value a host's header line can hold.
TYPE: st.SearchStrategy[str] = st.sampled_from([
    "application/json",
    "application/vnd.oci.image.index.v1+json",
    "text/html; charset=utf-8",
    "",
]) | st.text(st.characters(min_codepoint=33, max_codepoint=255), max_size=12)
STATUS: st.SearchStrategy[int] = st.sampled_from([
    *(200, 201, 204, 304, 400, 401, 403, 404, 408, 409, 422, 429),
    *(500, 502, 503, 504),
]) | st.integers(200, 599)
# Where a redirect points: nowhere that reads, another scheme, or a path.
PLACE: st.SearchStrategy[str] = st.sampled_from([
    "/elsewhere",
    "http://[",
    "ftp://host.invalid/x",
    "file:///etc/passwd",
    "https://",
    "",
]) | st.text(st.characters(min_codepoint=33, max_codepoint=255), max_size=12)


def _whole(status: int, body: bytes, kind: str) -> bytes:
    """Write an answer with its media type, and no body where it has none.

    Returns:
        Its bytes.

    """
    sent = b"" if status in BARE else body
    return hosting.respond(status, sent, {"Content-Type": kind})


def _moved(status: int, place: str) -> bytes:
    """Write a redirect.

    Returns:
        Its bytes.

    """
    return hosting.respond(status, headers={"Location": place})


def _short(status: int, body: bytes, lost: int) -> bytes:
    """Write an answer that announces more than it sends.

    Returns:
        Its bytes.

    """
    length = {"Content-Length": str(len(body) + lost)}
    return hosting.respond(status, body, length)


def _cut(whole: bytes, lost: int) -> bytes:
    """Lose the end of an answer.

    Returns:
        What came before it.

    """
    return whole[:-lost]


def served(bodies: st.SearchStrategy[bytes]) -> st.SearchStrategy[bytes]:
    """Draw a 200 with one of these bodies.

    Returns:
        The bytes a host sends.

    """
    return st.builds(_whole, st.just(200), bodies, TYPE)


def short(bodies: st.SearchStrategy[bytes]) -> st.SearchStrategy[bytes]:
    """Draw an answer whose connection drops inside its body.

    Returns:
        The bytes a host sends.

    """
    statuses = STATUS.filter(lambda status: status not in BARE)
    return st.builds(_short, statuses, bodies, st.integers(1, 60))


def answers(bodies: st.SearchStrategy[bytes]) -> st.SearchStrategy[bytes]:
    """Draw any answer to a request one of these bodies should answer.

    Returns:
        The bytes a host sends, which may be none.

    """
    whole = st.builds(_whole, STATUS, bodies, TYPE)
    return st.one_of(
        served(bodies),
        whole,
        st.builds(_moved, st.sampled_from([301, 302, 303, 307, 308]), PLACE),
        short(bodies),
        st.builds(_cut, whole, st.integers(1, 200)),
        st.binary(max_size=40),
    )


class Read(NamedTuple):
    """What `http.client` read of an answer."""

    status: int
    headers: dict[str, str]
    body: bytes


def read(said: bytes) -> Read:
    """Read one answer with `http.client` alone.

    Returns:
        Its status, headers and body.

    """
    with hosting.hosting(lambda _asked: said):
        connection = http.client.HTTPConnection(HOST)
        connection.request("GET", "/x")
        with connection.getresponse() as answer:
            return Read(answer.status, dict(answer.getheaders()), answer.read())


# An answer drawn whole is the answer read.
@given(STATUS, st.binary(max_size=40), TYPE)
def test_a_whole_answer_reads_back(status: int, body: bytes, kind: str) -> None:
    """Its status, each header and its body, as they were drawn."""
    sent = b"" if status in BARE else body
    headers = {"Content-Length": str(len(sent)), "Content-Type": kind}
    assert read(_whole(status, body, kind)) == Read(status, headers, sent)


@given(st.binary(max_size=40), st.data())
def test_a_served_answer_is_a_200(body: bytes, data: st.DataObject) -> None:
    """With the caller's body, and never another."""
    got = read(data.draw(served(st.just(body))))
    assert (got.status, got.body) == (200, body)


# One cut short is never read as whole.
@given(st.binary(max_size=40), st.data())
def test_a_short_answer_is_incomplete(body: bytes, data: st.DataObject) -> None:
    """What `http.client` raises on a socket, holding what did come."""
    said = data.draw(short(st.just(body)))
    with pytest.raises(http.client.IncompleteRead) as raised:
        read(said)
    assert raised.value.partial == body
