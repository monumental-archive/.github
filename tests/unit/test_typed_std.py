"""typed_std.py's readers and its request, row by row (#1676, #2706).

`group`: a matched group, an optional group that did not take part, a
named group and group 0. `required` (#2431): a guaranteed group's text,
and an optional group that did not take part, refused by name.
`stdin_bytes`: a descriptor's bytes as given, the descriptor left
open, a text stream's text encoded, and a process started with none.
`urlopen` (#1682): urllib's
answer and an opener's, read through `Response`; an answer that is
not one, refused by name, a refusal (#2706) that the launcher ends as
one finding. `answered` (#2803): a whole answer of any status, closed
once read, and each way none comes, one refusal naming the URL and the
reason. `request` (#2177): an http or https URL built as given,
any other refused by name. The law that no other tracked file opens a
URL or builds a request is tests/repo/test_typed_std.py's.
"""

import io
import os
import re
import urllib.error
import urllib.request
from email.message import Message
from typing import TYPE_CHECKING, Self, override

import pytest

from belt import findings, launcher, typed_std
from tests.support import dropping_host

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

URL = "https://example.invalid/x"
VERSION = re.compile(r"v(?P<major>\d+)\.(\d+)(-(?P<pre>\w+))?")


class Group:
    """The group's text by its span, or None, never Any."""

    def __init__(self) -> None:
        """Match one version with no pre-release part."""
        found = VERSION.fullmatch("v1.70")
        if found is None:
            pytest.fail("the row's pattern did not match its text")
        self.match = found


@pytest.fixture
def group_state() -> Group:
    """Give each row its own Group.

    Returns:
        The row's Group.

    """
    return Group()


def test_a_matched_group(group_state: Group) -> None:
    """A numbered group that took part: its text."""
    assert typed_std.group(group_state.match, 2) == "70"


def test_an_unmatched_optional_group(group_state: Group) -> None:
    """An optional group that did not take part: None."""
    assert typed_std.group(group_state.match, 3) is None
    assert typed_std.group(group_state.match, "pre") is None


def test_a_named_group(group_state: Group) -> None:
    """A group by its name."""
    assert typed_std.group(group_state.match, "major") == "1"


def test_group_zero(group_state: Group) -> None:
    """The whole match, by default and by number."""
    assert typed_std.group(group_state.match) == "v1.70"
    assert typed_std.group(group_state.match, 0) == "v1.70"


@pytest.mark.usefixtures("group_state")
def test_an_empty_group_is_text() -> None:
    """A group that took part and matched nothing is "", not None."""
    found = re.match(r"(a*)b", "b")
    if found is None:
        pytest.fail("the row's pattern did not match its text")
    group = typed_std.group(found, 1)
    assert group is not None
    assert not group


def test_a_required_group(group_state: Group) -> None:
    """A group the pattern guarantees: its text, by number or name."""
    assert typed_std.required(group_state.match, 2) == "70"
    assert typed_std.required(group_state.match, "major") == "1"
    assert typed_std.required(group_state.match) == "v1.70"


def test_a_required_group_absent(group_state: Group) -> None:
    """An optional group read as required: refused, naming the group."""
    with pytest.raises(typed_std.AbsentGroupError) as caught:
        typed_std.required(group_state.match, "pre")
    assert str(caught.value) == (
        f"group 'pre' of {VERSION.pattern!r} did not take part:"
        " the pattern does not guarantee it"
    )


# All of standard input, or the one refusal.
def test_absent_in_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """No standard input (sys.stdin is None): the belt's refusal, by name."""
    monkeypatch.setattr("sys.stdin", None)
    with pytest.raises(findings.RefusedError) as caught:
        typed_std.stdin_bytes()
    assert str(caught.value) == "no standard input: the process was started without one"


# All of standard input as bytes: a real descriptor's, or a text stream's.
def test_the_descriptor_s_bytes_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bytes that are not UTF-8 come back as given; stdin stays open."""
    given = tmp_path / "stdin"
    given.write_bytes(b"\xff\0a b\n")
    with given.open("rb") as raw, io.TextIOWrapper(raw) as stream:
        monkeypatch.setattr("sys.stdin", stream)
        read = typed_std.stdin_bytes()
        size = os.fstat(stream.fileno()).st_size
    assert (read, size) == (b"\xff\0a b\n", 6)


def test_a_text_stream_is_its_text_encoded(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stream that carries text only (io.StringIO): its text, as UTF-8."""
    monkeypatch.setattr("sys.stdin", io.StringIO("é\0x"))
    assert typed_std.stdin_bytes() == "é\0x".encode()


