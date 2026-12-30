"""What mint_doi.py reads and renders, on any CITATION.cff and value.

The properties of `test_mint_doi.py`'s fixed rows (#1556):

- R: `read_citation` answers on any text at all, and `licence_ids` on
  any licence line answers or refuses by name (`findings.RefusedError`); neither
  dies with anything else.
- T: an author and a concept DOI written in the generator's format are
  read back as written, whatever other lines surround them.
- V: `licence_ids` is order-insensitive: an expression and any
  reordering of its ids are accepted together or refused together, and
  when accepted they name the same ids.
- I: `compact` of what `compact` wrote, parsed back, is the same text,
  and parses back to the value it rendered.
- R: each reader of an answer of Zenodo's (`loaded` and the narrowing
  ones, `deposition`, `rights_ids`, `Mint.oracle`, `Mint.read_listing`)
  gives what the answer holds or refuses it by name, on any answer.
- V: `Zenodo.public`, and `status` for the transient answers alone, ask
  until an answer that is not retried, six times at most and never again
  past two minutes, and give the last.
- V: a run, with any one place answering anything, ends in a DOI or in a
  refusal; it publishes once at most, creates one deposition at most,
  creates none where the version is published already or a submitted
  deposition bears the title, deletes only unsubmitted drafts of the
  concept, and sends no token on a public read.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import functools
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import citation, decoded, findings
from belt.release import mint_doi as mint
from tests.support import hosting, prop_http
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

SPDX = st.from_regex(r"[A-Za-z0-9.+-]{1,12}", fullmatch=True)
# An id-shaped word, or one of the words the expression may not hold.
WORD = SPDX | st.sampled_from(["WITH", "OR", "AND", "or", "(MIT", "MIT)", "a/b"])
JOIN = st.sampled_from(["OR", "AND"])
NAME = st.from_regex(r"[A-Za-z][A-Za-z' -]{0,12}[A-Za-z]", fullmatch=True)
DOI = st.from_regex(r"10\.[0-9]{4,5}/zenodo\.[0-9]{1,9}", fullmatch=True)
NOISE = st.lists(
    st.text(st.characters(exclude_characters="\n\r"), max_size=20), max_size=4
)
# Two ids, to be reordered.
TWO_IDS = ["MIT", "Apache-2.0"]


def ids_or_refusal(licence: str) -> list[str] | None:
    """Read a licence line's ids.

    Returns:
        The ids, or None when refused, by a refusal that names the line.

    """
    got = outcome(lambda: mint.licence_ids(licence))
    if isinstance(got, findings.RefusedError):
        assert str(got).startswith(f"CITATION.cff license '{licence}' ")
        return None
    return got


# R: the citation readers answer, or refuse by name, on anything.
@given(st.text())
def test_read_citation_answers(text: str) -> None:
    """Any text: three fields, never a raise."""
    cite = citation.read_citation(text)
    assert isinstance(cite.licence, str)
    assert isinstance(cite.concept_doi, str | None)


@given(st.text())
@example("MIT WITH")
@example("")
def test_licence_ids_answers_or_refuses(licence: str) -> None:
    """Any licence line: ids, or the step's own refusal."""
    ids = ids_or_refusal(licence)
    if ids is not None:
        assert ids


# T: what the generator writes, the reader reads.
@given(NAME, NAME, DOI, NOISE, NOISE)
def test_author_and_concept(
    family: str, given_: str, doi: str, before: list[str], after: list[str]
) -> None:
    """An author block and an identifiers block read back as written."""
    lines = [
        "cff-version: 1.2.0",
        "authors:",
        f'  - family-names: "{family}"',
        f'    given-names: "{given_}"',
        "identifiers:",
        "  - type: doi",
        f"    value: {doi}",
    ]
    text = "\n".join([
        *[n for n in before if "value:" not in n and not n.startswith("identif")],
        *lines,
        *after,
    ])
    cite = citation.read_citation(text)
    assert f"{family}, {given_}" in cite.creators
    assert cite.concept_doi == doi


