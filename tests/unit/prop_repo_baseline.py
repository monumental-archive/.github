"""repo_baseline.py's two halves, on organisations nobody wrote down (#3667).

The properties of `test_repo_baseline.py`'s fixed rows. What comes from
outside is what `gh` gives for each endpoint; the three settings files are
drawn too, so nothing holds by what the canon's own say today. No call
reaches GitHub: `Forge` is an organisation in memory, which answers a read
from what it holds and takes a write as GitHub does.

- Each reader gives what the answer holds, or says by name why it could not
  be read, and an absence only where gh's words say one.
- `check` is green on an organisation at the baseline, and gives each thing
  that drifts a finding of its own and nothing else one.
- `apply` brings to the baseline whatever it can write: a `check` after it
  names only what is never written, and a second `apply` changes nothing.
- Whatever an endpoint answers, a run ends in its verdict; a read that
  failed is red, and nothing it was to decide is written.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import contextlib
import copy
import fnmatch
import json
import re
import tempfile
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt import repo_baseline as rb
from belt.stele_findings import POLICY
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.support.shared import FAKE_CREDENTIAL

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator

ORG = rb.ORG

# --- One call, and the values it carries.

WORDS = ["one", "--flag", "\0"]


@given(prop_gh.answers(prop_gh.single(JSON)), st.lists(st.sampled_from(WORDS)))
@example(Answer(1, b"", b"\xff (HTTP 404)\n"), [])
def test_a_call_is_what_gh_gave(answer: Answer, args: list[str]) -> None:
    """Its status, its bytes and its first complaint; a NUL is a failure said."""
    with answering(lambda _call: answer) as tools:
        read = rb.gh(args, token=FAKE_CREDENTIAL)
    if "\0" in args:
        assert (read.status, read.body, tools.calls) == (1, b"", [])
        assert read.said
        return
    said = decoded.lines(decoded.shown_text(answer.err))
    assert read == rb.Answer(answer.status, answer.out, said[0] if said else "")
    assert tools.calls[0].env["GH_TOKEN"] == FAKE_CREDENTIAL


@given(JSON)
def test_a_value_is_written_as_jq_writes_it(value: object) -> None:
    """The lines decode to the value, and one line does but for a string."""
    assert decoded.load_json("\n".join(rb.pretty(value)).encode()) == value
    if isinstance(value, str):
        assert rb.raw(value) == value
    else:
        assert decoded.load_json(rb.raw(value).encode()) == value


# --- One read.

WHAT = "alpha's things"


@given(prop_gh.answers(prop_gh.single(JSON)), st.sampled_from([None, "Not Found"]))
def test_a_read_is_found_absent_or_said(answer: Answer, absent: str | None) -> None:
    """The body; an absence where gh's words are the caller's; else a finding."""
    with answering(lambda _call: answer):
        before = findings.written()
        read, body = rb.probe(WHAT, "Things: read", "x/y", absent=absent)
        said = findings.written() - before
    if answer.status:
        first = decoded.lines(decoded.shown_text(answer.err))[:1]
        gone = absent is not None and any(absent in line for line in first)
        assert (read, said) == ((rb.Read.ABSENT, 0) if gone else (rb.Read.UNREAD, 1))
        return
    whole = outcome(lambda: decoded.load_json(answer.out))
    if isinstance(whole, decoded.UndecodableError):
        assert (read, body, said) == (rb.Read.UNREAD, None, 1)
    else:
        assert (read, body, said) == (rb.Read.FOUND, whole, 0)


def rows(row: st.SearchStrategy[object]) -> st.SearchStrategy[list[object]]:
    """Draw a listing's rows, one of any shape among them at times.

    Returns:
        The strategy.

    """
    return st.lists(row, max_size=3) | st.lists(row | JSON, max_size=2)


def named(**more: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw a row that has a name and `more`.

    Returns:
        The strategy.

    """
    return st.fixed_dictionaries({"name": st.text(), **more})


def objects(value: object) -> list[dict[str, object]] | None:
    """Read a list of objects.

    Returns:
        The objects; None where it is no such list.

    """
    if not decoded.is_array(value):
        return None
    held = [row for row in value if decoded.is_object(row)]
    return held if len(held) == len(value) else None


def paged_rows(body: object) -> list[dict[str, object]] | None:
    """Read every row of a paged listing.

    Returns:
        The rows; None where it is no pages of objects.

    """
    if not decoded.is_array(body) or not all(map(decoded.is_array, body)):
        return None
    return objects([row for page in body for row in decoded.as_array(page, "a page")])


def names(body: object) -> list[str] | None:
    """Read the names of a paged listing.

    Returns:
        The names; None where one has none.

    """
    listed = paged_rows(body)
    held = None if listed is None else [row.get("name") for row in listed]
    return held if decoded.is_strings(held) else None


def numbers(body: object) -> list[int] | None:
    """Read the numbers of a paged listing.

    Returns:
        The numbers; None where one has none.

    """
    listed = paged_rows(body)
    if listed is None:
        return None
    held = [row.get("number") for row in listed]
    whole = [n for n in held if isinstance(n, int) and not isinstance(n, bool)]
    return whole if len(whole) == len(held) else None


