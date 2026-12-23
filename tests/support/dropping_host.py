"""A host that drops the connection, for the rows of each HTTP reader (#2803).

urllib wraps only a failure to connect or send in its `URLError`. A
connection that ends later reaches the caller as `http.client`'s own
exceptions, so the one reader (`typed_std.answered`) and each of its callers have a
row per place it can end. A path is read by how it begins, so a caller
that appends its own still names the place:

- `/hangup`: closed unanswered (`RemoteDisconnected`);
- `/cut`: a 200 closed one byte short of the body it announced
  (`IncompleteRead`);
- `/refused/cut`: the same on a 500, whose body is the error's to read.
"""

import contextlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Generator

BODY = b"{}"


class Dropping(BaseHTTPRequestHandler):
    """Drop each request at the place its path names."""

    @override
    def log_message(self, *_: object) -> None:
        """Keep the test output clean."""

    def drop(self) -> None:
        """Answer as much as the path says, then close."""
        if self.path.startswith("/hangup"):
            return
        self.send_response(500 if self.path.startswith("/refused") else 200)
        self.send_header("Content-Length", str(len(BODY) + 1))
        self.end_headers()
        self.wfile.write(BODY)

    def do_GET(self) -> None:
        """Drop a read."""
        self.drop()

    def do_POST(self) -> None:
        """Drop a write."""
        self.drop()


@contextlib.contextmanager
def serving() -> Generator[str]:
    """Serve the dropping host on this machine.

    Yields:
        Its http origin.

    """
    with ThreadingHTTPServer(("127.0.0.1", 0), Dropping) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