# V: reordering the ids moves nothing but their order.
@given(st.lists(WORD, min_size=1, max_size=4), st.data())
@example(TWO_IDS, None)
def test_order_insensitive(words: list[str], data: st.DataObject | None) -> None:
    """Same verdict, same ids, whatever order the ids are in."""
    joins = (
        data.draw(st.lists(JOIN, min_size=len(words) - 1, max_size=len(words) - 1))
        if data
        else ["OR"] * (len(words) - 1)
    )
    moved = data.draw(st.permutations(words)) if data else list(reversed(words))

    def expression(ids: list[str]) -> str:
        parts = [ids[0]]
        for join, word in zip(joins, ids[1:], strict=True):
            parts += [join, word]
        return " ".join(parts)

    first, second = (
        ids_or_refusal(expression(words)),
        ids_or_refusal(expression(moved)),
    )
    assert (first is None) == (second is None), (words, moved)
    if first is not None and second is not None:
        sorted_first: list[str] = sorted(first)
        assert sorted_first == sorted(second)
        assert first == [w.lower() for w in words]


# I and T: compacting twice is compacting once, and reads back.
@given(JSON)
def test_compact_twice(value: object) -> None:
    """compact(parse(compact(v))) == compact(v), and parses to v."""
    once = mint.compact(value)
    assert mint.compact(decoded.load_json(once.encode())) == once
    assert decoded.load_json(once.encode()) == value


def written(value: object) -> bytes:
    """Write a value as JSON.

    Returns:
        Its bytes.

    """
    return json.dumps(value).encode()


ANY = JSON.map(written) | st.binary(max_size=12)


# R: the narrowing readers, over one value.
@given(ANY)
def test_an_answer_is_narrowed_or_refused(raw: bytes) -> None:
    """Exactly one of the three shapes is a value's, or none is."""
    value = outcome(lambda: mint.loaded(raw, "the answer"))
    if isinstance(value, findings.RefusedError):
        assert str(value).startswith("the answer is not JSON: ")
        return
    shapes: list[tuple[type[object], Callable[[object, str], object]]] = [
        (dict, mint.an_object),
        (str, mint.a_string),
        (list, mint.a_list),
    ]
    for kind, narrow in shapes:
        got = outcome(functools.partial(narrow, value, "it"))
        if isinstance(value, kind):
            assert got == value
        else:
            assert isinstance(got, findings.RefusedError)
            assert str(got).startswith("it is not a")


URL = st.just("https://zenodo.invalid/x")
LINKS: st.SearchStrategy[object] = st.fixed_dictionaries(
    {}, optional=dict.fromkeys(("self", "bucket", "publish"), URL | JSON)
)
AN_ID: st.SearchStrategy[object] = st.integers(1) | st.text(max_size=4) | JSON
FILES: st.SearchStrategy[object] = st.lists(
    st.fixed_dictionaries({}, optional={"id": AN_ID}) | JSON, max_size=3
)
DEPOSITION: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"id": AN_ID, "links": LINKS}, optional={"files": FILES | JSON}
)
FULL: st.SearchStrategy[object] = st.fixed_dictionaries({
    "id": st.integers(1),
    "links": st.fixed_dictionaries(dict.fromkeys(("self", "bucket", "publish"), URL)),
    "files": st.lists(st.fixed_dictionaries({"id": st.integers(1)}), max_size=2),
})


@given(FULL | DEPOSITION | JSON)
def test_a_deposition_is_read_or_refused(value: object) -> None:
    """Every part is the answer's own, and a missing one is named."""
    got = outcome(lambda: mint.deposition(written(value), "the draft"))
    if isinstance(got, findings.RefusedError):
        assert "the draft" in str(got)
        return
    held = decoded.as_object(value, "the draft")
    links = decoded.as_object(held["links"], "its links")
    assert (got.self_url, got.bucket, got.publish) == (
        links["self"],
        links["bucket"],
        links["publish"],
    )
    assert got.id == mint.rendered(held["id"])
    assert len(got.files) == len(decoded.as_array(held.get("files") or [], "files"))


RIGHTS: st.SearchStrategy[object] = st.lists(
    st.fixed_dictionaries({"id": st.sampled_from(["mit", "0bsd"])}), max_size=3
)
RECORD: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={"metadata": st.fixed_dictionaries({"rights": RIGHTS | JSON}) | JSON},
)


@given(RECORD | JSON)
def test_a_record_s_licences_are_read_or_refused(value: object) -> None:
    """The ids in the record's order, each as the record has it."""
    got = outcome(lambda: mint.rights_ids(value, "the record"))
    if isinstance(got, findings.RefusedError):
        assert "the record" in str(got)
        return
    metadata = decoded.as_object(decoded.as_object(value, "it")["metadata"], "it")
    rights = decoded.as_array(metadata["rights"], "its rights")
    ids = [decoded.as_object(right, "a right")["id"] for right in rights]
    assert decoded.load_json(got.encode()) == ids


