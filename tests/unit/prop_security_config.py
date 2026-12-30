"""security_config.py's comparison, on organisations nobody wrote down.

The properties of `test_security_config.py`'s fixed rows (#1548, #3667).
What comes from outside is what `gh` gives for each endpoint, and the two
records and the roster the canon's tree holds.

- Round trip (T): a value written by `describe` decodes to itself.
- Invariance (V): a live configuration stating exactly the record, plus
  any server-owned fields, in any key order, agrees; changing one
  stated value, or dropping it, or setting a field the record does not
  state, is exactly one finding naming that field.
- A read is its document, or the status gh's words give; an input of
  another shape is a refusal of its own.
- An organisation is green exactly where nothing differs, and every
  difference and every read that failed is a finding of its own.
- Whatever the endpoints answer, the command ends in a verdict.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, identity
from belt import security_config as sc
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome, words
from tests.support.prop_json import JSON
from tests.support.security_config import CFG, DEFAULTS, LISTING, OWNER

if TYPE_CHECKING:
    from collections.abc import Callable


def unowned(field: str) -> bool:
    """Tell whether a field is neither the server's nor the record's own.

    Returns:
        True when it is a configuration field.

    """
    return field not in sc.SERVER_FIELDS | sc.OWN_FIELDS


FIELD = st.from_regex(r"[a-z][a-z_]{2,15}", fullmatch=True).filter(unowned)
RECORD: st.SearchStrategy[dict[str, object]] = st.dictionaries(
    FIELD, JSON, min_size=1, max_size=6
)


# The record's rendering decodes to the value.
@given(JSON)
def test_round_trip(value: object) -> None:
    """load_json(describe(v)) == v."""
    assert decoded.load_json(sc.describe(value).encode()) == value


# Agreement, or one finding per field.
@given(st.data(), RECORD)
def test_the_record_itself_agrees(
    data: st.DataObject, record: dict[str, object]
) -> None:
    """Any key order, server fields beside it: no finding."""
    server: dict[str, object] = dict.fromkeys(
        data.draw(st.sets(st.sampled_from(sorted(sc.SERVER_FIELDS)))), 1
    )
    pairs = [*record.items(), *server.items()]
    items = data.draw(st.permutations(pairs))
    own: dict[str, object] = {"name": "org default", "description": "x"}
    found = sc.compare_record({**record, **own}, dict(items), 7, "r.json")
    assert found == []


@given(st.data(), RECORD, st.sampled_from(["change", "drop", "extra"]), FIELD)
def test_one_difference_one_finding(
    data: st.DataObject, record: dict[str, object], how: str, extra: str
) -> None:
    """The changed, dropped or unstated field is named once."""
    live = dict(record)
    field = data.draw(st.sampled_from(sorted(record)))
    if how == "change":
        nested_value: list[object] = [live[field]]
        live[field] = nested_value
    elif how == "drop":
        del live[field]
    else:
        if extra in record:
            return
        live[extra] = True
        field = extra
    found = sc.compare_record(record, live, 7, "r.json")
    assert len(found) == 1, found
    assert f"{field}=" in found[0]


# --- One read, and the inputs.


ROWS: st.SearchStrategy[list[object]] = st.lists(JSON, max_size=4)
BLANK = st.sampled_from([b"", b" \n"])


@given(
    prop_gh.answers(prop_gh.paged(ROWS) | prop_gh.single(JSON) | BLANK),
    st.sampled_from(["pages", "one"]),
)
def test_a_read_is_its_document_or_its_status(answer: Answer, how: str) -> None:
    """The body, its pages as one list; else 204, or the status gh said."""
    with answering(lambda _call: answer):
        read = outcome(lambda: sc.gh_fetch("x/y", paginate=how == "pages"))
    if isinstance(read, findings.RefusedError):
        assert str(read).startswith("x/y: ")
        assert expected(answer, how) is None
    else:
        assert read == expected(answer, how)


def expected(answer: Answer, how: str) -> tuple[int, object] | None:
    """Say what a read of an answer gives.

    Returns:
        The status and the body, or None for a refusal.

    """
    if answer.status:
        code = re.search(rb"\(HTTP ([0-9]{3})\)", answer.err)
        return (int(code.group(1)) if code else 0), None
    if not answer.out.strip():
        return 204, None
    body = outcome(lambda: decoded.load_json(answer.out))
    if isinstance(body, decoded.UndecodableError):
        return None
    if how == "one":
        return 200, body
    if not decoded.is_array(body) or not all(map(decoded.is_array, body)):
        return None
    return 200, [row for page in body for row in decoded.as_array(page, "a page")]


@given(st.text(max_size=3), st.text(max_size=3))
def test_an_endpoint_no_process_takes_is_a_read_that_failed(
    before: str, after: str
) -> None:
    """A NUL in an id GitHub answered with: no status, and nothing is asked."""
    with answering(lambda _call: None) as tools:
        read = sc.gh_fetch(f"orgs/{before}\0{after}", paginate=True)
    assert (read, tools.calls) == ((0, None), [])


MEMBER: st.SearchStrategy[object] = st.fixed_dictionaries({"repo": st.text()})


def policy(members: object) -> dict[str, object]:
    """Write a policy whose population lists `members`.

    Returns:
        The document.

    """
    population: dict[str, object] = {"repositories": members}
    return {"population": population}


POLICY: st.SearchStrategy[object] = st.one_of(
    st.lists(MEMBER, max_size=3).map(policy),
    (st.lists(MEMBER | JSON, max_size=2) | JSON).map(policy),
    JSON,
)


def names(document: object) -> list[str] | None:
    """Read the names a policy lists.

    Returns:
        The names; None where it is no policy, or lists none.

    """
    match document:
        case {"population": {"repositories": [_, *_] as members}}:
            listed = [
                member.get("repo") if decoded.is_object(member) else None
                for member in members
            ]
            return listed if decoded.is_strings(listed) else None
        case _:
            return None


@given(RECORD | JSON, RECORD | JSON, POLICY)
def test_each_input_of_another_shape_is_refused(
    public: object, private: object, roster: object
) -> None:
    """The three as they stand, or a refusal for each that is none."""
    listed = names(roster)
    shaped = [
        decoded.is_object(public),
        decoded.is_object(private),
        listed is not None,
    ]
    refused = words(lambda: sc.read_records(public, private, roster))
    assert len(refused) == shaped.count(False)
    if listed is not None and not refused:
        records = sc.read_records(public, private, roster)
        held = (records.public, records.private, records.roster)
        assert held == (public, private, tuple(listed))


# --- An organisation.

NAME = st.from_regex(r"[a-z]{1,3}", fullmatch=True)
VISIBILITY = {"public": "public", "private": "private_and_internal"}


@dataclass(frozen=True)
class Repo:
    """One member: what the org says of it, and what it is attached to."""

    listed: bool
    private: bool
    # The configurations it is attached to, each with its status there.
    attached: dict[str, str]

    def differs(self, readable: set[str]) -> bool:
        """Say whether it stands otherwise than its visibility asks.

        `readable` are the shapes whose attachments could be read.

        Returns:
            True where it is a finding.

        """
        own, other = ("private", "public") if self.private else ("public", "private")
        if not self.listed or (other in readable and other in self.attached):
            return True
        return own in readable and self.attached.get(own) != "enforced"


@dataclass(frozen=True)
class Shape:
    """One shape's live side: how many defaults it has, and what one holds."""

    # `one` configuration is the default, `none`, `two`, or one `no object`.
    defaults: str
    drifts: bool


