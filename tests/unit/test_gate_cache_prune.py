"""Rows for belt/gate_cache_prune.py: what a push deletes, and what it says (#3908).

Each row runs the command against a host that lists and deletes entries as
GitHub does (tests/support/hosting.py: the real urllib and `http.client`, over
a connection answered here), and ends it as the launcher does.
"""

import datetime as dt
import json
import urllib.parse
import urllib.request
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import gate_cache_prune, launcher, typed_std
from tests.support import hosting
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

TASK = "gate-cache-prune"
MAIN = "refs/heads/main"
API = "https://api.example.test"
CACHES = "/repos/monumental-archive/example/actions/caches"
MIB = 2**20
NONE: list[str] = []


def stamp(minute: int) -> str:
    """Write a minute of one day as GitHub does.

    Returns:
        The time.

    """
    made = dt.datetime(2026, 12, 31, tzinfo=dt.UTC) + dt.timedelta(minutes=minute)
    return made.isoformat().replace("+00:00", "Z")


class Held(NamedTuple):
    """One entry the host has: when it was made and last read, in minutes."""

    key: str
    made: int
    read: int
    size: int = MIB


class Forge:
    """GitHub's caches of one repository, listed in pages and deleted by id."""

    def __init__(self) -> None:
        """Hold nothing, and answer everything as it should be."""
        self.held: dict[int, Held] = {}
        self.said: dict[tuple[str, str], bytes] = {}
        self.asked: list[hosting.Asked] = []
        self.pauses: list[float] = []

    def holds(self, *entries: Held) -> None:
        """Put entries on the ref, each with the next id."""
        self.held = dict(enumerate(entries, start=1))

    def keys(self) -> list[str]:
        """Read what is left.

        Returns:
            Each entry's key.

        """
        return [entry.key for entry in self.held.values()]

    def answer(self, asked: hosting.Asked) -> bytes:
        """Answer one request, as planted for its path or as GitHub does.

        Returns:
            The bytes sent.

        """
        path, _, query = asked.target.partition("?")
        given = dict(urllib.parse.parse_qsl(query))
        about = given.get("page") or path.rpartition("/")[2]
        planted = self.said.get((asked.method, about))
        if planted is not None:
            return planted
        if asked.method == "DELETE":
            del self.held[int(about)]
            return hosting.respond(204)
        assert (path, given["ref"]) == (CACHES, MAIN)
        assert (given["sort"], given["direction"]) == ("created_at", "asc")
        size = int(given["per_page"])
        start = (int(given["page"]) - 1) * size
        oldest = sorted(self.held.items(), key=lambda item: item[1].made)
        listed = [
            {
                "id": number,
                "key": entry.key,
                "size_in_bytes": entry.size,
                "created_at": stamp(entry.made),
                "last_accessed_at": stamp(entry.read),
            }
            for number, entry in oldest[start : start + size]
        ]
        return hosting.respond(200, json.dumps({"actions_caches": listed}).encode())