@given(DOI | st.text())
def test_a_concept_s_record_is_its_last_number(doi: str) -> None:
    """The digits after the last dot, or a refusal naming the DOI."""
    last = doi.rpartition(".")[2]
    got = outcome(lambda: mint.Mint.concept_record(doi))
    if last.isascii() and last.isdigit():
        assert got == last
    else:
        assert isinstance(got, findings.RefusedError)
        assert f"'{doi}'" in str(got)


@dataclass
class Clock:
    """The step's `time`: a sleep moves it on, and so does each reading."""

    lag: float = 0.0
    now: float = 0.0
    pauses: list[float] = field(default_factory=list[float])

    def monotonic(self) -> float:
        """Read the clock.

        Returns:
            The time so far.

        """
        self.now += self.lag
        return self.now

    def sleep(self, seconds: float) -> None:
        """Keep the pause, and move on by it."""
        self.pauses.append(seconds)
        self.now += seconds


BASE = "https://zenodo.invalid"


def client(*ids: str, version: str = "1.0.0") -> mint.Mint:
    """Make a step's client of the host.

    Returns:
        It, for repository `o/r`.

    """
    return mint.Mint(
        env={},
        zenodo=mint.Zenodo(BASE, "secret", "agent"),
        version=version,
        tag=f"v{version}",
        repo="o/r",
        summary="summary",
        ids=list(ids),
    )


# V: what is retried, how often, and what comes back.
@given(
    st.lists(st.none() | prop_http.STATUS, max_size=7),
    st.sampled_from([0.0, 0.0, 30.0, 200.0]),
    st.sampled_from(["all", "transient"]),
)
def test_the_retries_end(statuses: list[int | None], lag: float, retried: str) -> None:
    """The first answer not retried, or the last try's, whatever it is."""
    said = iter(statuses)
    seen: list[int | None] = []

    def host(_asked: hosting.Asked) -> bytes:
        seen.append(next(said, 200))
        return b"" if seen[-1] is None else hosting.respond(seen[-1])

    def again(status: int | None) -> bool:
        if status is None:
            return True
        return status in mint.TRANSIENT if retried == "transient" else status >= 400

    clock = Clock(lag)
    zenodo = mint.Zenodo(BASE, "secret", "agent")
    got: object
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _call: Answer()),
        hosting.hosting(host),
    ):
        patched.setattr(mint, "time", clock)
        ask = zenodo.status if retried == "transient" else zenodo.public
        try:
            got = ask(f"{BASE}/x")
        except mint.HttpError as error:
            got = str(error)
    last = seen[-1]
    if last is None:
        assert got == f"GET {BASE}/x: Remote end closed connection without response"
    elif retried == "transient":
        assert got == last
    else:
        assert got == (b"" if last < 300 else f"GET {BASE}/x: HTTP {last}")
    assert all(again(status) for status in seen[:-1])
    assert len(seen) <= mint.RETRIES + 1
    assert clock.pauses == [2.0**n for n in range(len(seen) - 1)]
    if not lag and len(seen) <= mint.RETRIES:
        assert not again(last)


LATEST: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"id": AN_ID},
    optional={
        "doi": DOI | JSON,
        "conceptdoi": DOI | JSON,
        "metadata": st.fixed_dictionaries({"version": st.just("1.0.0") | JSON}) | JSON,
    },
)


# R: the oracle and the listing.
@given(
    prop_http.served((LATEST | JSON).map(written)) | prop_http.answers(ANY),
)
def test_the_oracle_answers_a_record_or_none(said: bytes) -> None:
    """What the record holds, a default for what it lacks, never a raise."""
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _call: Answer()),
        hosting.hosting(lambda _asked: said),
    ):
        patched.setattr(mint, "time", Clock())
        latest = client().oracle("7")
    if latest is None:
        return
    assert latest.version
    assert latest.concept


# The most pages a listing is read to, for this property.
BOUND = 3