class Answer:
    """An HTTP answer with exactly what `Response` names."""

    def __init__(self, status: int, body: bytes, ctype: str) -> None:
        """Hold the answer's status, body and Content-Type."""
        self.status = status
        self.body = body
        self.headers = Message()
        if ctype:
            self.headers["Content-Type"] = ctype
        self.closed = False

    def read(self) -> bytes:
        """Read the body.

        Returns:
            The body.

        """
        return self.body

    def __enter__(self) -> Self:
        """Enter.

        Returns:
            The answer.

        """
        return self

    def __exit__(self, *exc: object) -> None:
        """Say it was closed."""
        self.closed = True


class Opener(urllib.request.OpenerDirector):
    """An opener that answers one canned value and records the request."""

    def __init__(self, answer: object) -> None:
        """Hold the answer every open gives; an exception is raised."""
        super().__init__()
        self.answer = answer
        self.asked: list[tuple[str, float | None]] = []

    @override
    def open(
        self,
        fullurl: str | urllib.request.Request,
        data: object = None,
        timeout: float | None = None,
    ) -> object:
        """Answer the canned value.

        Returns:
            It.

        """
        url = fullurl if isinstance(fullurl, str) else fullurl.full_url
        del data
        self.asked.append((url, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


# One HTTP answer, typed; never `Any`.
def test_urllib_s_answer_is_returned_and_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """No opener: urllib's default opener answers, with the timeout."""
    answer = Answer(200, b"body", "text/plain")
    timeouts: list[float] = []

    def opened(
        opener: urllib.request.OpenerDirector,
        request: urllib.request.Request,
        *,
        timeout: float,
    ) -> Answer:
        del opener, request
        timeouts.append(timeout)
        return answer

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", opened)
    got = typed_std.urlopen(urllib.request.Request(URL), timeout=7)
    assert (got.status, got.read(), got.headers["Content-Type"]) == (
        200,
        b"body",
        "text/plain",
    )
    assert timeouts == [7]


def test_an_opener_s_answer_is_used() -> None:
    """An opener handed in answers instead of urllib's default."""
    opener = Opener(Answer(201, b"made", "application/json"))
    got = typed_std.urlopen(urllib.request.Request(URL), timeout=3, opener=opener)
    assert (got.status, got.read()) == (201, b"made")
    assert opener.asked == [(URL, 3)]


def test_an_answer_that_is_not_a_response_is_refused() -> None:
    """Refused by name, the URL and what came back named."""
    with pytest.raises(typed_std.NotAResponseError) as caught:
        typed_std.urlopen(urllib.request.Request(URL), timeout=1, opener=Opener("page"))
    assert f"{URL} answered str, not an HTTP response" == str(caught.value)


# The one reader of a whole answer (#2803).
@pytest.mark.parametrize("ctype", ["text/plain", ""])
def test_an_answer_is_read_whole_and_closed(ctype: str) -> None:
    """The status, body and Content-Type, "" for none; the timeout passed on."""
    answer = Answer(201, b"made", ctype)
    opener = Opener(answer)
    got = typed_std.answered(urllib.request.Request(URL), timeout=3, opener=opener)
    assert got == typed_std.Answer(201, b"made", ctype)
    assert answer.closed
    assert opener.asked == [(URL, 3)]


@pytest.mark.parametrize("ctype", ["text/html", ""])
def test_an_error_status_is_an_answer_too(ctype: str) -> None:
    """Urllib raises it: its body is read, its type kept, and it is closed."""
    body = io.BytesIO(b"gone")
    headers = Answer(410, b"", ctype).headers
    opener = Opener(urllib.error.HTTPError(URL, 410, "Gone", headers, body))
    got = typed_std.answered(urllib.request.Request(URL), timeout=1, opener=opener)
    assert got == typed_std.Answer(410, b"gone", ctype)
    assert body.closed


@pytest.mark.parametrize(
    ("status", "ok"), [(199, False), (200, True), (299, True), (300, False)]
)
def test_ok_is_a_2xx(status: int, *, ok: bool) -> None:
    """Both edges of the range."""
    assert typed_std.Answer(status, b"", "").ok is ok


@pytest.mark.parametrize(
    ("raised", "reason"),
    [
        (urllib.error.URLError("no route"), "no route"),
        (urllib.error.URLError(OSError("refused")), "refused"),
        (TimeoutError("timed out"), "timed out"),
    ],
)
def test_no_answer_names_the_url_and_the_reason(raised: Exception, reason: str) -> None:
    """The failure's own words, urllib's wrapping of them left out."""
    with pytest.raises(typed_std.NoAnswerError) as caught:
        typed_std.answered(
            urllib.request.Request(URL), timeout=1, opener=Opener(raised)
        )
    assert (str(caught.value), caught.value.reason) == (f"{URL}: {reason}", reason)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("hangup", "Remote end closed connection without response"),
        ("cut", "IncompleteRead(2 bytes read, 1 more expected)"),
        ("refused/cut", "IncompleteRead(2 bytes read, 1 more expected)"),
    ],
)
def test_a_connection_that_drops_is_no_answer(path: str, reason: str) -> None:
    """Closed unanswered, or partway through any body, an error's included."""
    with dropping_host.serving() as origin:
        url = f"{origin}/{path}"
        with pytest.raises(typed_std.NoAnswerError) as caught:
            typed_std.answered(typed_std.request(url), timeout=5)
    assert (str(caught.value), caught.value.reason) == (f"{url}: {reason}", reason)


