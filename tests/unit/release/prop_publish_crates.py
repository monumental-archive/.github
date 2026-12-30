"""publish_crates.py's index reading, on any sparse-index answer.

The properties of `test_publish_crates.py`'s fixed rows (#1556),
over generated index files. The fetch is replaced in-process by the
row's answer:

- V: a version present in the crate's index file is published, with
  the checksum its record names; a version absent from it is not;
  where the record sits among the others, and what else they hold,
  moves neither.
- V: the index's status decides first: a 404 is "not published" whatever
  its body, and any status but that and 200, or no answer, is a refusal.
- R: on any 200 body at all — any bytes — the reader answers or
  refuses by name (`findings.RefusedError`); an index it cannot read is never
  "not published", and it never dies with anything else.
- R: `http` gives a status and a body, none where no whole answer came,
  whatever bytes the host sends.
- R: `exchange_token` gives the token the exchange answered, one cargo can
  send, or refuses, and never says it.
- V: a run publishes exactly the crates the index does not hold, by
  excluding the ones it holds; a held crate of other bytes, or any answer
  that cannot be read, publishes nothing; a run with nothing left asks
  for no token.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import crates_index, decoded, findings
from belt.release import publish_crates as publish
from tests.support import hosting, prop_cargo_metadata, prop_http
from tests.support import shared as support
from tests.support.answering import Answer, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    import random
    from collections.abc import Mapping

NAME = "edtf"
UA = "org-release (+https://example.invalid)"
VERSION = st.from_regex(
    r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}(-[a-z0-9.]{1,5})?", fullmatch=True
)
CKSUM = st.from_regex(r"[0-9a-f]{64}", fullmatch=True)
# A record as the index writes one: the fields the reader uses, and
# others it must step over.
Extra = dict[str, bool | int | str | None]
EXTRA: st.SearchStrategy[Extra] = st.dictionaries(
    st.sampled_from(["name", "deps", "features", "yanked", "v", "rust_version"]),
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    max_size=3,
)


def answer(status: int | None, body: bytes) -> publish.Fetch:
    """Make a fetch that answers every request alike.

    Returns:
        The fetch.

    """

    def fetch(
        url: str, headers: Mapping[str, str], data: bytes | None = None
    ) -> publish.Response:
        del url, headers, data
        return publish.Response(status, body)

    return fetch


def read(body: bytes, version: str) -> str | None:
    """Ask for one version against an index file.

    Returns:
        The checksum, or None when not published.

    """
    return publish.published_checksum(NAME, version, UA, answer(200, body))


# V: present means published with its checksum; absent means not.
@given(
    st.dictionaries(VERSION, st.tuples(CKSUM, EXTRA), min_size=1, max_size=6),
    VERSION,
    st.randoms(),
)
def test_present_and_absent(
    records: dict[str, tuple[str, Extra]],
    probe: str,
    shuffle: random.Random,
) -> None:
    """Every recorded version reads its checksum; another reads None."""
    lines: list[str] = []
    for v, (c, extra) in records.items():
        record: dict[str, object] = {**extra, "vers": v, "cksum": c}
        lines.append(json.dumps(record))
    shuffle.shuffle(lines)
    body = ("\n".join(lines) + "\n").encode()
    for version, (cksum, _) in records.items():
        assert read(body, version) == cksum
    if probe not in records:
        assert read(body, probe) is None


# R: any body is answered or refused by name.
@given(st.binary() | st.text().map(str.encode), VERSION)
@example(b"\xff", "1.0.0")
@example(b"{", "1.0.0")
@example(b"[]", "1.0.0")
@example(b'{"vers": "1.0.0"}', "1.0.0")
def test_answers_or_refuses(body: bytes, version: str) -> None:
    """A checksum, None, or the step's own refusal naming the crate."""
    got = outcome(lambda: read(body, version))
    if isinstance(got, findings.RefusedError):
        said = str(got)
    else:
        assert got is None or isinstance(got, str)
        return
    assert NAME in said


# V: the status decides before the body does.
@given(
    st.none() | st.sampled_from([200, 403, 404, 429, 500]) | st.integers(100, 599),
    st.binary(max_size=20) | st.just(b'{"vers": "1.0.0", "cksum": "c"}\n'),
)
def test_the_status_decides(status: int | None, body: bytes) -> None:
    """404 is absent, 200 is read, and nothing else says either."""
    got = outcome(
        lambda: publish.published_checksum(NAME, "1.0.0", UA, answer(status, body))
    )
    if isinstance(got, findings.RefusedError):
        assert status != publish.HTTP_NOT_FOUND
        if status != publish.HTTP_OK:
            shown = "nothing" if status is None else str(status)
            assert f"the crates.io index answered {shown} for {NAME}" in str(got)
        return
    assert status in {publish.HTTP_OK, publish.HTTP_NOT_FOUND}
    if status == publish.HTTP_NOT_FOUND:
        assert got is None