@given(
    st.lists(
        st.integers(0, 3).map(lambda short: mint.LISTING_PAGE * (short == 0) + short),
        max_size=BOUND,
    ),
    st.none() | prop_http.answers(ANY),
)
def test_a_listing_is_read_whole_or_refused(
    pages: list[int], broken: bytes | None
) -> None:
    """Every entry of every page to the first short one, or a refusal."""
    entries = [
        [{"title": f"{number}.{at}"} for at in range(size)]
        for number, size in enumerate(pages)
    ]

    def host(asked: hosting.Asked) -> bytes:
        page = int(asked.target.rpartition("=")[2])
        if page <= len(entries):
            return hosting.respond(200, written(entries[page - 1]))
        return broken or hosting.respond(200, b"[]")

    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _call: Answer()),
        hosting.hosting(host) as asked,
    ):
        patched.setattr(mint, "time", Clock())
        patched.setattr(mint, "LISTING_MAX_PAGES", BOUND)
        got = outcome(lambda: client().read_listing("q=x"))
    if isinstance(got, findings.RefusedError):
        # A page that cannot be read, or a listing still full at the bound.
        assert broken is not None or pages == [mint.LISTING_PAGE] * BOUND
        return
    end = next((n for n, size in enumerate(pages) if size < 100), len(pages))
    held = [entry for page in entries[: end + 1] for entry in page]
    assert got[: len(held)] == held
    if broken is None or end < len(pages):
        assert got == held
        assert len(asked) == end + 1


# The places one run asks something of Zenodo, in the order it asks them.
PLACES = (
    *("vocabulary", "latest", "titles", "create", "drafts", "delete"),
    *("newversion", "draft", "bucket", "metadata", "rights", "store"),
    *("publish", "record"),
)
READS = frozenset({"vocabulary", "latest", "record"})


class World(NamedTuple):
    """The archive and the tree before a run."""

    # What CITATION.cff states: its licence, and whether it has a concept.
    licence: str
    concept: bool
    # The concept's latest published version.
    latest: str
    # A submitted deposition bears the repository's title.
    titled: bool
    # Each listed draft: whether it is submitted, and the concept it is of.
    drafts: list[tuple[bool, int]]
    # A publish that landed answered nothing.
    lost: bool


WORLD = st.builds(
    World,
    st.sampled_from(["MIT", "MIT OR Apache-2.0", "0BSD AND MIT"]),
    st.booleans(),
    st.sampled_from(["0.9.0", "0.9.0", "1.0.0"]),
    st.sampled_from([False, False, True]),
    st.lists(st.tuples(st.booleans(), st.sampled_from([7, 8])), max_size=2),
    st.sampled_from([False, False, True]),
)


# What each request looks like: the first that matches is its place.
FORMS = (
    (r"DELETE ", "delete"),
    (r"POST /api/deposit/depositions$", "create"),
    (r"GET /api/deposit/depositions\?.*status=draft", "drafts"),
    (r"GET /api/deposit/depositions\?", "titles"),
    (r".*/versions/latest$", "latest"),
    (r".*/actions/newversion$", "newversion"),
    (r".*/actions/publish$", "publish"),
    (r"GET .*/draft$", "rights"),
    (r"PUT .*/draft$", "store"),
    (r".*/vocabularies/", "vocabulary"),
    (r".*/files/", "bucket"),
    (r".* /api/records/", "record"),
    (r"GET ", "draft"),
    (r"", "metadata"),
)


def place_of(asked: hosting.Asked) -> str:
    """Name what a request asks.

    Returns:
        Its place among PLACES.

    """
    request = f"{asked.method} {asked.target}"
    return next(place for form, place in FORMS if re.match(form, request))