def under(body: object, key: str) -> list[dict[str, object]] | None:
    """Read the objects an object lists under a key.

    Returns:
        The objects; None where there is no such list.

    """
    return objects(body.get(key)) if decoded.is_object(body) else None


def stated(body: object) -> dict[str, bool] | None:
    """Read whether each environment states the refs it admits.

    Returns:
        By its name; None where one has none.

    """
    listed = under(body, "environments")
    held = None if listed is None else [row.get("name") for row in listed]
    if listed is None or not decoded.is_strings(held):
        return None
    return {
        name: decoded.is_object(policy := row.get("deployment_branch_policy"))
        and policy.get("custom_branch_policies") is True
        for name, row in zip(held, listed, strict=True)
    }


def refs(body: object) -> dict[str, str] | None:
    """Read the refs a branch policy listing admits.

    Returns:
        The id of the policy that admits each; None where it is no listing.

    """
    listed = under(body, "branch_policies")
    if listed is None:
        return None
    return {
        f"{rb.raw(row.get('type'))} {rb.raw(row.get('name'))}": rb.raw(row.get("id"))
        for row in listed
    }


POLICIES = rows(named(id=st.integers(), type=st.sampled_from(["branch", "tag"])))
SWITCHES = st.none() | st.fixed_dictionaries({"custom_branch_policies": st.booleans()})
ENVIRONMENTS = rows(named(deployment_branch_policy=SWITCHES | JSON))


@dataclass(frozen=True)
class Reader:
    """A reader, what GitHub answers it with, and what that holds."""

    read: Callable[[], object]
    out: st.SearchStrategy[bytes]
    holds: Callable[[object], object]


def held_under(
    key: str, listed: st.SearchStrategy[list[object]]
) -> st.SearchStrategy[bytes]:
    """Draw an object that lists rows under a key.

    Returns:
        Its bytes.

    """
    return prop_gh.single(st.fixed_dictionaries({key: listed | JSON}) | JSON)


READERS = [
    Reader(rb.listing, prop_gh.paged(rows(named())), names),
    Reader(
        lambda: rb.wearers("alpha", "bug"),
        prop_gh.paged(
            rows(st.fixed_dictionaries({"number": st.integers() | st.booleans()}))
        ),
        numbers,
    ),
    Reader(
        lambda: rb.environments("alpha"),
        held_under("environments", ENVIRONMENTS),
        stated,
    ),
    Reader(
        lambda: rb.admitted("alpha", "audit"),
        held_under("branch_policies", POLICIES),
        refs,
    ),
    Reader(lambda: rb.own_rulesets("alpha"), prop_gh.single(rows(named())), objects),
]


@given(st.sampled_from(READERS), st.data())
def test_a_reader_gives_what_the_answer_holds(
    reader: Reader, data: st.DataObject
) -> None:
    """The whole of it, or None with one finding saying why."""
    answer = data.draw(prop_gh.answers(reader.out | prop_gh.single(JSON)))
    with answering(lambda _call: answer):
        before = findings.written()
        read = reader.read()
        said = findings.written() - before
    whole = outcome(lambda: decoded.load_json(answer.out))
    held = None if answer.status else reader.holds(whole)
    assert read == held
    assert said == (held is None)


@given(
    st.fixed_dictionaries({"plan": JSON | st.fixed_dictionaries({"name": JSON})}) | JSON
)
def test_a_plan_is_its_name_or_refused(org: object) -> None:
    """A name of some length, wherever the body has one."""
    plan = org.get("plan") if decoded.is_object(org) else None
    name = plan.get("name") if decoded.is_object(plan) else None
    read = outcome(lambda: rb.plan_name(org))
    if isinstance(name, str) and name:
        assert read == name
    else:
        assert isinstance(read, decoded.UndecodableError)


# --- A file of a repository.


def filed(content: bytes, width: int) -> dict[str, object]:
    """Give a file as GitHub's contents endpoint does.

    Returns:
        The document, its base64 cut into lines.

    """
    whole = base64.b64encode(content).decode()
    lines = [whole[at : at + width] for at in range(0, len(whole), width)]
    return {"content": "\n".join(lines) + "\n"}


SCOPE = st.from_regex(r"[a-z0-9][a-z0-9-]{0,4}", fullmatch=True)
BASE64 = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")


@given(st.binary(max_size=40), st.integers(1, 60), st.none() | JSON)
def test_a_file_is_its_bytes(content: bytes, width: int, other: object) -> None:
    """However its base64 is cut; what is none is one finding."""
    document = filed(content, width) if other is None else {"content": other}
    printed = Answer(0, json.dumps(document).encode())
    with answering(lambda _call: printed):
        before = findings.written()
        read = rb.file_bytes("alpha", "a/b.toml")
        said = findings.written() - before
    if other is None:
        assert (read, said) == ((rb.Read.FOUND, content), 0)
    elif isinstance(other, str) and BASE64.fullmatch("".join(other.split())):
        assert (read[0], said) == (rb.Read.FOUND, 0)
    else:
        assert (read, said) == ((rb.Read.UNREAD, None), 1)