# R: the one HTTP function, over a host's bytes.
@given(
    prop_http.answers(st.binary(max_size=20)),
    st.none() | st.binary(max_size=8),
    st.sampled_from([UA, UA, UA, "a\nb"]),
)
def test_any_host_gives_a_response(said: bytes, data: bytes | None, agent: str) -> None:
    """A status with its body, or neither; a header that cannot be sent asks none."""
    with hosting.hosting(lambda _asked: said) as asked:
        got = outcome(
            lambda: publish.http("https://a.invalid/x", {"User-Agent": agent}, data)
        )
    if isinstance(got, findings.RefusedError):
        assert (agent, asked) == ("a\nb", [])
        return
    assert asked[0].method == ("GET" if data is None else "POST")
    assert asked[0].headers["user-agent"] == UA
    if got.status is None:
        assert got.body == b""


def written(value: object) -> bytes:
    """Write a value as JSON.

    Returns:
        Its bytes.

    """
    return json.dumps(value).encode()


def field_of(body: bytes, key: str) -> str | None:
    """Read a string field of an answer.

    Returns:
        It, or None where the answer has no such string.

    """
    try:
        document = decoded.load_json(body)
    except decoded.UndecodableError:
        return None
    value = document.get(key) if decoded.is_object(document) else None
    return value if isinstance(value, str) else None


SECRET = st.sampled_from(["cio_tp_secret", "", "a\0secret", "secret\n"]) | st.text()


def holding(key: str) -> st.SearchStrategy[bytes]:
    """Draw an answer that should hold a token under `key`.

    Returns:
        Its body.

    """
    held: st.SearchStrategy[object] = st.fixed_dictionaries({key: SECRET})
    shaped: st.SearchStrategy[object] = st.fixed_dictionaries({key: JSON})
    return (held | shaped | JSON).map(written) | st.binary(max_size=12)


STATUS = st.sampled_from([200, 200, 200, 403, None]) | st.integers(200, 599)
ENV = {
    "ORG_USER_AGENT": UA,
    "PIN": "rust@1.99.1",
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://oidc.invalid/t?v=2",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "bearer",
}


# R: a token, or a refusal that says none.
@given(st.tuples(STATUS, holding("value")), st.tuples(STATUS, holding("token")))
@example((200, b'{"value": "j"}'), (200, b'{"token": "a\\u0000secret"}'))
def test_the_exchange_gives_a_token_or_refuses(
    oidc: tuple[int | None, bytes], exchanged: tuple[int | None, bytes]
) -> None:
    """The exchange is asked with the runner's token, and no other."""
    sent: list[tuple[str, bytes | None]] = []

    def fetch(
        url: str, headers: Mapping[str, str], data: bytes | None = None
    ) -> publish.Response:
        del headers
        sent.append((url, data))
        return publish.Response(*(exchanged if url == publish.EXCHANGE else oidc))

    jwt = field_of(oidc[1], "value") if oidc[0] == publish.HTTP_OK else None
    token = field_of(exchanged[1], "token") if exchanged[0] == publish.HTTP_OK else None
    with answering(lambda _call: Answer(), **ENV):
        got = outcome(lambda: publish.exchange_token(UA, fetch))
        if isinstance(got, findings.RefusedError):
            assert jwt is None or not token or not token.isprintable()
            assert "secret" not in str(got)
            return
    assert got == token
    assert got
    assert got.isprintable()
    assert sent[1] == (publish.EXCHANGE, json.dumps({"jwt": jwt}).encode())


# The token a run is handed.
HANDED = support.FAKE_CREDENTIAL
# What the index holds of a crate's version: nothing, these bytes, others,
# or no answer that reads.
HELD = st.sampled_from(["absent", "absent", "same", "same", "other", "unread"])
# cargo's account, each field its own or anything.
PACKAGE: st.SearchStrategy[object] = st.fixed_dictionaries({
    "id": st.sampled_from(["a", "b"]),
    "name": prop_cargo_metadata.NAME | JSON,
    "version": prop_cargo_metadata.VERSION | JSON,
    "publish": st.sampled_from([None, [], ["crates-io"]]) | JSON,
})
TARGET: st.SearchStrategy[object] = st.just("/t")
MEMBERS: st.SearchStrategy[object] = st.just(["a"])
METADATA: st.SearchStrategy[object] = st.fixed_dictionaries({
    "target_directory": TARGET | JSON,
    "workspace_members": MEMBERS | JSON,
    "packages": st.lists(PACKAGE, max_size=3) | JSON,
})


