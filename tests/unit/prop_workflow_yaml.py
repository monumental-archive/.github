"""workflow_yaml.py's readers, on workflows nobody wrote and answers yq never gave.

The properties of `test_workflow_yaml.py`'s fixed rows (#3567, #3654),
over the files of tests/support/prop_workflows.py, each read by the
belt's own yq.

- Round trip (T): each reader gives what the file drawn says, record by
  record: every comment, key, value and scalar where it stands, and each
  `uses` of a job or a step, through an alias too. `runs` is
  prop_run_values.py's.
- Refusal (R): a file yq loses a comment of is refused by name, with that
  comment and no other in the words, never read without it.
- Round trip (T): `steps`, `events`, `held` and `runs_on` give what a
  document's own keys name, in each form they take.
- Refusal (R): on a document of any shape they give a value or refuse it,
  and so does every reader on anything yq answers: its status, its words,
  any number of documents, and records whose every field is right or any
  JSON at all. The refusal names the file.
- Refusal (R): any bytes at all are handed to yq as their text, or refused
  before yq starts, by the file and git's line: not UTF-8, or a character
  that ends a line in YAML alone. So is a file that cannot be read.
- Round trip (T): a value that is an alias is read at the last anchor of
  its name above it, or refused where yq names none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import functools
import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, workflow_yaml
from tests.support import prop_workflows as drawn
from tests.support.answering import Answer, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable


@given(drawn.workflows())
def test_every_key_and_value_is_where_it_stands(workflow: drawn.Workflow) -> None:
    """A node each, in file order, an item of a block list at its dash."""
    with workflow.planted() as path:
        assert workflow_yaml.nodes(path) == workflow.nodes


@given(drawn.workflows())
def test_every_scalar_is_its_text_line_and_style(workflow: drawn.Workflow) -> None:
    """A record each, a block on its header's line, and none for an alias."""
    with workflow.planted() as path:
        assert workflow_yaml.scalars(path) == workflow.scalars


@given(drawn.workflows())
def test_every_uses_is_read(workflow: drawn.Workflow) -> None:
    """Its place, its reference, its line, the comment beside it, its holder."""
    with workflow.planted() as path:
        assert workflow_yaml.uses(path) == workflow.uses


@given(drawn.workflows())
def test_every_comment_is_where_it_stands(workflow: drawn.Workflow) -> None:
    """A remark each, in file order; the file refused by any yq loses."""
    lost = workflow.lost()
    with workflow.planted() as path:
        found = outcome(lambda: workflow_yaml.remarks(path))
    if not lost:
        assert found == workflow.remarks
        return
    assert isinstance(found, decoded.UndecodableError)
    assert (found.subject, str(found)) == (
        str(path),
        f"its comments and yq's differ: {lost} only in the text, [] only in yq's",
    )


@given(
    st.text(st.characters(exclude_characters="@"), max_size=12),
    st.one_of(st.none(), st.text(max_size=12)),
)
def test_a_pin_is_what_follows_the_first_at(name: str, pin: str | None) -> None:
    """All of it, a second `@` too; empty for a reference with none."""
    reference = name if pin is None else f"{name}@{pin}"
    used = workflow_yaml.Uses(1, 1, "jobs/j", reference, "", "", {})
    assert used.pin == (pin or "")


# What `on` holds, and the events it names.
type Case[T] = tuple[object, T]
CONFIGURED = st.one_of(st.none(), JSON)


def configured(held: dict[str, object]) -> Case[dict[str, object]]:
    """Pair a mapping of events with what it names.

    Returns:
        The mapping, and it with nothing in place of no value.

    """
    return held, {name: {} if one is None else one for name, one in held.items()}


ON: st.SearchStrategy[Case[dict[str, object]]] = st.one_of(
    st.text(max_size=8).map(lambda name: (name, {name: {}})),
    st.lists(st.text(max_size=8), max_size=3).map(
        lambda names: (names, {name: {} for name in names})
    ),
    st.dictionaries(st.text(max_size=8), CONFIGURED, max_size=3).map(configured),
    st.just((None, {})),
)


@given(ON)
def test_events_are_what_on_names(case: Case[dict[str, object]]) -> None:
    """A name, a list or a mapping, and nothing for no value or no `on`."""
    on, named = case
    assert workflow_yaml.events({"on": on}) == named
    assert workflow_yaml.events({}) == {}


# What a `permissions` states, and what it grants.
GRANTS: st.SearchStrategy[Case[dict[str, str]]] = st.one_of(
    st.dictionaries(st.text(max_size=8), st.text(max_size=8), max_size=3).map(
        lambda held: (held, held)
    ),
    st.sampled_from([
        (word, dict(granted)) for word, granted in workflow_yaml.SHORTHANDS.items()
    ]),
    st.just((None, {})),
)