def usual[T](value: T, *others: T) -> st.SearchStrategy[T]:
    """Draw the value that agrees more often than the others.

    Returns:
        The strategy.

    """
    return st.sampled_from([*[value] * 4, *others])


STATUS = st.sampled_from(["enforced", "attached", "failed", ""])
REPO = st.one_of(
    st.just(Repo(listed=True, private=False, attached={"public": "enforced"})),
    st.just(Repo(listed=True, private=True, attached={"private": "enforced"})),
    st.builds(
        Repo,
        usual(True, False),  # ruff: ignore[boolean-positional-value-in-call]
        st.booleans(),
        st.dictionaries(st.sampled_from(sorted(VISIBILITY)), STATUS),
    ),
)
SHAPE = st.builds(
    Shape,
    usual("one", "none", "two", "no object"),
    usual(False, True),  # ruff: ignore[boolean-positional-value-in-call]
)
CID = {"public": 1, "private": 2}


@dataclass(frozen=True)
class Org:
    """An organisation, and the reads of it that fail."""

    records: dict[str, dict[str, object]]
    shapes: dict[str, Shape]
    repos: dict[str, Repo]
    to_all: bool
    blind: set[str]

    def defaults(self) -> list[object]:
        """List the defaults for new repositories, as the org answers.

        Returns:
            The rows.

        """
        rows: list[object] = []
        for name, shape in self.shapes.items():
            live = {"id": CID[name], "url": "x", **self.records[name]}
            if shape.drifts:
                live["unstated"] = True
            configuration = None if shape.defaults == "no object" else live
            row = {
                "default_for_new_repos": VISIBILITY[name],
                "configuration": configuration,
            }
            rows += [row] * {"none": 0, "two": 2}.get(shape.defaults, 1)
        if self.to_all:
            rows.append({"default_for_new_repos": "all", "configuration": None})
        return rows

    def body(self, endpoint: str) -> list[object]:
        """Answer one endpoint, its pages as one list.

        Returns:
            The rows.

        """
        if endpoint == DEFAULTS:
            return self.defaults()
        if endpoint == LISTING:
            return [
                {"name": name, "private": repo.private}
                for name, repo in self.repos.items()
                if repo.listed
            ]
        [shape] = [name for name in CID if endpoint == attachments(name)]
        return [
            {"repository": {"name": name}, "status": repo.attached[shape]}
            for name, repo in self.repos.items()
            if shape in repo.attached
        ]

    def differences(self) -> tuple[int, int]:
        """Count what the audit should name.

        Returns:
            The findings, and the reads that failed.

        """
        blind = len(self.blind & {LISTING, DEFAULTS})
        red = 0
        readable: set[str] = set()
        if DEFAULTS not in self.blind:
            red += self.to_all
            for name, shape in self.shapes.items():
                red += shape.defaults != "one" or shape.drifts
                if shape.defaults == "one" and attachments(name) in self.blind:
                    blind += 1
                elif shape.defaults == "one":
                    readable.add(name)
        if LISTING not in self.blind:
            red += sum(repo.differs(readable) for repo in self.repos.values())
        return red, blind