class Archive:
    """A Zenodo that keeps what it was told, and answers by it."""

    def __init__(self, world: World, wrong: tuple[str, bytes] | None) -> None:
        """Start as the world is; `wrong` is one place's other answer."""
        self.world = world
        self.wrong = wrong
        self.landed = False
        self.rights: object = []

    def answer(self, asked: hosting.Asked) -> bytes:
        """Answer one request.

        Returns:
            The bytes sent.

        """
        place = place_of(asked)
        other = self.wrong[1] if self.wrong and self.wrong[0] == place else None
        if place == "publish":
            # One answered with a failure published nothing.
            self.landed = not re.match(rb"HTTP/1.1 [45]", other or b"")
        if other is not None:
            return other
        if place == "publish" and self.world.lost:
            return b""
        if place == "store":
            sent = decoded.as_object(decoded.load_json(asked.body), "sent")
            self.rights = decoded.as_object(sent["metadata"], "metadata")["rights"]
        return hosting.respond(200, written(self.said(place)))

    def said(self, place: str) -> object:
        """Say what a place answers.

        Returns:
            Its document.

        """
        own = f"{BASE}/api/deposit/depositions/101"
        deposited = {
            "id": 101,
            "files": [{"id": "f"}],
            "links": {
                "self": own,
                "bucket": f"{BASE}/api/files/b",
                "publish": f"{own}/actions/publish",
            },
        }
        listed = [
            {
                "submitted": submitted,
                "conceptrecid": concept,
                "links": {"self": f"{BASE}/api/deposit/depositions/stale-{at}"},
            }
            for at, (submitted, concept) in enumerate(self.world.drafts)
        ]
        ids = [{"id": i} for i in mint.licence_ids(self.world.licence)]
        latest = "1.0.0" if self.landed else self.world.latest
        record: dict[str, object] = {
            "id": 101,
            "doi": "10.5281/zenodo.101",
            "conceptdoi": "10.5281/zenodo.7",
            "metadata": {"version": latest, "rights": self.rights or ids},
        }
        answers: dict[str, object] = {
            "titles": [{"title": "o/r", "submitted": self.world.titled}],
            "drafts": listed,
            "newversion": {"links": {"latest_draft": own}},
            "rights": {"metadata": {"title": "o/r"}, "files": {}},
            "store": {"metadata": {"rights": self.rights}},
            "create": deposited,
            "draft": deposited,
        }
        return answers.get(place, record)


def citing(world: World) -> bytes:
    """Write the tag's CITATION.cff, as gh gives it.

    Returns:
        Its text, encoded.

    """
    lines = [
        "cff-version: 1.2.0",
        "authors:",
        '  - family-names: "Doe"',
        '    given-names: "Sam"',
        f"license: {world.licence}",
    ]
    if world.concept:
        lines += ["identifiers:", "  - type: doi", "    value: 10.5281/zenodo.7"]
    return base64.b64encode("\n".join(lines).encode())


class Ran(NamedTuple):
    """How a run ended, and what it asked and wrote."""

    status: int | None
    refusal: str
    asked: list[hosting.Asked]
    summary: str