@given(
    st.lists(SCOPE | st.sampled_from(["", " ", "Bad", "a b"]), max_size=4),
    st.sampled_from(["list", "no table", "no name", "a number", "no toml", "absent"]),
)
def test_the_declared_scopes_are_the_list_s(listed: list[str], how: str) -> None:
    """None declared is none; a list the commit lint refuses is not none."""
    texts = {
        "list": f"[env]\nORG_COMMIT_SCOPES = {json.dumps(' , '.join(listed))}\n",
        "no table": "[tools]\n",
        "no name": '[env]\nOTHER = "x"\n',
        "a number": "[env]\nORG_COMMIT_SCOPES = 1\n",
        "no toml": "[env\n",
    }
    absent = Answer(1, b"", b"gh: Not Found (HTTP 404)\n")
    answer = (
        absent
        if how == "absent"
        else Answer(0, json.dumps(filed(texts[how].encode(), 60)).encode())
    )
    with answering(lambda _call: answer):
        before = findings.written()
        scopes = rb.declared_scopes("alpha")
        said = findings.written() - before
    bad = (
        {"Bad", "a b"} & set(listed)
        if how == "list"
        else how in {"a number", "no toml"}
    )
    expected = [scope for scope in listed if scope.strip()] if how == "list" else []
    assert scopes == (None if bad else expected)
    assert said == bool(bad)


@given(
    st.sampled_from(["on: push", "on: [push, workflow_call]", "on:\n  workflow_call:"])
    | st.sampled_from(["on: 1", "a: [", "- a list", ""]),
    st.sampled_from([0, 0, 0, 1]),
)
def test_a_publish_workflow_is_an_entry_or_shared(text: str, status: int) -> None:
    """Shared where others may call it; one that does not read is neither."""
    document = json.dumps(filed(text.encode(), 60)).encode()
    answer = Answer(status, document, b"gh: Not Found (HTTP 404)\n")
    with answering(lambda _call: answer, real=["yq"]):
        before = findings.written()
        read = rb.publish_entry("alpha")
        said = findings.written() - before
    expected = rb.Read.UNREAD
    if status or "workflow_call" in text:
        expected = rb.Read.ABSENT
    elif text == "on: push":
        expected = rb.Read.FOUND
    assert (read, said) == (expected, expected is rb.Read.UNREAD)


# --- The merge queue's shape, and the settings files.

RULE: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"type": st.sampled_from(["a", "b", "c"])}, optional={"parameters": JSON}
)


@given(st.data())
def test_a_ruleset_is_compared_by_what_the_baseline_states(data: st.DataObject) -> None:
    """Whatever order its rules stand in and whatever GitHub adds."""
    kinds = data.draw(st.lists(st.sampled_from("abcd"), unique=True))
    rules = [{"type": kind, "parameters": data.draw(JSON)} for kind in kinds]
    ruleset: dict[str, object] = {"name": "q", "conditions": data.draw(JSON)}
    live = {
        **ruleset,
        "id": 7,
        "bypass_actors": data.draw(st.sampled_from([None, []])),
        "rules": data.draw(st.permutations(rules)),
    }
    whole = {**ruleset, "bypass_actors": [], "rules": rules}
    assert rb.queue_shape(live, "live") == rb.queue_shape(whole, "whole")


@given(st.dictionaries(st.sampled_from(["name", "rules"]), rows(RULE) | JSON))
def test_a_ruleset_with_no_rules_is_refused(ruleset: dict[str, object]) -> None:
    """Its rules are objects in a list, or the refusal names what is not."""
    shape = outcome(lambda: rb.queue_shape(ruleset, "live"))
    if isinstance(shape, decoded.UndecodableError):
        assert str(shape).startswith("live: ")
        assert objects(ruleset.get("rules")) is None
    else:
        assert objects(ruleset.get("rules")) is not None


@contextlib.contextmanager
def settings(baseline: object, environments: object, queue: object) -> Generator[Path]:
    """Stand drawn files in for the canon's own three.

    Yields:
        The directory they are in, where the block runs.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        root = Path(scratch)
        for name, document in (
            ("BASELINE", baseline),
            ("ENVIRONMENTS", environments),
            ("QUEUE", queue),
        ):
            path = root / f"{name}.json"
            path.write_text(json.dumps(document))
            patched.setattr(rb, name, path)
        patched.chdir(root)
        yield root


def optional(**keys: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw an object with any of these keys, or any value.

    Returns:
        The strategy.

    """
    return st.fixed_dictionaries({}, optional=keys) | JSON


@given(
    optional(labels=rows(named()) | JSON, retired_labels=st.lists(st.text()) | JSON),
    st.dictionaries(st.text(max_size=3), POLICIES | JSON, max_size=2) | JSON,
    optional(name=st.text() | JSON, rules=JSON),
)
def test_the_settings_files_are_read_or_refused(
    baseline: object, environments: object, queue: object
) -> None:
    """Each in its shape; the first that is not is the refusal."""
    with settings(baseline, environments, queue):
        read = outcome(rb.Baseline)
    shaped = (
        decoded.is_object(baseline)
        and objects(baseline.get("labels")) is not None
        and decoded.is_strings(baseline.get("retired_labels"))
        and decoded.is_object(environments)
        and all(objects(policies) is not None for policies in environments.values())
        and decoded.is_object(queue)
        and isinstance(queue.get("name"), str)
    )
    assert isinstance(read, rb.Baseline) == shaped
    if isinstance(read, rb.Baseline) and decoded.is_object(baseline):
        assert {**read.settings, "labels": read.labels} == {
            key: value for key, value in baseline.items() if key != "retired_labels"
        }