def attachments(shape: str) -> str:
    """Name the endpoint that lists what a shape's configuration is attached to.

    Returns:
        The endpoint.

    """
    return f"{CFG}/{CID[shape]}/repositories?per_page=100"


ENDPOINTS = [LISTING, DEFAULTS, *map(attachments, CID)]
ORG = st.builds(
    Org,
    st.fixed_dictionaries({"public": RECORD, "private": RECORD}),
    st.fixed_dictionaries({"public": SHAPE, "private": SHAPE}),
    st.dictionaries(NAME, REPO, min_size=1, max_size=3),
    usual(False, True),  # ruff: ignore[boolean-positional-value-in-call]
    st.just(set[str]()) | st.sets(st.sampled_from(ENDPOINTS)),
)


def audited(
    inputs: dict[str, bytes],
    answer: Callable[[Call], Answer],
    canon: int = 0,
    declared: str = f'owner = "{OWNER}"\n',
) -> tuple[int, int, str]:
    """Run the command in a tree holding the inputs.

    Returns:
        Its status, how many findings it wrote, and what it printed.

    """

    def answered(call: Call) -> Answer:
        if call.program == "git":
            return git_lists.holds(call, tracked={0: True, 1: False}.get(canon))
        return answer(call)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering(answered),
    ):
        for name, content in inputs.items():
            path = Path(scratch) / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        declaration = Path(scratch) / identity.DECLARATION
        declaration.parent.mkdir(exist_ok=True)
        declaration.write_text(declared)
        patched.setattr(identity, "ROOT", Path(scratch))
        patched.chdir(scratch)
        before = findings.written()
        status, out, _ = ended("t", lambda: sc.main([]))
        return status, findings.written() - before, out


