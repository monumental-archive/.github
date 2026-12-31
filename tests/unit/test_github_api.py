"""Rows for belt/github_api.py: how GitHub is asked, whoever asks (#3908).

Each caller's own rows hold its path, its method and what it makes of the
answer: tests/unit/test_standing_issue.py, tests/unit/test_gate_cache_prune.py.
"""

from typing import TYPE_CHECKING

import pytest

from belt import github_api, typed_std
from tests.support import hosting
from tests.support import shared as support

if TYPE_CHECKING:
    import urllib.request

TOKEN = support.FAKE_CREDENTIAL


@pytest.mark.parametrize(
    ("given", "origin", "target"),
    [
        (None, "https://api.github.com:443", "/a/b?c=d"),
        ("", "https://api.github.com:443", "/a/b?c=d"),
        ("https://ghe.example/X/", "https://ghe.example:443", "/X/a/b?c=d"),
    ],
)
@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_github_is_asked_as_its_api_is(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    given: str | None,
    origin: str,
    target: str,
) -> None:
    """GITHUB_API_URL or GitHub's own, the media type, the version, the token."""
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    if given is not None:
        monkeypatch.setenv("GITHUB_API_URL", given)
    with hosting.hosting(lambda _: hosting.respond(500, b"down")) as asked:
        answer = github_api.answered(method, "a/b?c=d", token=TOKEN)
    assert (answer.status, answer.body) == (500, b"down")
    [one] = asked
    assert (one.origin, one.method, one.target) == (origin, method, target)
    assert one.headers["accept"] == "application/vnd.github+json"
    assert one.headers["x-github-api-version"] == "2022-11-28"
    assert one.headers["authorization"] == f"Bearer {TOKEN}"


def test_the_token_follows_no_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    """A log is kept on another host, which is asked for it without the token."""
    monkeypatch.setenv("GITHUB_API_URL", "https://api.example.test")

    def host(asked: hosting.Asked) -> bytes:
        if asked.target == "/log":
            return hosting.respond(302, headers={"Location": "https://blob.test/x"})
        return hosting.respond(200, b"kept")

    with hosting.hosting(host) as asked:
        assert github_api.answered("GET", "log", token=TOKEN).body == b"kept"
    first, second = asked
    assert "authorization" in first.headers
    assert second.origin == "https://blob.test:443"
    assert "authorization" not in second.headers


def test_an_answer_is_waited_for_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    """A host that never answers does not hold the job."""
    waits: list[float] = []

    def answered(_: urllib.request.Request, *, timeout: float) -> typed_std.Answer:
        waits.append(timeout)
        return typed_std.Answer(200, b"", "")

    monkeypatch.setattr(typed_std, "answered", answered)
    github_api.answered("GET", "a", token=TOKEN)
    assert waits == [60]