# --- An organisation.


@dataclass
class Repo:
    """One repository, as GitHub holds it."""

    body: dict[str, object]
    labels: dict[str, dict[str, object]]
    # The numbers that wear each label, of the ones something does.
    worn: dict[str, list[int]]
    scopes: list[str]
    immutable: bool = True
    # publish.yml's one event, or none for no such file.
    publish: str | None = None
    # The refs each environment admits, by the policy's id; None for every ref.
    environments: dict[str, dict[int, dict[str, object]] | None] = field(
        default_factory=dict[str, dict[int, dict[str, object]] | None]
    )
    protection: dict[str, object] | None = None
    rulesets: dict[int, dict[str, object]] = field(
        default_factory=dict[int, dict[str, object]]
    )


GONE = Answer(1, b"", b"gh: Not Found (HTTP 404)\n")
TAKEN = Answer(1, b"", b"gh: Validation Failed (HTTP 422)\n")
DONE = Answer(0, b"{}")


def body(document: object) -> Answer:
    """Answer a document.

    Returns:
        The answer.

    """
    return Answer(0, json.dumps(document).encode())


@dataclass
class Forge:
    """The organisation in memory, and the `gh` that serves it.

    A caller told something else of it may ask for what it does not hold,
    and is refused as GitHub refuses it (#3797).
    """

    repos: dict[str, Repo]
    plan: str = "enterprise"
    apps: dict[str, str] = field(default_factory=lambda: dict.fromkeys(rb.APPS, "all"))
    packages: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    # What a read of an endpoint gives in the organisation's place.
    instead: dict[str, Answer] = field(default_factory=dict[str, Answer])
    # Each write, by its method and endpoint.
    writes: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    read: list[str] = field(default_factory=list[str])

    def __call__(self, call: Call) -> Answer:
        """Answer one call as GitHub does, taking what it writes.

        Returns:
            gh's answer.

        """
        if call.program == "git":
            return git_lists.holds(call, tracked=True)
        [endpoint, *_] = [
            word for word in call.argv[2:] if word.startswith(("repos/", "orgs/"))
        ]
        method = next(
            (call.after(flag) for flag in ("-X", "--method") if flag in call.argv),
            "GET",
        )
        sent = self.sent(call)
        path, _, query = endpoint.partition("?")
        if method == "GET":
            self.read.append(endpoint)
            if endpoint in self.instead:
                return self.instead[endpoint]
        else:
            self.writes.append((method, endpoint))
        if path.startswith("orgs/"):
            return self.org(path.removeprefix(f"orgs/{ORG}").strip("/"))
        _, owner, repo, *rest = path.split("/", 3)
        assert owner == ORG
        held = self.repos[repo]
        if not rest:
            held.body.update(sent)
            return body(held.body)
        asked: dict[str, object] = dict(urllib.parse.parse_qsl(query))
        return self.part(held, method, rest[0], sent or asked)

    @staticmethod
    def sent(call: Call) -> dict[str, object]:
        """Read the document a call sends, in its input or a file.

        Returns:
            The document; empty for a call that sends none.

        """
        if "--input" not in call.argv:
            return {}
        named = call.after("--input")
        whole = call.stdin if named == "-" else Path(named).read_bytes()
        assert isinstance(whole, bytes)
        return decoded.as_object(decoded.load_json(whole), "what was sent")

    def org(self, part: str) -> Answer:
        """Answer a read of the organisation's own.

        Returns:
            gh's answer, a listing as `--slurp` gives it but for the Apps'.

        """
        documents: dict[str, object] = {
            "": {"plan": {"name": self.plan}},
            "repos": [[{"name": name} for name in self.repos]],
            "installations": {
                "installations": [
                    {"app_slug": app, "repository_selection": selection}
                    for app, selection in self.apps.items()
                ]
            },
            "packages": [self.packages],
        }
        return body(documents[part])

    def part(
        self, repo: Repo, method: str, part: str, sent: dict[str, object]
    ) -> Answer:
        """Answer a call for a part of a repository.

        Returns:
            gh's answer.

        """
        kind, _, rest = part.partition("/")
        match kind:
            case "labels":
                answer = self.label(repo, method, urllib.parse.unquote(rest), sent)
            case "issues":
                worn = repo.worn.get(str(sent["labels"]), [])
                answer = body([[{"number": number} for number in worn]])
            case "contents":
                answer = self.content(repo, rest)
            case "actions":
                repo.immutable = repo.immutable or method == "PUT"
                answer = body({"use_immutable_subject": repo.immutable})
            case "environments":
                answer = self.environment(repo, method, rest, sent)
            case "branches":
                unprotected = Answer(1, b"", b"gh: Branch not protected (HTTP 404)\n")
                answer = body(repo.protection) if repo.protection else unprotected
            case _:
                answer = self.ruleset(repo, method, rest, sent)
        return answer

    @staticmethod
    def label(repo: Repo, method: str, name: str, sent: dict[str, object]) -> Answer:
        """Answer a call for a label, or for all of them.

        Returns:
            gh's answer.

        """
        if method == "GET" and not name:
            return body([list(repo.labels.values())])
        if method == "POST":
            name = str(sent["name"])
            if name in repo.labels:
                return TAKEN
        elif name not in repo.labels:
            return GONE
        if method == "GET":
            return body(repo.labels[name])
        if method == "DELETE":
            del repo.labels[name]
        else:
            repo.labels[name] = {"id": 1, **sent}
        return DONE

    @staticmethod
    def content(repo: Repo, path: str) -> Answer:
        """Answer a file: its mise.toml, or its publish.yml.

        Returns:
            gh's answer.

        """
        if path == "mise.toml":
            listed = ",".join(repo.scopes)
            return body(filed(f'[env]\nORG_COMMIT_SCOPES = "{listed}"\n'.encode(), 60))
        if repo.publish is None:
            return GONE
        return body(filed(f"on:\n  {repo.publish}:\n".encode(), 60))

    @staticmethod
    def environment(
        repo: Repo, method: str, rest: str, sent: dict[str, object]
    ) -> Answer:
        """Answer a call for an environment, or for all of them.

        Returns:
            gh's answer.

        """
        name, _, policies = rest.partition("/")
        if not name:
            custom = {"custom_branch_policies": True}
            listed = [
                {
                    "name": name,
                    "deployment_branch_policy": None if held is None else custom,
                }
                for name, held in repo.environments.items()
            ]
            return body({"environments": listed})
        if not policies:
            repo.environments[name] = repo.environments.get(name) or {}
            return DONE
        held = repo.environments.get(name)
        if held is None:
            return GONE
        if method == "POST":
            held[max(held, default=0) + 1] = sent
        elif method == "DELETE":
            number = policies.rpartition("/")[2]
            if number not in map(str, held):
                return GONE
            del held[int(number)]
        rows = [{"id": number, **policy} for number, policy in held.items()]
        return body({"branch_policies": rows})

    @staticmethod
    def ruleset(repo: Repo, method: str, rest: str, sent: dict[str, object]) -> Answer:
        """Answer a call for a ruleset, or for all of them.

        Returns:
            gh's answer. The listing carries no rules, as GitHub's does not.

        """
        if method == "GET" and not rest:
            return body([
                {"id": number, "name": held.get("name"), "source_type": "Repository"}
                for number, held in repo.rulesets.items()
            ])
        if method == "POST":
            repo.rulesets[max(repo.rulesets, default=0) + 1] = sent
            return DONE
        if rest not in map(str, repo.rulesets):
            return GONE
        number = int(rest)
        if method == "GET":
            return body({"id": number, **repo.rulesets[number]})
        repo.rulesets[number] = sent
        return DONE