class Release(NamedTuple):
    """The crates one run ships, and what the index holds of each."""

    # Each crate that goes to crates.io and its state, in cargo's order.
    ships: list[tuple[prop_cargo_metadata.Package, str]]

    @property
    def held(self) -> list[str]:
        """The crates the index already holds, by name."""
        return [package.name for package, state in self.ships if state != "absent"]

    @property
    def states(self) -> set[str]:
        """Every state among them."""
        return {state for _, state in self.ships}

    def fetch(
        self, url: str, headers: Mapping[str, str], data: bytes | None = None
    ) -> publish.Response:
        """Answer the index, or a token endpoint for any other address.

        Returns:
            The answer.

        """
        del headers, data
        if not url.startswith(f"{crates_index.INDEX}/"):
            said = {"value": "jwt", "token": HANDED}
            return publish.Response(200, written(said))
        records = []
        for package, state in self.ships:
            if url != crates_index.index_url(package.name):
                continue
            if state == "unread":
                return publish.Response(500, b"")
            if state != "absent":
                packed = package.spec if state == "same" else "other bytes"
                cksum = hashlib.sha256(packed.encode()).hexdigest()
                records.append(written({"vers": package.version, "cksum": cksum}))
        return publish.Response(200, b"\n".join(records))


def released(workspace: prop_cargo_metadata.Workspace, states: list[str]) -> Release:
    """Give each crate a workspace ships a state.

    Returns:
        The release.

    """
    ships = [
        package
        for package in workspace.members
        if package.publish is None or "crates-io" in package.publish
    ]
    return Release(list(zip(ships, states, strict=False)))


# V: what is published is what the index does not hold.
@given(
    prop_cargo_metadata.WORKSPACES,
    # One for each package a workspace can have.
    st.lists(HELD, min_size=5, max_size=5),
    st.sampled_from([0, 0, 0, 101]),
    st.sampled_from([0, 101]),
)
def test_a_run_publishes_what_the_index_does_not_hold(
    workspace: prop_cargo_metadata.Workspace,
    states: list[str],
    packaged: int,
    published: int,
) -> None:
    """The held ones are packaged, compared and excluded, and no others."""
    release = released(workspace, states)
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        crates = Path(tmp) / "package"
        crates.mkdir()
        for package, _ in release.ships:
            path = crates / f"{package.name}-{package.version}.crate"
            path.write_text(package.spec)
        answers = {
            "metadata": Answer(
                0, written(workspace.document() | {"target_directory": tmp})
            ),
            "package": Answer(packaged),
            "publish": Answer(published),
        }
        patched.setattr(publish, "http", release.fetch)
        with answering(lambda call: answers[call.argv[1]], **ENV) as tools:
            try:
                status = publish.main([])
            except* findings.RefusedError:
                status = None
    runs = {call.argv[1]: call for call in tools.calls}
    if "unread" in release.states:
        assert (status, list(runs)) == (None, ["metadata"])
        return
    held = release.held
    assert ("package" in runs) == bool(held)
    if held:
        assert runs["package"].argv[4:] == flagged("-p", held)
    refused = bool(held) and (packaged != 0 or "other" in release.states)
    assert (status is None) == refused
    assert ("publish" in runs) == (not refused and len(held) < len(release.ships))
    if "publish" in runs:
        assert runs["publish"].argv[5:] == flagged("--exclude", held)
        assert runs["publish"].env.get("CARGO_REGISTRY_TOKEN") == HANDED
        assert status == published
        masked = f"::add-mask::{HANDED}"
        assert tools.out.count(HANDED) == tools.out.count(masked) == 1


def flagged(flag: str, names: list[str]) -> list[str]:
    """Put a flag before each name.

    Returns:
        The words.

    """
    return [word for name in names for word in (flag, name)]


@given(
    (METADATA | JSON).map(written) | st.binary(max_size=12),
    st.sampled_from([0, 0, 101]),
)
def test_any_metadata_is_read_or_refused(said: bytes, status: int) -> None:
    """A workspace, or cargo's own status or the reader's words."""
    with answering(lambda _call: Answer(status, said), **ENV):
        got = outcome(publish.workspace)
    if isinstance(got, findings.RefusedError):
        assert not status or got.status == status
        return
    assert status == 0
    named = field_of(said, "target_directory")
    assert named is not None
    assert got[0] == Path(named)
