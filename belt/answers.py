"""One HTTP request and its answer, typed, for every module that asks a host.

A module of its own (#3919), since most commands ask no host: `http.client`
and `urllib` load with the commands that do, and with no other.

- `request(url, data=, headers=, method=)`: the one place the canon
  builds a request, for an http or https URL only; any other scheme
  (`file:`, a custom one) is refused by name, never opened (#2177). A
  header value HTTP cannot carry is refused by the header's name: the
  value is not said, since it may be a credential (#3651).
- `urlopen(request, timeout=, opener=)`: one HTTP answer, typed as a
  `Response` (#1682). typeshed types what `OpenerDirector.open` returns
  as `Any`; this is the one place the canon calls it, through urllib's
  default opener or the one a caller hands in (one that never
  redirects). Redirects, proxies and `HTTPError` stay urllib's.
- `answered(request, timeout=, opener=)`: the one reader of a whole
  HTTP answer (#2803), an `Answer` of its status, body and
  Content-Type, whatever the status. urllib wraps only a failure to
  connect or send in its `URLError`: a connection that drops later is
  `http.client`'s own exception, an error answer's body is still to be
  read when `HTTPError` is raised, and a URL nothing can be asked at, the
  caller's or a redirect's, is a `ValueError`. Each is one `NoAnswerError`
  here, so no caller names urllib's exceptions.

Stdlib and the refusal (`belt/findings.py`) only; a module of the belt
package, imported as `from belt import answers` (#2177).
"""

import http.client
import urllib.error
import urllib.request
from http import HTTPStatus
from typing import TYPE_CHECKING, NamedTuple, Protocol, Self, runtime_checkable

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Mapping
    from email.message import Message


class NotAResponseError(findings.RefusedError):
    """An opener answered something that is not an HTTP response.

    A refusal (#2706): its catchers act on it, and one that lets it go
    is ended by the launcher with its words as one finding.
    """


class NotHttpError(NotAResponseError):
    """A request HTTP cannot make: another scheme's, or an unsendable header."""


class NoAnswerError(findings.RefusedError):
    """No whole answer came: no connection, none in time, or one that dropped.

    A refusal, naming the URL and `reason`, the failure's own words. A
    caller that names the request its own way reads `reason` alone.
    """

    def __init__(self, url: str, reason: str) -> None:
        """Name the URL and why nothing whole came back."""
        super().__init__(f"{url}: {reason}")
        self.reason = reason


class Answer(NamedTuple):
    """One whole HTTP answer, whatever its status."""

    status: int
    body: bytes
    # "" when the answer names none.
    content_type: str

    @property
    def ok(self) -> bool:
        """Whether the status is a 2xx."""
        return HTTPStatus.OK <= self.status < HTTPStatus.MULTIPLE_CHOICES


@runtime_checkable
class Response(Protocol):
    """What the canon reads of an HTTP answer: no more."""

    status: int
    headers: Message

    def read(self) -> bytes:
        """Read the body."""
        ...

    def __enter__(self) -> Self:
        """Enter the answer's context, which closes it on leaving."""
        ...

    def __exit__(self, *exc: object) -> None:
        """Close the answer."""
        ...


def sendable(value: str) -> bool:
    """Say whether HTTP can carry a header's value.

    RFC 9110, 5.5: a CR, an LF or a NUL in one is invalid and dangerous.
    `http.client` writes a header in ISO-8859-1, so it takes no character
    past it.

    Returns:
        True when no character is one of those.

    """
    return not any(char in "\r\n\0" or char > "\xff" for char in value)


def request(
    url: str,
    *,
    data: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    method: str | None = None,
) -> urllib.request.Request:
    """Build one request to an http or https URL.

    Returns:
        The request, its scheme one of the two.

    Raises:
        NotHttpError: the URL names any other scheme or is none that reads,
            or a header's value is one HTTP cannot carry, naming the header
            alone.

    """
    given = dict(headers or {})
    for name, value in given.items():
        if not sendable(value):
            raise NotHttpError(f"{url}: the {name} header holds what HTTP cannot carry")
    try:
        match url.partition("://"):
            case "https", "://", rest:
                return urllib.request.Request(
                    f"https://{rest}", data=data, headers=given, method=method
                )
            case "http", "://", rest:
                return urllib.request.Request(
                    f"http://{rest}", data=data, headers=given, method=method
                )
            case _:
                raise NotHttpError(f"{url} is not an http or https URL")
    except ValueError as error:
        raise NotHttpError(f"{url}: {error}") from None


def urlopen(
    request: urllib.request.Request,
    *,
    timeout: float,
    opener: urllib.request.OpenerDirector | None = None,
) -> Response:
    """Make one request through urllib, or through the opener handed in.

    Returns:
        The answer.

    Raises:
        NotAResponseError: what came back is not an HTTP response.

    """
    chosen = urllib.request.build_opener() if opener is None else opener
    answer: object = chosen.open(request, timeout=timeout)
    if not isinstance(answer, Response):
        raise NotAResponseError(
            f"{request.full_url} answered {type(answer).__name__}, not an HTTP response"
        )
    return answer


def _content_type(headers: Message) -> str:
    """Read the Content-Type an answer names.

    Returns:
        It, or "" when the answer names none.

    """
    return headers.get(
        "Content-Type",  # pragma: no mutate -- a message finds a header by its name in any case
        "",
    )


def answered(
    request: urllib.request.Request,
    *,
    timeout: float,
    opener: urllib.request.OpenerDirector | None = None,
) -> Answer:
    """Make one request and read its whole answer, then close it.

    An error status is an answer: urllib raises it with its body unread.
    What is not an HTTP response at all is `urlopen`'s refusal.

    Returns:
        The status, body and Content-Type, whatever the status.

    Raises:
        NoAnswerError: no whole answer came, with the reason.

    """
    try:
        try:
            with urlopen(request, timeout=timeout, opener=opener) as answer:
                return Answer(
                    answer.status, answer.read(), _content_type(answer.headers)
                )
        except urllib.error.HTTPError as error:
            with error:
                return Answer(error.code, error.read(), _content_type(error.headers))
    except urllib.error.URLError as error:
        raise NoAnswerError(request.full_url, str(error.reason)) from error
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise NoAnswerError(request.full_url, str(error)) from error