# --- The baseline drawn, and an organisation at it.

LABEL_NAME = st.from_regex(r"(kind: )?[a-z]{2,5}", fullmatch=True)
KEY = st.from_regex(r"(allow|has)_[a-z]{1,4}", fullmatch=True)


@dataclass(frozen=True)
class Baseline:
    """The three settings files, as drawn."""

    settings: dict[str, object]
    labels: dict[str, str]
    retired: list[str]
    environments: dict[str, list[dict[str, object]]]
    queue: dict[str, object]

    def label(self, name: str) -> dict[str, object]:
        """Write one of its labels.

        Returns:
            The label.

        """
        return {"name": name, "color": "c5def5", "description": self.labels[name]}

    def document(self) -> dict[str, object]:
        """Write the baseline's own file.

        Returns:
            The document.

        """
        return {
            **self.settings,
            "labels": [self.label(name) for name in self.labels],
            "retired_labels": self.retired,
        }

    def repo(self, scopes: list[str], visibility: str) -> Repo:
        """Make a repository that stands at the baseline.

        Returns:
            The repository.

        """
        areas = {
            f"{rb.AREA}{scope}": f"The {scope} part of this repository"
            for scope in scopes
        }
        labels: dict[str, dict[str, object]] = {
            name: {"name": name, "color": rb.AREA_COLOR, "description": said}
            for name, said in (areas | self.labels).items()
        }
        own: dict[str, object] = {"name": "its own", "color": "0", "description": None}
        return Repo(
            body={
                **self.settings,
                "web_commit_signoff_required": True,
                "default_branch": "main",
                "visibility": visibility,
            },
            labels={"its own": own} | labels,
            worn={},
            scopes=scopes,
            environments={
                name: dict(enumerate(copy.deepcopy(policies)))
                for name, policies in self.environments.items()
                if name != rb.PUBLISHING
            },
            rulesets={7: copy.deepcopy(self.queue)},
        )


REF: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries({
    "type": st.sampled_from(["branch", "tag"]),
    "name": st.sampled_from(["main", "v*", "next"]),
})
REFS = st.lists(REF, min_size=1, max_size=2, unique_by=json.dumps)
BASELINE = st.builds(
    Baseline,
    st.dictionaries(KEY, st.booleans() | st.text(max_size=3), min_size=1, max_size=3),
    st.dictionaries(LABEL_NAME, st.text(max_size=5), min_size=1, max_size=2),
    st.just(["Retired", "gone: x"]),
    st.fixed_dictionaries({rb.PUBLISHING: REFS, "audit": REFS}),
    st.fixed_dictionaries({
        "name": st.just("merge-queue"),
        "target": st.just("branch"),
        "rules": st.lists(RULE, max_size=2),
        "conditions": JSON,
    }),
)


