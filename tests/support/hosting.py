"""Hosts answered in this process, for a property over what a host answers.

The belt asks a host through `typed_std` alone, which is urllib. Here
urllib and `http.client` are the real ones, and only the connection is
stood in for: what a request sends is kept, and the row says the bytes
that come back.

    def host(asked: Asked) -> bytes:
        return respond(404) if asked.target == "/x" else respond(200, b"{}")

    with hosting(host) as asked:
        ...                         # the code under test
    assert [one.method for one in asked] == ["GET"]

So a status line, a header, a length or a redirect that does not read
fails where it fails in production, and a request `http.client` refuses
to send is never kept. A host that raises an `OSError` is one that
cannot be reached. No host is looked up and nothing leaves the machine.
"""

import contextlib
import http.client
import io
from typing import TYPE_CHECKING, NamedTuple, override

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping


class Asked(NamedTuple):
    """One request, as the host was sent it."""

    # The scheme, the host and its port: `https://zenodo.org:443`.
    origin: str
    method: str
    target: str
    # Each header's name in lowercase.
    headers: dict[str, str]
    body: bytes


def respond(
    status: int, body: bytes = b"", headers: Mapping[str, str] | None = None
) -> bytes:
    """Write a whole answer, its length among its headers.

    Returns:
        The bytes a host sends.

    """
    given = {"Content-Length": str(len(body)), **(headers or {})}
    lines = "".join(f"{name}: {value}\r\n" for name, value in given.items())
    return f"HTTP/1.1 {status} said\r\n{lines}\r\n".encode("latin-1") + body


def read(origin: str, sent: bytes) -> Asked:
    """Read a request back from the bytes sent.

    Returns:
        The request.

    """
    head, _, body = sent.partition(b"\r\n\r\n")
    first, *lines = head.decode("latin-1").split("\r\n")
    method, target, _ = first.split(" ")
    pairs = (line.split(": ", 1) for line in lines)
    return Asked(
        origin, method, target, {name.lower(): value for name, value in pairs}, body
    )


class Lost(io.BytesIO):
    """An answer whose first read finds the host gone."""

    def __init__(self, error: OSError) -> None:
        """Take what the read fails with."""
        super().__init__()
        self.error = error

    @override
    def readline(self, _size: int | None = -1, /) -> bytes:
        """Fail as a connection fails, always."""
        raise self.error


class Wire:
    """The connection's socket: what `http.client` uses of one."""

    def __init__(self, answer: Callable[[bytes], bytes]) -> None:
        """Take what answers the bytes sent."""
        self.answer = answer
        self.sent = b""

    def sendall(self, data: bytes) -> None:
        """Keep what is sent."""
        self.sent += data

    def makefile(self, _mode: str) -> io.BytesIO:
        """Give the answer to read, once the request is sent.

        Returns:
            Its bytes.

        """
        try:
            return io.BytesIO(self.answer(self.sent))
        except OSError as error:
            return Lost(error)

    def close(self) -> None:
        """Close nothing."""


@contextlib.contextmanager
def hosting(host: Callable[[Asked], bytes]) -> Generator[list[Asked]]:
    """Answer every request made in the block from `host`.

    Yields:
        The requests, in order, as they are made.

    """
    made: list[Asked] = []

    def connect(scheme: str) -> Callable[[http.client.HTTPConnection], None]:
        def connected(connection: http.client.HTTPConnection) -> None:
            origin = f"{scheme}://{connection.host}:{connection.port}"

            def answer(sent: bytes) -> bytes:
                made.append(read(origin, sent))
                return host(made[-1])

            connection.__dict__["sock"] = Wire(answer)

        return connected

    with pytest.MonkeyPatch.context() as patched:
        # A proxy of the machine's would be asked in the host's place.
        patched.setattr("urllib.request.getproxies", dict[str, str])
        patched.setattr(http.client.HTTPConnection, "connect", connect("http"))
        patched.setattr(http.client.HTTPSConnection, "connect", connect("https"))
        yield made