@pytest.fixture
def forge(
    monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Generator[Forge]:
    """Stand a host in for GitHub, and give the command its job's environment.

    Yields:
        The host.

    """
    as_task(TASK)
    monkeypatch.setenv("GH_TOKEN", support.FAKE_CREDENTIAL)
    monkeypatch.setenv("GITHUB_API_URL", f"{API}/")
    monkeypatch.setenv("GITHUB_REPOSITORY", "monumental-archive/example")
    monkeypatch.setenv("GITHUB_REF", MAIN)
    host = Forge()
    clock = SimpleNamespace(sleep=host.pauses.append)
    monkeypatch.setattr(gate_cache_prune, "time", clock)
    with hosting.hosting(host.answer) as asked:
        host.asked = asked
        yield host


def pruned(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command.

    Returns:
        Its status, and the lines of both streams.

    """
    status = launcher.ended(lambda: gate_cache_prune.main([]))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


# Of the entries whose keys differ in the last part alone, one stays.
def test_the_entry_read_longer_ago_is_deleted(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The regression line: a replaced entry goes, and is said with its size."""
    forge.holds(
        Held("gate-cargo-a-old", 1, 5, 3 * MIB // 2),
        Held("gate-cargo-a-new", 6, 6, 1024 * MIB),
    )
    assert pruned(capfd) == (
        0,
        [
            f"{TASK}: deleted gate-cargo-a-old, 1.50 MiB",
            f"{TASK}: {MAIN} holds 1 entries, 1.00 GiB, after 1 replaced",
        ],
        NONE,
    )
    assert forge.keys() == ["gate-cargo-a-new"]


def test_the_entry_read_last_is_kept_where_a_newer_one_was_made(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A push that went back to an earlier lock reads the older entry."""
    forge.holds(Held("go-new", 6, 6), Held("go-old", 1, 9), Held("go-mid", 3, 4))
    assert pruned(capfd)[0] == 0
    assert forge.keys() == ["go-old"]


def test_of_two_read_at_once_the_later_made_is_kept(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Whichever order they are held in."""
    forge.holds(
        Held("a-new", 6, 9),
        Held("a-old", 1, 9),
        Held("b-old", 1, 9),
        Held("b-new", 6, 9),
    )
    assert pruned(capfd)[0] == 0
    assert forge.keys() == ["a-new", "b-new"]


def test_two_compilers_builds_of_one_row_are_both_kept(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Their keys part before the last `-`, so neither replaced the other."""
    held = ["gate-cargo-test-1-aaaa-x", "gate-cargo-test-1-bbbb-x"]
    forge.holds(*(Held(key, at, at) for at, key in enumerate(held)))
    assert pruned(capfd) == (
        0,
        [f"{TASK}: {MAIN} holds 2 entries, 0.00 GiB, after 0 replaced"],
        NONE,
    )
    assert forge.keys() == held
    assert {one.method for one in forge.asked} == {"GET"}


def test_a_key_of_one_part_is_a_set_of_its_own(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two such keys share nothing, and neither is another's earlier part."""
    held = ["linux", "windows", "linux-aaaa"]
    forge.holds(*(Held(key, at, at) for at, key in enumerate(held)))
    assert pruned(capfd)[0] == 0
    assert forge.keys() == held


@pytest.mark.parametrize(("count", "pages"), [(99, 1), (100, 2), (101, 2), (200, 3)])
def test_every_page_is_read(
    forge: Forge, capfd: pytest.CaptureFixture[str], count: int, pages: int
) -> None:
    """The listing's last entry replaced its first; a full page has a next."""
    alone = [Held(f"row{at}-x", at, at) for at in range(1, count - 1)]
    forge.holds(Held("a-old", 0, 0), *alone, Held("a-new", count, count))
    assert pruned(capfd)[0] == 0
    assert forge.keys() == [*(entry.key for entry in alone), "a-new"]
    assert [one.method for one in forge.asked] == ["GET"] * pages + ["DELETE"]


# What GitHub answers a delete.
def test_an_entry_already_gone_is_no_failure(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """GitHub ejected it since it was listed: the next one is still deleted."""
    forge.holds(Held("a-1", 1, 1), Held("a-2", 2, 2), Held("a-3", 3, 3))
    forge.said["DELETE", "1"] = hosting.respond(404, b"Not Found")
    status, out, err = pruned(capfd)
    assert (status, err) == (0, NONE)
    assert out == [
        f"{TASK}: a-1 was already gone",
        f"{TASK}: deleted a-2, 1.00 MiB",
        f"{TASK}: {MAIN} holds 1 entries, 0.00 GiB, after 2 replaced",
    ]


def test_an_entry_github_does_not_delete_is_a_refusal(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named by its key, with what GitHub said."""
    forge.holds(Held("a-1", 1, 1), Held("a-2", 2, 2))
    forge.said["DELETE", "1"] = hosting.respond(500, b"down\nfor now")
    assert pruned(capfd) == (
        1,
        NONE,
        [
            f"{TASK}: a-1 was not deleted: GitHub answered HTTP 500",
            "  down",
            "  for now",
        ],
    )


def test_a_delete_with_no_answer_is_a_refusal(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named by its key, with why nothing came."""
    forge.holds(Held("a-1", 1, 1), Held("a-2", 2, 2))
    forge.said["DELETE", "1"] = b""
    status, out, err = pruned(capfd)
    assert (status, out) == (1, NONE)
    assert err == [
        f"{TASK}: a-1 was not deleted: Remote end closed connection without response"
    ]


def test_a_pause_follows_each_delete(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """A second, which GitHub asks of a client that deletes many."""
    forge.holds(Held("a-1", 1, 1), Held("a-2", 2, 2), Held("a-3", 3, 3))
    assert pruned(capfd)[0] == 0
    assert forge.pauses == [1, 1]


# What GitHub answers the listing.
def test_a_page_github_does_not_list_is_a_refusal(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing is deleted on half a listing."""
    forge.holds(*(Held("a-x", at, at) for at in range(100)))
    forge.said["GET", "2"] = hosting.respond(403, b"no")
    assert pruned(capfd) == (
        1,
        NONE,
        [
            f"{TASK}: page 2 of the cache entries on {MAIN}: GitHub answered HTTP 403",
            "  no",
        ],
    )
    assert len(forge.held) == 100


GOOD = {
    "id": 1,
    "key": "a-1",
    "size_in_bytes": 1,
    "created_at": stamp(1),
    "last_accessed_at": stamp(1),
}


@pytest.mark.parametrize(
    ("document", "why"),
    [
        ([], "the answer is not an object"),
        ({}, "actions_caches is not a list"),
        ({"actions_caches": [GOOD, 7]}, "actions_caches[1] is not an object"),
        *(
            ({"actions_caches": [GOOD | {name: value}]}, f"actions_caches[0].{why}")
            for name, value, why in (
                ("id", "1", "id is not an integer"),
                ("key", 1, "key is not a string"),
                ("size_in_bytes", None, "size_in_bytes is not an integer"),
                ("created_at", 1, "created_at is not a string"),
                ("last_accessed_at", 1, "last_accessed_at is not a string"),
                ("created_at", "soon", "created_at is no time: 'soon'"),
                (
                    "last_accessed_at",
                    "2026-12-31T00:00:00",
                    "last_accessed_at names no offset: '2026-12-31T00:00:00'",
                ),
            )
        ),
    ],
)
def test_a_listing_that_is_not_githubs_is_a_refusal(
    forge: Forge, capfd: pytest.CaptureFixture[str], document: object, why: str
) -> None:
    """The page and the place in it are named."""
    forge.said["GET", "1"] = hosting.respond(200, json.dumps(document).encode())
    assert pruned(capfd) == (
        1,
        NONE,
        [f"{TASK}: page 1 of the cache entries on {MAIN}: {why}"],
    )


# How GitHub is asked.
def test_github_is_asked_as_its_api_is(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The API's address, media type, version and token, on both requests."""
    forge.holds(Held("a-1", 1, 1), Held("a-2", 2, 2))
    assert pruned(capfd)[0] == 0
    listing, deletion = forge.asked
    query = "ref=refs%2Fheads%2Fmain&sort=created_at&direction=asc&per_page=100&page=1"
    assert (listing.method, listing.target) == ("GET", f"{CACHES}?{query}")
    assert (deletion.method, deletion.target) == ("DELETE", f"{CACHES}/1")
    for one in forge.asked:
        assert one.origin == f"{API}:443"
        assert one.headers["accept"] == "application/vnd.github+json"
        assert one.headers["x-github-api-version"] == "2022-11-28"
        assert one.headers["authorization"] == f"Bearer {support.FAKE_CREDENTIAL}"


@pytest.mark.parametrize("unset", ["", None])
def test_the_api_is_githubs_own_where_none_is_named(
    forge: Forge,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    unset: str | None,
) -> None:
    """GITHUB_API_URL unset or empty."""
    monkeypatch.delenv("GITHUB_API_URL")
    if unset is not None:
        monkeypatch.setenv("GITHUB_API_URL", unset)
    assert pruned(capfd)[0] == 0
    assert [one.origin for one in forge.asked] == ["https://api.github.com:443"]


def test_the_token_follows_no_redirect(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Another host is asked for the page without it."""
    elsewhere = "https://elsewhere.example.test/x?page=away"
    forge.said["GET", "1"] = hosting.respond(302, headers={"Location": elsewhere})
    forge.said["GET", "away"] = hosting.respond(200, b'{"actions_caches": []}')
    assert pruned(capfd)[0] == 0
    first, second = forge.asked
    assert "authorization" in first.headers
    assert second.origin == "https://elsewhere.example.test:443"
    assert "authorization" not in second.headers


@pytest.mark.parametrize("name", ["GH_TOKEN", "GITHUB_REPOSITORY", "GITHUB_REF"])
def test_an_input_not_set_is_a_refusal(
    forge: Forge,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """By its name, with nothing asked."""
    monkeypatch.delenv(name)
    assert pruned(capfd) == (1, NONE, [f"{TASK}: {name} must be set"])
    assert forge.asked == []


def test_a_request_waits_a_minute_and_no_longer(
    forge: Forge, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host that never answers does not hold the job."""
    waits: list[float] = []

    def answered(_: urllib.request.Request, *, timeout: float) -> typed_std.Answer:
        waits.append(timeout)
        return typed_std.Answer(200, b'{"actions_caches": []}', "")

    monkeypatch.setattr(typed_std, "answered", answered)
    assert pruned(capfd)[0] == 0
    assert (waits, forge.asked) == ([60], [])