@given(
    st.dictionaries(st.text(max_size=4), st.none() | GRANTS, max_size=4),
    st.none() | GRANTS,
)
def test_a_job_holds_its_own_grants_or_the_workflows(
    jobs: dict[str, Case[dict[str, str]] | None], top: Case[dict[str, str]] | None
) -> None:
    """Its own where it states any; refused by name where neither does."""
    document: dict[str, object] = {
        "jobs": {
            name: {} if own is None else {"permissions": own[0]}
            for name, own in jobs.items()
        }
    }
    if top is not None:
        document["permissions"] = top[0]
    silent = [name for name, own in jobs.items() if own is None]
    if top is None and silent:
        with pytest.raises(decoded.UndecodableError) as refused:
            workflow_yaml.held(document)
        assert str(refused.value).startswith(f"jobs.{silent[0]} states no permissions")
        return
    want = {name: own or top for name, own in jobs.items()}
    assert workflow_yaml.held(document) == {
        name: held[1] for name, held in want.items() if held is not None
    }


LABEL = st.text(max_size=8)
LABELS: st.SearchStrategy[Case[list[str]]] = st.one_of(
    LABEL.map(lambda label: (label, [label])),
    st.lists(LABEL, max_size=3).map(lambda labels: (labels, labels)),
)


@given(LABELS, st.none() | LABEL, st.sampled_from(["alone", "group", "both", "null"]))
def test_runs_on_names_its_group_and_labels(
    labels: Case[list[str]], group: str | None, form: str
) -> None:
    """A label, a list, a group, a group and labels, no value; None for none."""
    written, named = labels
    forms: dict[str, Case[workflow_yaml.RunsOn]] = {
        "alone": (written, workflow_yaml.RunsOn(None, named)),
        "group": ({"group": group}, workflow_yaml.RunsOn(group, [])),
        "both": (
            {"group": group, "labels": written},
            workflow_yaml.RunsOn(group, named),
        ),
        "null": (None, workflow_yaml.RunsOn(None, [])),
    }
    stated, want = forms[form]
    assert workflow_yaml.runs_on({"runs-on": stated}) == want
    assert workflow_yaml.runs_on({}) is None


@given(st.lists(st.dictionaries(st.text(max_size=8), JSON, max_size=3), max_size=3))
def test_steps_are_the_mappings_listed(held: list[dict[str, object]]) -> None:
    """Each as it is, in order; none for a job that lists none."""
    assert workflow_yaml.steps({"steps": held}) == held
    assert workflow_yaml.steps({}) == []


# A key a reader looks for, its value of the right shape or any at all.
SHAPES: st.SearchStrategy[object] = st.one_of(
    JSON,
    drawn.EVENTS,
    drawn.PERMISSIONS,
    drawn.RUNS_ON,
    st.lists(JSON, max_size=3),
    st.dictionaries(
        st.text(max_size=4),
        st.dictionaries(
            st.just("permissions"),
            st.one_of(
                drawn.PERMISSIONS,
                st.dictionaries(st.text(max_size=4), JSON, max_size=2),
                JSON,
            ),
        ),
        max_size=2,
    ),
    st.fixed_dictionaries({}, optional={"group": JSON, "labels": JSON}),
)
KEYS = ("on", "jobs", "permissions", "steps", "runs-on")
ANY = st.fixed_dictionaries({}, optional=dict.fromkeys(KEYS, SHAPES))
OF_A_DOCUMENT: tuple[Callable[[dict[str, object]], object], ...] = (
    workflow_yaml.jobs,
    workflow_yaml.steps,
    workflow_yaml.events,
    workflow_yaml.held,
    workflow_yaml.runs_on,
)


@given(ANY)
def test_a_document_of_any_shape_is_read_or_refused(
    document: dict[str, object],
) -> None:
    """What a file another party wrote can hold, in the belt's refusal or read."""
    for read in OF_A_DOCUMENT:
        found = outcome(functools.partial(read, document))
        if isinstance(found, findings.RefusedError):
            assert isinstance(found, decoded.UndecodableError)


