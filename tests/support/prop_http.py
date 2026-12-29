"""What a host answers over HTTP, drawn as the bytes it sends (#3651).

A belt module that asks a host reads three things, all of them the
host's: the status, the body and the headers. `tests/support/hosting.py`
gives the bytes to the real `http.client`, and this draws them.

- `served(bodies)` is a 200 with one of the caller's bodies.
- `answers(bodies)` is any answer: that one, any other status over the
  same bodies, a redirect to anywhere, any of those cut short, a host
  that hangs up, or bytes that are no HTTP at all.

What it promises is held below: a served answer reads back whole, as it
was drawn. That any other is read or refused is the reader's property,
in `tests/unit/prop_typed_std.py`.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt import typed_std
from tests.support import hosting

URL = "https://host.invalid/x"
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
    """Write an answer with its media type.

    Returns:
        Its bytes.

    """
    return hosting.respond(status, body, {"Content-Type": kind})


def _moved(status: int, place: str) -> bytes:
    """Write a redirect.

    Returns:
        Its bytes.

    """
    return hosting.respond(status, headers={"Location": place})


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
        st.builds(_cut, whole, st.integers(1, 60)),
        st.binary(max_size=40),
    )


# A served answer is the caller's body, whatever its headers say of it.
@given(st.binary(max_size=40), st.data())
def test_a_served_answer_reads_back(body: bytes, data: st.DataObject) -> None:
    """The status, the body and the type, through the belt's one reader."""
    said = data.draw(served(st.just(body)))
    with hosting.hosting(lambda _asked: said):
        got = typed_std.answered(typed_std.request(URL), timeout=1)
    assert (got.status, got.body) == (200, body)
