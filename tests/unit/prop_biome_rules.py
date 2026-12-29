"""biome_rules.py, on any schema biome publishes and any config of the org's.

The properties of `test_biome_rules.py`'s fixed rows (#3665), over
generated schemas, biome and the network answered in this process:

- Round trip (T): of a schema written as biome's, the rules of nursery
  and of every other group are read back, each half sorted.
- Refusal (R): any other document is refused by name, never read as a
  nursery with every rule named, and never ends in a traceback.
- Conservation (C): the command is red exactly when a nursery rule, a
  stable rule or a stable rule's domain is not named, and skips exactly
  when the schema could not be fetched.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import biome_rules, decoded, findings, typed_std
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "audit:biome-rules"
RULE = st.from_regex(r"(no|use)[A-Z][a-z]{0,6}", fullmatch=True)
RULES = st.sets(RULE, max_size=5)
GROUP = st.sampled_from(["a11y", "style", "suspicious"])
DOMAIN = st.sampled_from(["react", "vue", "project"])


def schema(groups: dict[str, set[str]], more: object = None) -> dict[str, object]:
    """Write a schema as biome publishes it: each group in its wrapper.

    `more` is a property of `Rules` that is no group.

    Returns:
        The document.

    """
    named: dict[str, object] = {"preset": {"type": "string"}, "zz": more}
    defs: dict[str, object] = {"Plain": {"type": "string"}}
    for group, rules in groups.items():
        named[group] = {
            "anyOf": [{"$ref": f"#/$defs/SeverityOr{group}"}, {"type": "null"}]
        }
        defs[f"SeverityOr{group}"] = {
            "anyOf": [{"$ref": "#/$defs/Plain"}, {"$ref": f"#/$defs/{group}"}]
        }
        switched = [*biome_rules.SWITCHES, *rules]
        defs[group] = {"properties": dict.fromkeys(switched, more)}
    return {"$defs": {**defs, "Rules": {"properties": named}}, "title": more}


SCALAR = JSON.filter(lambda value: not isinstance(value, dict))


@given(RULES, st.dictionaries(GROUP, RULES), SCALAR)
def test_a_schema_s_rules_are_read_back(
    nursery: set[str], stable: dict[str, set[str]], more: object
) -> None:
    """Nursery's apart, and no group's switches among them."""
    document = json.dumps(schema({"nursery": nursery, **stable}, more)).encode()
    found = biome_rules.shipped(biome_rules.definitions(document))
    assert found == (sorted(nursery), sorted(set().union(*stable.values())))


@given(
    st.one_of(
        st.binary(),
        JSON.map(lambda value: json.dumps(value).encode()),
        st.dictionaries(GROUP, RULES).map(lambda g: json.dumps(schema(g)).encode()),
        JSON.map(lambda v: json.dumps({"$defs": {"Rules": v}}).encode()),
        JSON.map(
            lambda v: json.dumps({"$defs": {"Rules": {"properties": v}}}).encode()
        ),
    )
)
def test_any_other_document_is_refused(document: bytes) -> None:
    """Stable groups and no nursery is one of them."""
    with pytest.raises(decoded.UndecodableError):
        biome_rules.shipped(biome_rules.definitions(document))


@given(JSON, st.sampled_from(["nursery", "SeverityOrnursery", "Rules"]))
def test_a_damaged_definition_is_read_or_refused(value: object, name: str) -> None:
    """One definition of the way to a rule, replaced: no traceback."""
    document = schema({"nursery": {"noA"}, "style": {"useB"}})
    defs = decoded.as_object(document["$defs"], "$defs")
    defs[name] = value
    with contextlib.suppress(decoded.UndecodableError):
        assert biome_rules.shipped(defs).stable == ["useB"]


@given(st.lists(RULE, unique=True), st.dictionaries(RULE, JSON), st.none() | JSON)
def test_exactly_the_unnamed_nursery_rules_are_refused(
    rules: list[str], named: dict[str, object], other: object
) -> None:
    """On or off names one; a config that is not one is refused by its file."""
    whole = {"linter": {"rules": {"nursery": named}}} if other is None else other
    unnamed = [rule for rule in rules if other is not None or rule not in named]
    refused = None
    with tempfile.TemporaryDirectory() as scratch:
        config = Path(scratch) / "biome-org.json"
        config.write_text(json.dumps(whole))
        try:
            biome_rules.nursery_named("1.2.3", rules, config)
        except findings.RefusedError as refusal:
            refused = refusal
    if refused is not None and refused.subject:
        assert other is not None
        assert refused.subject == str(config)
    elif unnamed:
        assert refused is not None
        assert refused.detail == (*unnamed, *biome_rules.RULES_ADVICE)
    else:
        assert refused is None


@given(st.lists(DOMAIN, max_size=3), st.sampled_from(["", "react", "vue\tx\ty"]))
def test_a_table_that_does_not_read_is_refused(carried: list[str], bad: str) -> None:
    """In place of its unnamed domains; a rule unexplained is said with it."""
    listed = "".join(f"- Name: {name}\n" for name in carried)
    explained = f"Domains\n\n{listed}\nDescription\n".encode()

    def answer(call: Call) -> Answer:
        return Answer(1) if call.argv[2] == "noX" else Answer(out=explained)

    with tempfile.TemporaryDirectory() as scratch, answering(answer):
        table = Path(scratch) / "biome-domains.tsv"
        table.write_text(f"{bad}\n")
        got = ended(
            TASK, lambda: biome_rules.domains_named("1.2.3", ["noX", "useY"], table)
        )
    refused = [line for line in got.err.splitlines() if line.startswith(TASK)]
    assert got.status == 1
    assert sum(f"{table}:1: " in line for line in refused) == int(bool(bad))
    assert len(refused) == 1 + int(bool(bad or carried))


@given(
    st.tuples(st.just(0) | st.integers(-15, 255), st.booleans()),
    st.none() | st.integers(min_value=100, max_value=599) | st.just(200),
    st.dictionaries(RULE, st.booleans(), max_size=3),
    st.dictionaries(RULE, st.none() | st.lists(DOMAIN, max_size=2), max_size=3),
    st.sets(DOMAIN),
)
def test_the_command_is_red_exactly_where_something_is_unnamed(
    version: tuple[int, bool],
    fetched: int | None,
    nursery: dict[str, bool],
    stable: dict[str, list[str] | None],
    tabled: set[str],
) -> None:
    """A biome that will not say its version, a schema not had, or the names."""
    status, says = version
    groups = {"nursery": {*nursery}, "style": {*stable}}
    # A schema with no group to read is refused, never read as all named.
    document = json.dumps(schema(groups) if tabled else {"$defs": {}})

    def answer(call: Call) -> Answer:
        if call.argv[1] == "--version":
            return Answer(status, b"Version: 1.2.3\n" if says else b"nightly\n")
        carried = stable[call.argv[2]]
        if carried is None:
            return Answer(1)
        named = "".join(f"- Name: {name}\n" for name in carried)
        return Answer(out=f"Domains\n\n{named}\nDescription\n".encode())

    def answered(request: object, *, timeout: float) -> typed_std.Answer:
        assert timeout == biome_rules.FETCH_SECONDS
        assert getattr(request, "full_url", "").endswith("/1.2.3/schema.json")
        if fetched is None:
            raise typed_std.NoAnswerError("the schema", "no route")
        return typed_std.Answer(fetched, document.encode(), "")

    with (
        tempfile.TemporaryDirectory() as scratch,
        answering(answer),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(typed_std, "answered", answered)
        patched.setattr(biome_rules, "MISE", Path(scratch))
        block = {rule: "off" for rule, named in nursery.items() if named}
        config = {"linter": {"rules": {"nursery": block}}}
        (Path(scratch) / "biome-org.json").write_text(json.dumps(config))
        rows = "".join(f"{name}\torg\tuseX\n" for name in sorted(tabled))
        (Path(scratch) / "biome-domains.tsv").write_text(rows)
        got = ended(TASK, lambda: biome_rules.main([]))
    if status or not says:
        assert (got.status, got.out) == (1, "")
        return
    if fetched is None or fetched // 100 != len("ok"):
        assert got == (0, f"{TASK}: schema for 1.2.3 unreachable, skipped\n", "")
        return
    if not tabled:
        why = "biome 1.2.3: Rules is not an object"
        assert got == (1, "", f"{TASK}: {why}\n")
        return
    carried = {name for names in stable.values() for name in names or []}
    unexplained = [rule for rule in stable if stable[rule] is None]
    red = not all(nursery.values()) or unexplained or carried - tabled
    assert got.status == int(bool(red))
    if not red:
        assert got.out == (
            f"{TASK}: biome 1.2.3: all {len(nursery)} nursery rules are named,"
            f" and every domain the {len(stable)} stable rules carry\n"
        )