def nothing(_forge: Forge, _repo: Repo, _baseline: Baseline) -> None:
    """Drift in nothing."""


def setting_changed(_forge: Forge, repo: Repo, baseline: Baseline) -> None:
    """Change a setting."""
    key = min(baseline.settings)
    repo.body[key] = [repo.body[key]]


def label_gone(_forge: Forge, repo: Repo, baseline: Baseline) -> None:
    """Delete a label."""
    del repo.labels[min(baseline.labels)]


def label_changed(_forge: Forge, repo: Repo, baseline: Baseline) -> None:
    """Recolour a label."""
    repo.labels[max(baseline.labels)]["color"] = "000000"


def label_retired(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Have GitHub add a label the baseline retires, in its own case."""
    repo.labels["retired"] = {"name": "retired"}


def label_worn(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Keep a retired label something open wears."""
    repo.labels["gone: x"] = {"name": "gone: x"}
    repo.worn["gone: x"] = [3, 5]


def area_stale(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Keep an area whose scope is dropped, its name one a path would cut."""
    repo.labels["Area: c#?/ %"] = {"name": "Area: c#?/ %"}


def claim_mutable(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Let the OIDC claim name the repository alone."""
    repo.immutable = False


def signoff_off(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Stop requiring a sign-off in the web editor."""
    repo.body["web_commit_signoff_required"] = False


def publishes(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Publish with no environment to publish from."""
    repo.publish = "push"


def publishes_for_others(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Hold a publish.yml others call, which needs no environment."""
    repo.publish = "workflow_call"


def environment_unnamed(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Have a job name an environment nobody decided."""
    repo.environments["pages"] = None


def environment_open(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Admit every ref to an environment."""
    repo.environments["audit"] = None


def environment_wider(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Admit one ref more to an environment."""
    held = repo.environments["audit"]
    assert held is not None
    held[9] = {"type": "branch", "name": "other"}


def protected(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Keep classic protection from before a transfer."""
    repo.protection = {
        "required_status_checks": {"contexts": ["a"], "checks": [{"context": "b"}]}
    }


def ruled(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Carry a ruleset of its own."""
    repo.rulesets[1] = {"name": "protect-main", "rules": []}


def ruled_namelessly(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Carry a ruleset GitHub gives no name of."""
    repo.rulesets[2] = {"rules": []}


def queue_gone(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Drop the merge queue."""
    del repo.rulesets[7]


def queue_changed(_forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Change what the merge queue is for."""
    repo.rulesets[7]["target"] = "tag"


def queue_not_offered(forge: Forge, repo: Repo, _baseline: Baseline) -> None:
    """Let the plan that offers a private repository the queue lapse."""
    forge.plan = "team"
    repo.body["visibility"] = "private"


def app_gone(forge: Forge, _repo: Repo, _baseline: Baseline) -> None:
    """Uninstall an App."""
    del forge.apps[rb.APPS[0]]


def app_narrowed(forge: Forge, _repo: Repo, _baseline: Baseline) -> None:
    """Install an App on some repositories alone."""
    forge.apps[rb.APPS[1]] = "selected"


def package_private(forge: Forge, _repo: Repo, _baseline: Baseline) -> None:
    """Push a package, which is private, from a public repository."""
    of_public: dict[str, object] = {"private": False}
    forge.packages.append({
        "name": "image",
        "visibility": "private",
        "repository": of_public,
    })


def package_of_none(forge: Forge, _repo: Repo, _baseline: Baseline) -> None:
    """Hold a private package no public repository is behind."""
    of_private: dict[str, object] = {"private": True}
    for repository in (None, of_private, {}):
        forge.packages.append({
            "name": "other",
            "visibility": "private",
            "repository": repository,
        })


@dataclass(frozen=True)
class Drift:
    """One way an organisation drifts, and what `check` says of it."""

    happens: Callable[[Forge, Repo, Baseline], None]
    # What one finding holds, as a pattern of `fnmatch`; empty where it is
    # no drift.
    said: str
    # Whether `apply` puts it back.
    written: bool = True


DRIFTS = [
    Drift(nothing, ""),
    Drift(setting_changed, " (baseline: "),
    Drift(label_gone, " has no * label"),
    Drift(label_changed, " label is not the baseline's"),
    Drift(label_retired, " still has the retired retired label"),
    Drift(label_worn, " still has the retired gone: x label", written=False),
    Drift(area_stale, " still has the stale Area: c#?/ % label"),
    Drift(claim_mutable, " OIDC sub claim is not immutable (false)"),
    Drift(signoff_off, " web commit signoff is false", written=False),
    Drift(publishes, " has publish.yml but no publish environment"),
    Drift(publishes_for_others, ""),
    Drift(
        environment_unnamed,
        " has an environment the baseline does not name: pages",
        written=False,
    ),
    Drift(protected, " has CLASSIC branch protection on main", written=False),
    Drift(ruled, " carries its OWN ruleset 'protect-main'", written=False),
    Drift(ruled_namelessly, ""),
    Drift(app_gone, "is not installed on the org", written=False),
    Drift(app_narrowed, "installation is 'selected', not 'all'", written=False),
    Drift(
        package_private,
        "package image is private, but its repository is public",
        written=False,
    ),
    Drift(package_of_none, ""),
]
# Two of a kind at once would be one finding, or another's.
REFS_DRIFT = [
    Drift(environment_open, "'s audit environment admits other refs"),
    Drift(environment_wider, "'s audit environment admits other refs"),
]
QUEUE_DRIFT = [
    Drift(queue_gone, " has no merge-queue ruleset"),
    Drift(queue_changed, "'s merge-queue ruleset is not the baseline's"),
    Drift(
        queue_not_offered,
        " carries the merge queue but GitHub no longer offers",
        written=False,
    ),
]


@st.composite
def drifting(draw: st.DrawFn) -> list[Drift]:
    """Draw the ways one repository drifts, none twice.

    Returns:
        The drifts.

    """
    drifts = draw(st.sets(st.sampled_from(DRIFTS), max_size=4))
    for kind in (REFS_DRIFT, QUEUE_DRIFT):
        drifts |= draw(st.sets(st.sampled_from(kind), max_size=1))
    # A label is gone or changed, where the baseline has one alone.
    if {label_gone, label_changed} <= {drift.happens for drift in drifts}:
        drifts = {drift for drift in drifts if drift.happens is not label_gone}
    return sorted(drifts, key=lambda drift: drift.said)


@dataclass
class Drawn:
    """An organisation of two repositories, the first of them drifting."""

    baseline: Baseline
    forge: Forge
    drifts: list[Drift]

    def run(
        self, mode: str, roster: Collection[str] = ("alpha", "beta")
    ) -> tuple[int, str, list[str]]:
        """Run the command over the organisation, against a roster.

        Returns:
            Its status, what it printed, and the head line of each finding.

        """
        members = [{"repo": name} for name in roster]
        with (
            settings(
                self.baseline.document(),
                self.baseline.environments,
                self.baseline.queue,
            ) as root,
            answering(self.forge, real=["yq"], PACKAGES_TOKEN=FAKE_CREDENTIAL),
        ):
            (root / POLICY).parent.mkdir()
            policy = {"population": {"repositories": members}}
            (root / POLICY).write_text(json.dumps(policy))
            status, out, err = ended("t", lambda: rb.main([mode]))
        return (
            status,
            out,
            [line for line in decoded.lines(err) if line.startswith("t: ")],
        )


@st.composite
def organisations(draw: st.DrawFn) -> Drawn:
    """Draw an organisation at a drawn baseline, then have it drift.

    Returns:
        The organisation.

    """
    baseline = draw(BASELINE)
    visibility = st.sampled_from(["public", "private"])
    scopes = st.lists(SCOPE, max_size=2, unique=True)
    repos = {
        name: baseline.repo(draw(scopes), draw(visibility))
        for name in ("alpha", "beta")
    }
    drifts = draw(drifting())
    if any(drift.happens is queue_not_offered for drift in drifts):
        repos["beta"].body["visibility"] = "public"
    forge = Forge(repos)
    for drift in drifts:
        drift.happens(forge, repos["alpha"], baseline)
    return Drawn(baseline, forge, drifts)


def each_once(expected: list[str], said: list[str]) -> None:
    """Assert that the findings are the ones expected, each of them once."""
    assert len(said) == len(expected), said
    for words in expected:
        assert len(fnmatch.filter(said, f"*{words}*")) == 1, (words, said)


@given(organisations())
def test_each_drift_is_a_finding(drawn: Drawn) -> None:
    """Green with the line of what was held; else each drift once."""
    status, out, said = drawn.run("check")
    expected = [drift.said for drift in drawn.drifts if drift.said]
    each_once(expected, said)
    assert status == (1 if expected else 0)
    assert ("2 repos checked" in out) == (not expected)
    assert not drawn.forge.writes


@given(organisations())
def test_apply_puts_back_what_it_can_write(drawn: Drawn) -> None:
    """What `check` names after it is never written; a second one changes nothing."""
    status, _, said = drawn.run("apply")
    assert (status, said) == (0, [])
    after = copy.deepcopy(drawn.forge.repos)
    assert drawn.run("apply")[0] == 0
    assert drawn.forge.repos == after
    _, _, left = drawn.run("check")
    expected = [d.said for d in drawn.drifts if d.said and not d.written]
    each_once(expected, left)


# --- A read that fails, or answers something else.

NAMES = st.sets(st.sampled_from(["gamma", "delta"]))


MODE = st.sampled_from(["check", "apply"])


# Which of a run's reads is given another answer, drawn first of all so that
# each of them is met.
AT = st.integers(0, 39)


def instead(
    drawn: Drawn, mode: str, at: int | str, answer: Answer
) -> tuple[str, int, list[str]]:
    """Run the command with one read of its own given another answer.

    `at` is the endpoint read, or draws which of them it is.

    Returns:
        The endpoint read, the status, and the head line of each finding.

    """
    fresh = copy.deepcopy(drawn.forge)
    drawn.run(mode)
    read = sorted({path for path in drawn.forge.read if "/beta" not in path})
    endpoint = at if isinstance(at, str) else read[at % len(read)]
    assert endpoint in read
    fresh.instead = {endpoint: answer}
    status, _, said = Drawn(drawn.baseline, fresh, drawn.drifts).run(mode)
    drawn.forge = fresh
    return endpoint, status, said


@given(AT, MODE, organisations())
def test_a_read_that_fails_is_red(at: int, mode: str, drawn: Drawn) -> None:
    """In both halves, and what it was to decide is not written."""
    refused = Answer(1, b"", b"gh: Server Error (HTTP 500)\n")
    endpoint, status, said = instead(drawn, mode, at, refused)
    assert status == 1
    assert said
    assert endpoint not in {
        path for _, path in drawn.forge.writes if "/labels/" in path
    }


def one_drift(happens: Callable[[Forge, Repo, Baseline], None]) -> Drawn:
    """Make an organisation whose one drift this is.

    Returns:
        The organisation.

    """
    main: list[dict[str, object]] = [{"type": "branch", "name": "main"}]
    baseline = Baseline(
        settings={"allow_a": True},
        labels={"aa": "", "hold": ""},
        retired=["Retired"],
        environments={rb.PUBLISHING: main, "audit": main},
        queue={"name": "merge-queue", "target": "branch", "rules": []},
    )
    forge = Forge({name: baseline.repo([], "public") for name in ("alpha", "beta")})
    happens(forge, forge.repos["alpha"], baseline)
    return Drawn(baseline, forge, [])


def listed_environment(name: str) -> Answer:
    """List one environment, which states the refs it admits.

    Returns:
        The answer.

    """
    custom = {"custom_branch_policies": True}
    return body({"environments": [{"name": name, "deployment_branch_policy": custom}]})


ALPHA = f"repos/{ORG}/alpha"
LISTED_ENVIRONMENTS = f"{ALPHA}/environments?per_page=100"


# The examples have a run ask for each thing GitHub does not hold that an
# answer can lead it to, and make a label GitHub has.
@given(AT, MODE, organisations(), prop_gh.answers(prop_gh.single(JSON)))
@example(f"{ALPHA}/labels/aa", "apply", one_drift(label_gone), body(None))
@example(f"{ALPHA}/labels/aa", "apply", one_drift(nothing), GONE)
@example(
    f"{ALPHA}/labels?per_page=100",
    "apply",
    one_drift(nothing),
    body([[{"name": "Retired"}]]),
)
@example(
    LISTED_ENVIRONMENTS,
    "check",
    one_drift(nothing),
    listed_environment(rb.PUBLISHING),
)
@example(
    LISTED_ENVIRONMENTS,
    "check",
    one_drift(environment_open),
    listed_environment("audit"),
)
@example(
    f"{ALPHA}/environments/audit/deployment-branch-policies?per_page=100",
    "apply",
    one_drift(nothing),
    body({"branch_policies": [{"id": 5, "type": "tag", "name": "v*"}]}),
)
@example(
    f"{ALPHA}/rulesets?includes_parents=false",
    "check",
    one_drift(nothing),
    body([{"id": 5, "name": "merge-queue"}]),
)
def test_any_answer_ends_in_a_verdict(
    at: int | str, mode: str, drawn: Drawn, answer: Answer
) -> None:
    """Red with a finding, or green with none; and `check` writes nothing."""
    _, status, said = instead(drawn, mode, at, answer)
    assert status == (1 if said else 0)
    assert mode == "apply" or not drawn.forge.writes


@given(organisations(), MODE, NAMES, NAMES)
def test_a_population_not_the_roster_s_is_not_walked(
    drawn: Drawn, mode: str, unseen: set[str], extra: set[str]
) -> None:
    """Each name on one side alone is a finding, and nothing else is asked."""
    drawn.forge.repos |= dict.fromkeys(extra, drawn.forge.repos["beta"])
    members = {"alpha", "beta"} | unseen
    status, _, said = drawn.run(mode, members)
    differs = members ^ drawn.forge.repos.keys()
    if differs:
        assert (status, len(said)) == (1, len(differs))
        assert drawn.forge.read == [f"orgs/{ORG}/repos?per_page=100"]
        assert not drawn.forge.writes


@given(organisations(), st.integers(0, 40), prop_gh.SAID)
def test_a_refused_write_stops_the_apply(drawn: Drawn, at: int, said: bytes) -> None:
    """The write is named with gh's words, and none is made after it."""
    counted = 0

    def answer(call: Call) -> Answer:
        nonlocal counted
        writes = len(drawn.forge.writes)
        reply = drawn.forge(call)
        if len(drawn.forge.writes) == writes:
            return reply
        counted += 1
        return Answer(1, b"", said) if counted > at else reply

    with settings(
        drawn.baseline.document(), drawn.baseline.environments, drawn.baseline.queue
    ):
        run = rb.Apply()
        with answering(answer, real=["yq"]):
            status, _, err = ended("t", lambda: run.apply("alpha"))
    assert counted <= at + 1
    assert status == (1 if counted > at else 0)
    assert err.startswith("t: failed: alpha: ") == bool(status)