# Each reader of a file, and a record of what its expression answers, every
# field of it right.
# Most at the first line's start, where the text below has what is not plain.
PLACES = st.sampled_from([1, 1, 1, 1, 2, 4])
STRINGS = st.text(max_size=6)
STYLES = st.sampled_from(["", "tagged", "<unknown>", "single", "literal", "folded"])
PLACED: dict[str, st.SearchStrategy[object]] = {"line": PLACES, "column": PLACES}
SCALAR = PLACED | {"path": STRINGS, "key": st.booleans(), "text": STRINGS}
FIELDS: dict[str, dict[str, st.SearchStrategy[object]]] = {
    "nodes": PLACED | {"path": STRINGS, "key": st.booleans(), "item": st.booleans()},
    "scalars": SCALAR | {"style": STYLES},
    "runs": PLACED
    | {
        "style": STYLES,
        "shell": st.none() | STRINGS,
        "name": st.none() | STRINGS,
        "path": STRINGS,
        "null": st.booleans(),
        "run": STRINGS,
    },
    "uses": PLACED
    | {
        "style": STYLES,
        "start": PLACES,
        "path": STRINGS,
        "uses": STRINGS,
        "comment": STRINGS,
        "holder": st.dictionaries(STRINGS, JSON, max_size=2),
    },
}