@given(ORG, st.data())
def test_every_difference_is_a_finding(org: Org, data: st.DataObject) -> None:
    """Green where nothing differs, with a line for each thing that agrees."""
    answers = {
        endpoint: data.draw(
            prop_gh.failed(st.just(b""))
            if endpoint in org.blind
            else prop_gh.served(
                prop_gh.single(st.just(org.body(endpoint)))
                if endpoint == DEFAULTS
                else prop_gh.paged(st.just(org.body(endpoint)))
            )
        )
        for endpoint in ENDPOINTS
    }
    members: list[object] = [{"repo": name} for name in org.repos]
    documents = (org.records["public"], org.records["private"], policy(members))
    inputs = {
        name: json.dumps(document).encode()
        for name, document in zip(sc.INPUTS, documents, strict=True)
    }
    status, written, said = audited(inputs, lambda call: answers[call.argv[2]])
    red, blind = org.differences()
    # Each kind ends with one line more: what to do about it.
    assert written == red + blind + bool(red) + bool(blind)
    assert status == (1 if written else 0)
    if not written:
        assert len(decoded.lines(said)) == len(CID) + len(org.repos)


ANY = prop_gh.answers(prop_gh.paged(ROWS) | prop_gh.single(JSON) | BLANK)
DOCUMENTS = st.none() | prop_gh.single(JSON | RECORD | POLICY) | st.binary(max_size=9)


@given(
    st.sampled_from([0, 0, 0, 1]),
    st.sampled_from([f'owner = "{OWNER}"\n', "owner = 1\n", "not toml"]),
    st.tuples(*[DOCUMENTS] * 3),
    st.data(),
)
def test_no_answer_ends_the_command_otherwise(
    canon: int, declared: str, documents: tuple[bytes | None, ...], data: st.DataObject
) -> None:
    """Whatever stands in the tree and the org: a verdict, or a skip off the canon."""
    inputs = {
        name: content
        for name, content in zip(sc.INPUTS, documents, strict=True)
        if content is not None
    }
    status, written, said = audited(
        inputs, lambda _call: data.draw(ANY), canon, declared
    )
    assert status == (0 if canon else 1)
    assert bool(written) == (not canon)
    if canon:
        assert said.endswith("not the canon, skipped\n")


@given(ORG, st.data())
def test_a_row_of_another_shape_is_refused(org: Org, data: st.DataObject) -> None:
    """One row of one answer is anything: a verdict still, never a traceback."""
    torn = data.draw(st.sampled_from(ENDPOINTS))
    row = data.draw(
        JSON
        | st.fixed_dictionaries({
            "name": JSON,
            "private": JSON,
            "status": JSON,
            "repository": JSON | st.fixed_dictionaries({"name": JSON}),
        })
    )

    def answer(call: Call) -> Answer:
        endpoint = call.argv[2]
        rows = [*org.body(endpoint), *([row] if endpoint == torn else [])]
        return Answer(0, json.dumps(rows if endpoint == DEFAULTS else [rows]).encode())

    members: list[object] = [{"repo": name} for name in org.repos]
    documents = (org.records["public"], org.records["private"], policy(members))
    inputs = {
        name: json.dumps(document).encode()
        for name, document in zip(sc.INPUTS, documents, strict=True)
    }
    status, written, _ = audited(inputs, answer)
    assert status == (1 if written else 0)
