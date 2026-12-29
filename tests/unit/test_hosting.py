"""tests/support/hosting.py answers as a host on a socket does (#3651).

Each row asks a real server on this machine and the stand-in for the same
thing, both sending the same bytes, and holds what `typed_std.answered`
makes of them alike.
"""

import contextlib
import socketserver
import threading
from typing import TYPE_CHECKING, override

import pytest

from belt import findings, typed_std
from tests.support import hosting

if TYPE_CHECKING:
    from collections.abc import Generator

OK = hosting.respond(200, b"{}", {"Content-Type": "application/json"})
MISSING = hosting.respond(404, b"gone")
SHORT = OK[:-1]
UNREAD = b"HTTP/1.1 many said\r\n\r\n"
MOVED = hosting.respond(302, headers={"Location": "http://["})


@contextlib.contextmanager
def serving(said: bytes) -> Generator[str]:
    """Serve one answer's bytes to every request on this machine.

    Yields:
        Its origin.

    """

    class Said(socketserver.StreamRequestHandler):
        """Read the request's head, then say the bytes."""

        @override
        def handle(self) -> None:
            """Answer one request."""
            while self.rfile.readline().strip():
                pass
            self.wfile.write(said)

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Said) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


def outcome(url: str) -> object:
    """Ask one URL.

    Returns:
        The answer, or the refusal's words.

    """
    try:
        return typed_std.answered(typed_std.request(url), timeout=5)
    except findings.RefusedError as refused:
        return str(refused)


@pytest.mark.parametrize(
    "said",
    [OK, MISSING, SHORT, UNREAD, MOVED, b""],
    ids=["ok", "missing", "short", "unread", "moved nowhere", "nothing"],
)
def test_an_answer_reads_as_one_from_a_socket(said: bytes) -> None:
    """The same bytes are the same answer, or the same refusal."""
    with serving(said) as origin:
        real = outcome(f"{origin}/x")
        with hosting.hosting(lambda _asked: said):
            assert outcome(f"{origin}/x") == real


def test_each_request_is_kept_and_a_redirect_is_followed() -> None:
    """Its origin, method, target, headers and body, https and http alike."""

    def host(asked: hosting.Asked) -> bytes:
        if asked.target == "/x":
            return hosting.respond(302, headers={"Location": "http://b.invalid:8/y"})
        return OK

    with hosting.hosting(host) as asked:
        request = typed_std.request(
            "https://a.invalid/x", data=b"d", headers={"X-A": "b: c"}
        )
        assert typed_std.answered(request, timeout=1).ok
    first, second = asked
    assert (first.origin, first.method, first.target, first.body) == (
        "https://a.invalid:443",
        "POST",
        "/x",
        b"d",
    )
    assert first.headers["x-a"] == "b: c"
    assert (second.origin, second.method, second.target) == (
        "http://b.invalid:8",
        "GET",
        "/y",
    )


def test_a_host_that_cannot_be_reached_is_no_answer() -> None:
    """An `OSError` of the host's is the connection's."""

    def host(_asked: hosting.Asked) -> bytes:
        msg = "no route"
        raise ConnectionRefusedError(msg)

    with hosting.hosting(host):
        assert outcome("https://a.invalid/x") == "https://a.invalid/x: no route"
