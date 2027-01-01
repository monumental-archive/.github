"""gate_cache_prune.py's choice and its reading, on listings nobody wrote (#3908).

- V: whatever a ref holds, what is left is one entry of each set of keys that
  are the same but for what moves, the last part of a key or the last three
  of CodeQL's, and it is the set's last read, the later
  made of two read at once; each other entry is asked to be deleted, once.
- S: given a key just saved, whatever a ref holds, each other entry of that
  key's set is asked to be deleted, once, and nothing else is (#3951).
- R: whatever a host answers, the listing's request or a delete's, the
  command ends in its account or in one refusal, never a traceback, and
  deletes nothing it did not list.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import datetime as dt
import json
import string
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import gate_cache_prune
from tests.support import hosting, prop_http
from tests.support import shared as support
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "gate-cache-prune"
CODEQL = "codeql-overlay-base-database-"
# Few parts and few times, so sets are shared and times are equal; and any text.
# CodeQL's family has its three moving parts, each right or not, and what may
# stand before or after them.
KEY = (
    st.lists(st.sampled_from(["a", "b", ""]), min_size=1, max_size=3).map("-".join)
    | st.text(max_size=6)
    | st
    .tuples(
        st.sampled_from(["2-go", "2-python", ""]),
        st.sampled_from(["a" * 40, "0" * 40, "a" * 39, "A" * 40, ""]),
        st.sampled_from(["1", "2", "\u0661", ""]),
        st.sampled_from(["1", "2", "x", "1\n"]),
    )
    .map("-".join)
    .map(CODEQL.__add__)
    | st.sampled_from([CODEQL, f"{CODEQL}2-go", f"{CODEQL}2-go-"])
)
TIME = st.integers(0, 3).map(
    lambda second: dt.datetime(2026, 12, 31, 0, 0, second, tzinfo=dt.UTC).isoformat()
) | st.datetimes(timezones=st.just(dt.UTC)).map(dt.datetime.isoformat)
ENTRY: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries({
    "key": KEY,
    "size_in_bytes": st.integers(0, 2**40),
    "created_at": TIME,
    "last_accessed_at": TIME,
})


def run(
    host: Callable[[hosting.Asked], bytes], *saved: str
) -> tuple[Ended, list[hosting.Asked]]:
    """Run the command against a host, with the key just saved where given.

    Returns:
        How it ended, and what it asked.

    """
    with pytest.MonkeyPatch.context() as patched, hosting.hosting(host) as asked:
        patched.setenv("GH_TOKEN", support.FAKE_CREDENTIAL)
        patched.setenv("GITHUB_API_URL", "")
        patched.setenv("GITHUB_REPOSITORY", "monumental-archive/example")
        patched.setenv("GITHUB_REF", "refs/heads/main")
        clock = SimpleNamespace(sleep=[].append)
        patched.setattr(gate_cache_prune, "time", clock)
        return ended(TASK, lambda: gate_cache_prune.main(["--", *saved])), asked


def listing(entries: list[dict[str, object]]) -> bytes:
    """Write a page of the listing.

    Returns:
        Its bytes.

    """
    return json.dumps({"actions_caches": entries}).encode()


def moment(entry: dict[str, object]) -> tuple[dt.datetime, dt.datetime]:
    """Read when an entry was last read and when it was made.

    Returns:
        The two times.

    """
    read, made = str(entry["last_accessed_at"]), str(entry["created_at"])
    return dt.datetime.fromisoformat(read), dt.datetime.fromisoformat(made)


def parted(key: str) -> tuple[str, ...]:
    """Take what moves off a key, by the definition.

    Returns:
        What is left and a mark that something moved, or the whole key alone.

    """
    if not key.startswith(CODEQL):
        head, dash, _ = key.rpartition("-")
        return (head, "moved") if dash else (key,)
    head, *moved = key.rsplit("-", 3)
    if [*map(len, moved)][:1] != [40] or not set(moved[0]) <= set("0123456789abcdef"):
        return (key,)
    numbers = all(part and set(part) <= set(string.digits) for part in moved[1:])
    return (head, "moved") if numbers else (key,)


@given(st.lists(ENTRY, max_size=8))
def test_one_entry_of_each_set_is_left(drawn: list[dict[str, object]]) -> None:
    """The last read, and no other of its set; every other set untouched."""
    held = [entry | {"id": at} for at, entry in enumerate(drawn)]

    def host(asked: hosting.Asked) -> bytes:
        if asked.method == "DELETE":
            return hosting.respond(204)
        return hosting.respond(200, listing(held))

    said, asked = run(host)
    assert (said.status, said.err) == (0, "")
    gone = [int(one.target.rpartition("/")[2]) for one in asked[1:]]
    assert len(gone) == len(set(gone))
    left = [entry for entry in held if entry["id"] not in gone]
    for entry in held:
        (kept,) = [
            one for one in left if parted(str(one["key"])) == parted(str(entry["key"]))
        ]
        assert moment(kept) >= moment(entry)


@given(st.lists(ENTRY, max_size=8), KEY)
def test_a_saved_key_alone_is_left_of_its_set(
    drawn: list[dict[str, object]], saved: str
) -> None:
    """Whichever was read last, and whether or not it is listed."""
    held = [entry | {"id": at} for at, entry in enumerate(drawn)]

    def host(asked: hosting.Asked) -> bytes:
        if asked.method == "DELETE":
            return hosting.respond(204)
        return hosting.respond(200, listing(held))

    said, asked = run(host, saved)
    assert (said.status, said.err) == (0, "")
    assert [int(one.target.rpartition("/")[2]) for one in asked[1:]] == [
        entry["id"]
        for entry in held
        if entry["key"] != saved and parted(str(entry["key"])) == parted(saved)
    ]


# A page's entry with a field of any shape, and a document of any.
LOOSE: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "id": st.integers(0, 9) | JSON,
        "key": KEY | JSON,
        "size_in_bytes": st.integers(0, 9) | JSON,
        "created_at": TIME | st.just("2026-12-31T00:00:00") | JSON,
        "last_accessed_at": TIME | st.just("2026-12-31T00:00:00") | JSON,
    },
)
WHOLE: st.SearchStrategy[object] = st.builds(
    dict[str, object].__or__, ENTRY, st.fixed_dictionaries({"id": st.integers(0, 9)})
)
PAGE = (
    st
    .lists(WHOLE | LOOSE, max_size=4)
    .map(lambda entries: {"actions_caches": entries})
    .map(json.dumps)
    .map(str.encode)
    | JSON.map(json.dumps).map(str.encode)
    | st.binary(max_size=20)
)
PAIR = [
    {
        "id": at,
        "key": f"a-{at}",
        "size_in_bytes": 1,
        "created_at": "2026-12-31T00:00:00Z",
        "last_accessed_at": f"2026-12-31T00:00:0{at}Z",
    }
    for at in range(2)
]


@given(prop_http.answers(PAGE), prop_http.answers(st.binary(max_size=20)))
@example(hosting.respond(200, listing(PAIR)), hosting.respond(404))
@example(hosting.respond(200, listing(PAIR)), b"")
@example(hosting.respond(200, listing(PAIR)), hosting.respond(204))
def test_any_answer_is_an_account_or_one_refusal(page: bytes, deleted: bytes) -> None:
    """The account ends in what the ref holds; the refusal has the task's name."""
    said, asked = run(lambda one: deleted if one.method == "DELETE" else page)
    if said.status == 0:
        assert said.err == ""
        last = said.out.removesuffix("\n").rpartition("\n")[2]
        assert last.startswith(f"{TASK}: refs/heads/main holds ")
    else:
        assert said.status == 1
        assert said.err.startswith(f"{TASK}: ")
    listed = page.partition(b"\r\n\r\n")[2]
    for one in asked:
        if one.method == "DELETE":
            assert b'"id": ' + one.target.rpartition("/")[2].encode() in listed