def test_what_is_no_response_is_refused_by_the_reader_too() -> None:
    """Not an HTTP response: `urlopen`'s refusal, never "no answer"."""
    with pytest.raises(typed_std.NotAResponseError) as caught:
        typed_std.answered(
            urllib.request.Request(URL), timeout=1, opener=Opener("page")
        )
    assert f"{URL} answered str, not an HTTP response" == str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://a.invalid/x?y=1",
        "http://127.0.0.1:9/x",
        "https://a.invalid/x?next=http://b.invalid/",
    ],
)
def test_an_http_url_is_built_as_it_was_given(url: str) -> None:
    """An https or http URL: built with its data, headers and method."""
    built = typed_std.request(url, data=b"d", headers={"X-A": "1"}, method="PUT")
    assert (built.full_url, built.data, built.get_method()) == (url, b"d", "PUT")
    assert built.get_header("X-a") == "1"


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://a.invalid/x", "a.invalid/x", ""]
)
def test_any_other_url_is_refused_by_name(url: str) -> None:
    """Another scheme, or none: refused, naming the URL, never opened."""
    with pytest.raises(typed_std.NotHttpError) as refused:
        typed_std.request(url)
    assert str(refused.value) == f"{url} is not an http or https URL"


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_a_url_whose_host_does_not_read_is_refused(scheme: str) -> None:
    """Urllib's own word for a host it cannot read, never its `ValueError`."""
    with pytest.raises(typed_std.NotHttpError) as refused:
        typed_std.request(f"{scheme}://[")
    assert str(refused.value) == f"{scheme}://[: Invalid IPv6 URL"


@pytest.mark.parametrize("bad", ["\r", "\n", "\0", "\u0100"])
def test_a_header_http_cannot_carry_is_refused_without_its_value(bad: str) -> None:
    """The header is named and its value, maybe a credential, is not said."""
    with pytest.raises(typed_std.NotHttpError) as refused:
        typed_std.request(URL, headers={"X-A": "1", "Authorization": f"Bearer a{bad}b"})
    assert (
        str(refused.value)
        == f"{URL}: the Authorization header holds what HTTP cannot carry"
    )


def test_every_other_character_of_iso_8859_1_is_sent() -> None:
    """All 256 but the CR, the LF and the NUL."""
    value = "".join(char for char in map(chr, range(256)) if char not in "\r\n\0")
    built = typed_std.request(URL, headers={"X-A": value})
    assert built.get_header("X-a") == value


def test_a_url_nothing_can_be_asked_at_is_no_answer() -> None:
    """A redirect to a host that does not read is urllib's bare `ValueError`."""
    raised = ValueError("Invalid IPv6 URL")
    with pytest.raises(typed_std.NoAnswerError) as caught:
        typed_std.answered(
            urllib.request.Request(URL), timeout=1, opener=Opener(raised)
        )
    assert str(caught.value) == f"{URL}: Invalid IPv6 URL"


def test_an_answer_that_is_not_a_response_is_a_refusal(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Uncaught, the launcher ends it as its one finding, status 1 (#2706)."""
    as_task("audit:x")
    request = urllib.request.Request(URL)

    def body() -> int:
        typed_std.urlopen(request, timeout=1, opener=Opener("page"))
        return 0

    status = launcher.ended(body)
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"audit:x: {URL} answered str, not an HTTP response\n"),
    )


def test_a_url_that_is_not_http_is_a_refusal_of_no_subject() -> None:
    """The refusal's words, no subject and status 1, as raised."""
    with pytest.raises(findings.RefusedError) as caught:
        typed_std.request("ftp://a.invalid/x")
    refused = caught.value
    assert (str(refused), refused.subject, refused.status) == (
        "ftp://a.invalid/x is not an http or https URL",
        "",
        1,
    )