def run(world: World, wrong: tuple[str, bytes] | None) -> Ran:
    """Run the step against an archive.

    Returns:
        How it ended.

    """

    def gh(call: Call) -> Answer:
        return Answer(0, b"tarball" if "/tarball/" in call.argv[2] else citing(world))

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(gh),
        hosting.hosting(Archive(world, wrong).answer) as asked,
    ):
        patched.setattr(mint, "time", Clock())
        summary = Path(tmp) / "summary"
        env = {
            "BASE_URL": BASE,
            "ZENODO_TOKEN": "secret",
            "ORG_USER_AGENT": "agent",
            "UNTRUSTED_VERSION": "1.0.0",
            "TAG": "v1.0.0",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        got = outcome(lambda: mint.main(["--pipeline", "Built."], env))
        text = summary.read_text() if summary.exists() else ""
    if isinstance(got, findings.RefusedError):
        return Ran(None, str(got), asked, text)
    return Ran(got, "", asked, text)


def posts(ran: Ran, *places: str) -> int:
    """Count the POSTs made at some places.

    Returns:
        How many.

    """
    return sum(one.method == "POST" and place_of(one) in places for one in ran.asked)


# What a place may answer that reads and is not what the run needs.
NEAR: dict[str, list[object]] = {
    "vocabulary": [],
    "latest": [
        {"id": 101, "metadata": {"version": "1.0.0"}},
        {"id": 101, "doi": "", "metadata": {"version": "1.0.0"}},
        [],
    ],
    "titles": [[], {}, [{"title": "o/r", "submitted": True}]],
    "newversion": [{}, {"links": {}}],
    "rights": [{"metadata": {}}, {"files": {}}],
    "store": [{}, {"metadata": {"rights": [{"id": "mit"}]}}],
    "publish": [{}, {"doi": ""}, {"doi": "10.5281/zenodo.101"}],
    "record": [
        {},
        {"metadata": {"rights": [{"id": "mit"}]}},
        {"metadata": {"rights": [{"id": "mit"}, {"name": "x"}]}},
    ],
}


def near(place: str) -> st.SearchStrategy[tuple[str, bytes]]:
    """Draw one place's other answer: one near the right one, or any at all.

    Returns:
        The place, and the bytes it sends.

    """
    whole = [hosting.respond(200, written(value)) for value in NEAR.get(place, [])]
    refused = [hosting.respond(status) for status in (404, 500)]
    any_ = prop_http.answers((DEPOSITION | RECORD | LATEST | JSON).map(written))
    return st.tuples(st.just(place), st.sampled_from([*whole, *refused]) | any_)


# V: no second DOI, whatever one place answers.
@given(
    WORLD,
    st.none()
    | st.sampled_from([*PLACES, "vocabulary", "store", "publish", "record"]).flatmap(
        near
    ),
)
def test_a_run_mints_once_or_refuses(
    world: World, wrong: tuple[str, bytes] | None
) -> None:
    """The laws of a run, whatever else it does."""
    there = None if wrong is None else wrong[0]
    hold(world, there, run(world, wrong))


# Every near answer, and each status that is a failure, of each place.
NEAREST = [
    (place, value) for place in PLACES for value in [*NEAR.get(place, []), 404, 500]
]


# V: the run that would mint, but for one answer near the right one.
@given(
    st.builds(
        World,
        st.just("MIT OR Apache-2.0"),
        st.booleans(),
        st.sampled_from(["0.9.0", "0.9.0", "1.0.0"]),
        st.sampled_from([False]),
        st.just([(False, 7)]),
        st.booleans(),
    ),
    st.sampled_from(NEAREST),
)
def test_a_near_answer_never_passes_for_the_right_one(
    world: World, near_: tuple[str, object]
) -> None:
    """A published record that states other licences is never a green run."""
    place, value = near_
    wire = (
        hosting.respond(value)
        if isinstance(value, int)
        else hosting.respond(200, written(value))
    )
    ran = run(world, (place, wire))
    hold(world, place, ran)
    if place in {"record", "vocabulary"}:
        assert ran.status is None


def hold(world: World, there: str | None, ran: Ran) -> None:
    """Hold a run to its laws; `there` is the place that answered otherwise.

    One creation, one publish, one DOI said, and no token given away.
    """
    assert "secret" not in ran.refusal
    assert posts(ran, "create", "newversion") <= 1
    assert posts(ran, "publish") <= 1
    assert (ran.summary.count("### DOI minted") == 1) == (ran.status == 0)
    for one in ran.asked:
        # A place that answers another host's links is asked there.
        if one.origin == f"{BASE}:443" and place_of(one) in READS:
            assert "authorization" not in one.headers
    if world.concept and world.latest == "1.0.0" and there != "latest":
        assert posts(ran, *PLACES) == 0
    if not world.concept and world.titled and there != "titles":
        assert (ran.status, posts(ran, *PLACES)) == (None, 0)
    if world.concept and there not in {"drafts", "newversion", "draft"}:
        stale = {
            f"/api/deposit/depositions/stale-{at}"
            for at, draft in enumerate(world.drafts)
            if draft == (False, 7)
        }
        deleted = {one.target for one in ran.asked if one.method == "DELETE"}
        assert deleted - {"/api/deposit/depositions/101/files/f"} <= stale
        if there is None and world.latest != "1.0.0":
            assert stale <= deleted
    if there is None:
        # A lost answer to a first mint has no concept to be read back from.
        blocked = world.titled or world.lost
        assert (ran.status == 0) == (world.concept or not blocked), ran.refusal
        if ran.status == 0:
            assert "- version: `10.5281/zenodo.101`" in ran.summary


# R: the two reads of the tag.
@given(
    st.tuples(st.sampled_from([0, 1]), st.binary(max_size=8)),
    st.tuples(
        st.sampled_from([0, 0, 1]),
        st.binary(max_size=12) | st.binary(max_size=12).map(base64.b64encode),
    ),
)
def test_the_tag_is_fetched_or_refused(
    tar: tuple[int, bytes], cff: tuple[int, bytes]
) -> None:
    """The status decides, and then whether the citation is text."""

    def gh(call: Call) -> Answer:
        status, said = tar if "/tarball/" in call.argv[2] else cff
        return Answer(status, said, b"gh: \xff\n")

    with answering(gh):
        try:
            held, _ = client().fetch()
        except findings.RefusedError:
            return
    assert (tar[0], cff[0]) == (0, 0)
    assert held == tar[1]