def mostly(right: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw a value of the right shape, and one time in 16 any JSON at all.

    `|` would give each kind of JSON the weight of the right shape.

    Returns:
        The strategy.

    """
    return st.integers(0, 15).flatmap(lambda drawn: JSON if drawn == 15 else right)


def recorded(fields: dict[str, st.SearchStrategy[object]]) -> st.SearchStrategy[object]:
    """Draw a list of records, any of whose fields may be wrong.

    Returns:
        The strategy.

    """
    right: st.SearchStrategy[object] = st.fixed_dictionaries(fields)
    wrong: st.SearchStrategy[object] = st.builds(
        lambda record, name, value: record | {name: value},
        st.fixed_dictionaries(fields),
        st.sampled_from(sorted(fields)),
        JSON,
    )
    one = st.integers(0, 7).flatmap(lambda drawn: wrong if drawn == 7 else right)
    listed: st.SearchStrategy[object] = st.lists(mostly(one), max_size=3)
    return mostly(listed)


ANSWERS: dict[str, st.SearchStrategy[object]] = {
    "nodes": recorded(FIELDS["nodes"]),
    "scalars": recorded(FIELDS["scalars"]),
    "runs": st.fixed_dictionaries({
        "anchors": recorded(PLACED | {"name": st.sampled_from(["a", "-"])}),
        "runs": recorded(FIELDS["runs"]),
    }),
    "uses": st.fixed_dictionaries({
        "workflow": mostly(st.booleans()),
        "uses": recorded(FIELDS["uses"]),
    }),
    "remarks": st.fixed_dictionaries({
        "scalars": recorded(PLACED | {"text": STRINGS}),
        "comments": mostly(st.lists(mostly(STRINGS), max_size=3)),
    }),
    "document": st.dictionaries(STRINGS, JSON, max_size=2),
}
READERS: dict[str, Callable[[Path], object]] = {
    "nodes": workflow_yaml.nodes,
    "scalars": workflow_yaml.scalars,
    "runs": workflow_yaml.runs,
    "uses": workflow_yaml.uses,
    "remarks": workflow_yaml.remarks,
    "document": workflow_yaml.document,
}
# A file's text beside the answer: what a place in it is read of.
SHOWN = st.sampled_from(["*a", "- - a", "|", ">-", "'a # b' # c", "  # a", ""])
TEXT = st.lists(
    st.one_of(SHOWN, SHOWN, st.text("a- &*!'\"|>#:[,\ufeff", max_size=8)),
    min_size=1,
    max_size=4,
).map("\n".join)


@pytest.mark.parametrize("name", sorted(READERS))
@given(data=st.data(), text=TEXT)
def test_any_answer_is_read_or_refused_by_the_file(
    name: str, data: st.DataObject, text: str
) -> None:
    """Whatever yq says, and however it ends: its words where it fails."""
    one = mostly(ANSWERS[name]).map(json.dumps)
    several = st.lists(one, max_size=2).map("\n".join)
    how = data.draw(st.integers(0, 7))
    printed = (
        data.draw(st.binary(max_size=12))
        if how == 7
        else data.draw(several if how == 6 else one).encode()
    )
    status = data.draw(st.sampled_from([0, 0, 0, 0, 1, -9]))
    said = data.draw(st.sampled_from([b"", b"Error: bad\n", b"\xff"]))
    answer = Answer(status, printed, said)
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "w.yml"
        path.write_text(text)
        with answering(lambda _: answer):
            found = outcome(lambda: READERS[name](path))
    if not isinstance(found, findings.RefusedError):
        assert status == 0
        return
    assert isinstance(found, decoded.UndecodableError)
    assert found.subject == str(path)
    if status:
        words = decoded.shown_text(said).strip()
        assert str(found) == (words or f"yq exited {status}")


# What ends a line in YAML and not in git, a CR where no LF follows it.
FOUR = "\r\x85\u2028\u2029"
KEPT = st.one_of(
    st.sampled_from(["a: 1", "# b", "\n", "\n", "\r\n", "\ufeff", "\f", "\v", "\x1c"]),
    st.text(max_size=3),
)
SOURCE = st.one_of(
    st.lists(KEPT.filter(lambda text: not set(text) & set(FOUR)), max_size=6),
    st.lists(st.one_of(KEPT, st.sampled_from(FOUR)), max_size=8),
).map(lambda pieces: "".join(pieces).encode())
# The same, a byte no UTF-8 holds somewhere in it.
BROKEN = st.builds(lambda head, tail: head + b"\xff" + tail, SOURCE, SOURCE)


def refusal(source: bytes) -> str | None:
    """Say why the bytes of a workflow are not read.

    Returns:
        The refusal's words, or None for a text yq is given.

    """
    try:
        text = source.decode().replace("\r\n", "\n")
    except UnicodeDecodeError as err:
        return f"not UTF-8: byte {err.start} cannot be decoded"
    for number, line in enumerate(text.split("\n"), start=1):
        for char in line:
            if char in FOUR:
                return (
                    f"line {number} holds a U+{ord(char):04X}, which ends a line"
                    " in YAML and not in git"
                )
    return None


@given(st.one_of(SOURCE, SOURCE, BROKEN))
def test_any_bytes_are_given_to_yq_or_refused_before_it(source: bytes) -> None:
    """By every reader alike: the text without its mark, or the file's refusal."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "w.yml"
        path.write_bytes(source)
        with answering(lambda _: Answer(1, err=b"no")) as tools:
            found = [
                *(outcome(functools.partial(read, path)) for read in READERS.values()),
                outcome(lambda: workflow_yaml.load_document(source)),
            ]
    refused = [one for one in found if isinstance(one, decoded.UndecodableError)]
    assert [one.subject for one in refused] == [*([str(path)] * len(READERS)), ""]
    words = refusal(source)
    assert {str(one) for one in refused} == {words or "no"}
    given_to = [call.stdin for call in tools.calls]
    if words is not None:
        assert given_to == []
        return
    text = source.replace(b"\r\n", b"\n")
    mark = "\ufeff".encode()
    assert given_to == [*([text.removeprefix(mark)] * len(READERS)), text]


@given(st.sampled_from(sorted(READERS)), st.sampled_from(["absent", "directory"]))
def test_a_file_that_cannot_be_read_is_refused_before_yq(name: str, kind: str) -> None:
    """In the system's words, by its path."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "w.yml"
        if kind == "directory":
            path.mkdir()
        with answering(lambda _: None) as tools:
            found = outcome(lambda: READERS[name](path))
    code = errno.EISDIR if kind == "directory" else errno.ENOENT
    assert isinstance(found, decoded.UndecodableError)
    assert (found.subject, str(found), tools.calls) == (
        str(path),
        f"[Errno {code}] {os.strerror(code)}: {str(path)!r}",
        [],
    )


ANCHORED = st.lists(st.sampled_from(["&a x", "&b x", "x"]), max_size=4)


@given(ANCHORED, ANCHORED)
def test_an_alias_is_read_at_the_last_anchor_above_it(
    above: list[str], below: list[str]
) -> None:
    """Whatever other anchors the file has, of its name or of another."""
    lines = [*above, "*a", *below]
    at = len(above) + 1
    answer = {
        "anchors": [
            {"name": line[1], "line": number, "column": 1}
            for number, line in enumerate(lines, start=1)
            if line.startswith("&")
        ],
        "runs": [
            {"line": at, "column": 1, "style": "", "null": False, "run": "x"}
            | {"path": "jobs/j/steps/0", "name": None, "shell": None}
        ],
    }
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "w.yml"
        path.write_text("\n".join(lines))
        with answering(lambda _: Answer(out=json.dumps(answer).encode())):
            found = outcome(lambda: workflow_yaml.runs(path))
    named = [number for number, line in enumerate(above, start=1) if line[:2] == "&a"]
    if not named:
        assert isinstance(found, decoded.UndecodableError)
        assert (found.subject, str(found)) == (
            str(path),
            "no anchor stands above *a",
        )
        return
    want = workflow_yaml.Run(
        named[-1], "", "x", None, None, "jobs/j/steps/0", alias=False
    )
    assert found == [want]
