"""typed_std.py's request, answer and standard input, on any of each.

The properties of `test_typed_std.py`'s fixed rows (#3651):

- V: `request` builds exactly an http or https URL that reads, with
  header values HTTP can carry, and refuses any other as
  `NotHttpError`; a refused header is named, and its value is not said.
- R: `answered` gives an `Answer` or `NoAnswerError`, whatever URL is
  asked and whatever bytes the host sends, redirects included.
- R: `urlopen` refuses what an opener gives that is no response.
- T: `stdin_bytes` gives back the bytes of a descriptor and the text of a
  text stream, and refuses a process that has neither.

`urllib` and `http.client` are the real ones: tests/support/hosting.py
stands in for the connection alone.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import sys
import tempfile
import urllib.request
from typing import override

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, typed_std
from tests.support import hosting, prop_http
from tests.support.outcome import outcome

SCHEME = st.sampled_from(["http", "https", "HTTP", "file", "ftp", ""])
# A host and what follows it: one that reads, and any text at all.
REST = st.sampled_from(["a.invalid/x?y=1", "a.invalid:8", "[", "", "é.invalid/é"])
URL = st.builds(lambda s, r: f"{s}://{r}", SCHEME, REST | st.text(max_size=12))
WHOLE = "https://a.invalid/x"
NAME = st.sampled_from(["Authorization", "User-Agent", "Accept"])
# Any character, those HTTP refuses drawn often.
VALUE = st.text(st.sampled_from("ab \t\r\n\0\xff\u0100") | st.characters(), max_size=8)
HEADERS = st.dictionaries(NAME, VALUE, max_size=3)
DATA = st.none() | st.binary(max_size=8)
METHOD = st.none() | st.sampled_from(["GET", "PUT", "POST", "DELETE"])


def carried(value: str) -> bool:
    """Say whether RFC 9110 and ISO-8859-1 let a header hold a value.

    Returns:
        True when they do.

    """
    try:
        raw = value.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return not set(raw) & set(b"\r\n\0")


# V: what is built is what was given.
@given(st.sampled_from(["http", "https"]), HEADERS, DATA, METHOD)
@example("https", {"Authorization": "Bearer a\nb"}, None, None)
def test_a_request_is_built_or_its_header_named(
    scheme: str, headers: dict[str, str], data: bytes | None, method: str | None
) -> None:
    """Built with each part as given, or the first bad header's name alone."""
    url = f"{scheme}://a.invalid/x"
    bad = [name for name, value in headers.items() if not carried(value)]
    built = outcome(
        lambda: typed_std.request(url, data=data, headers=headers, method=method)
    )
    if isinstance(built, findings.RefusedError):
        assert bad
        assert str(built) == f"{url}: the {bad[0]} header holds what HTTP cannot carry"
        return
    assert not bad
    assert (built.full_url, built.data) == (url, data)
    assert built.get_method() == method or ("GET" if data is None else "POST")
    # urllib keeps a header by its name capitalized.
    kept = {name.capitalize(): value for name, value in headers.items()}
    assert dict(built.header_items()) == kept


@given(URL | st.text(max_size=12))
@example("https://[")
def test_only_an_http_url_is_built(url: str) -> None:
    """Any other text is the one refusal, naming it."""
    built = outcome(lambda: typed_std.request(url))
    if isinstance(built, findings.RefusedError):
        assert isinstance(built, typed_std.NotHttpError)
        assert str(built).startswith(url)
        return
    assert url.startswith(("http://", "https://"))
    assert built.type in {"http", "https"}


# R: whatever is asked and whatever is said.
@given(URL, HEADERS, st.lists(prop_http.answers(st.binary(max_size=20)), max_size=3))
@example(WHOLE, {}, [hosting.respond(302, headers={"Location": "http://["})])
def test_any_answer_is_read_or_refused(
    url: str, headers: dict[str, str], said: list[bytes]
) -> None:
    """A status, a body and a type, or the reason there are none."""
    rest = iter(said)
    with hosting.hosting(lambda _asked: next(rest, b"")):
        asked = outcome(lambda: typed_std.request(url, headers=headers))
        if isinstance(asked, findings.RefusedError):
            return
        got = outcome(lambda: typed_std.answered(asked, timeout=1))
        if isinstance(got, findings.RefusedError):
            assert isinstance(got, typed_std.NoAnswerError)
            assert str(got) == f"{asked.full_url}: {got.reason}"
            return
    assert got.ok == (200 <= got.status < 300)
    assert isinstance(got.body, bytes)
    assert isinstance(got.content_type, str)


class Opener(urllib.request.OpenerDirector):
    """An opener that gives back one value for every request."""

    def __init__(self, value: object) -> None:
        """Take the value."""
        super().__init__()
        self.value = value

    @override
    def open(
        self, fullurl: object, data: object = None, timeout: object = None
    ) -> object:
        """Give the value.

        Returns:
            It.

        """
        del fullurl, data, timeout
        return self.value


@given(st.none() | st.integers() | st.text() | st.binary())
def test_what_is_no_response_is_refused(value: object) -> None:
    """Refused by its type's name, and never read."""
    asked = typed_std.request(WHOLE)
    with pytest.raises(typed_std.NotAResponseError) as refused:
        typed_std.urlopen(asked, timeout=1, opener=Opener(value))
    said = f"{WHOLE} answered {type(value).__name__}, not an HTTP response"
    assert str(refused.value) == said


# T: standard input as it was given.
@given(st.binary(), st.text())
def test_standard_input_reads_back(raw: bytes, text: str) -> None:
    """A descriptor's bytes untouched, a text stream's encoded, none refused."""
    with (
        tempfile.TemporaryFile() as held,
        pytest.MonkeyPatch.context() as patched,
    ):
        held.write(raw)
        held.seek(0)
        with io.TextIOWrapper(held) as stream:
            patched.setattr(sys, "stdin", stream)
            assert typed_std.stdin_bytes() == raw
        patched.setattr(sys, "stdin", io.StringIO(text, newline=""))
        assert typed_std.stdin_bytes() == text.encode()
        patched.setattr(sys, "stdin", None)
        with pytest.raises(findings.RefusedError, match=typed_std.NO_STDIN):
            typed_std.stdin_bytes()
