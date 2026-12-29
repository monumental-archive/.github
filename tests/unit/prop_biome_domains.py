"""biome_domains.py, on tables, configs and explanations nobody wrote down.

The properties of `test_biome_domains.py`'s fixed rows (#3665), biome and
git answered in this process:

- Round trip (T): a table's rows read back as written, and an
  explanation's domains and first trigger list as biome printed them.
- Refusal (R): the first row of another shape is refused by its file and
  line; a file that is no text, a version that is none and an explanation
  that is no text are refused by name, never in a traceback.
- Conservation (C): the config and the nursery table differ by exactly
  the rules one names and the other does not; the command is red exactly
  when a row, a rule or a domain disagrees.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import biome_domains, findings
from tests.support.answering import Answer, Call, answering
from tests.support.biome_domains import TASK
from tests.support.ended import ended
from tests.support.prop_json import JSON

STATUS = st.integers(min_value=-15, max_value=255)
# A field: any visible text with no comment, comma or tab in it.
FIELD = st.text(
    st.characters(
        exclude_categories=["Cc", "Cs", "Zl", "Zp", "Zs"], exclude_characters="#,"
    ),
    min_size=1,
    max_size=8,
)
NAME = st.from_regex(r"[a-z][a-zA-Z]{0,8}", fullmatch=True)
TRIGGER = st.from_regex(r"(@[a-z]{1,5}/)?[a-z][a-z.-]{0,8}", fullmatch=True)
NOISE = st.lists(st.sampled_from(["", "# a note", "  ", "\t# a note"]), max_size=2)
SCANS = st.lists(st.sampled_from(["identity", "org"]) | FIELD | st.just(""), min_size=1)

IDENTITY = st.builds(
    biome_domains.Domain,
    FIELD,
    st.just("identity"),
    FIELD,
    st.lists(FIELD, min_size=1, max_size=3).map(tuple),
)
ORG = st.builds(biome_domains.Domain, FIELD, st.just("org"), FIELD, st.just(()))


def line(row: biome_domains.Domain) -> str:
    """Write one domain row.

    Returns:
        Its line.

    """
    fields = [row.name, row.kind, row.rule]
    return "\t".join([*fields, ",".join(row.triggers)] if row.triggers else fields)


def table(rows: list[tuple[list[str], str, str]]) -> str:
    """Write a table: each row after its noise, a comment after it or none.

    Returns:
        The text.

    """
    return "".join(
        "".join(f"{some}\n" for some in noise) + f"{row}{after}\n"
        for noise, row, after in rows
    )


AFTER = st.sampled_from(["", " # why", "  "])


@given(st.lists(st.tuples(NOISE, IDENTITY | ORG, AFTER)))
def test_a_domain_table_reads_back(
    rows: list[tuple[list[str], biome_domains.Domain, str]],
) -> None:
    """Every row of both kinds, in order."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "domains.tsv"
        path.write_text(
            table([(noise, line(row), after) for noise, row, after in rows])
        )
        assert biome_domains.domains(path) == [row for _, row, _ in rows]


@given(st.lists(st.tuples(NOISE, st.tuples(FIELD, FIELD), AFTER)))
def test_a_nursery_table_reads_back(
    rows: list[tuple[list[str], tuple[str, str], str]],
) -> None:
    """Every rule and its domain, in order."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "nursery.tsv"
        path.write_text(
            table([(noise, "\t".join(row), after) for noise, row, after in rows])
        )
        assert biome_domains.nursery(path) == [row for _, row, _ in rows]


@given(st.lists(IDENTITY | ORG, max_size=3), NOISE, FIELD, SCANS)
def test_the_first_row_of_another_shape_is_refused(
    good: list[biome_domains.Domain], noise: list[str], first: str, rest: list[str]
) -> None:
    """By its file, its line and its text; a row of a good shape is read."""
    # A row's text ends at its last field: an empty one there is no field.
    fields = "\t".join([first, *rest]).strip().split("\t")
    full = "" not in fields
    row = "\t".join(fields)
    domain = full and (
        (len(fields) == len("four") and fields[1] == "identity")
        or (len(fields) == len("org") and fields[1] == "org")
    )
    text = table([(noise, row, "")])
    at = len(good) + len(noise) + 1
    readers = (
        (biome_domains.domains, "".join(f"{line(r)}\n" for r in good), at, domain),
        (biome_domains.nursery, "", len(noise) + 1, full and len(fields) == len("ab")),
    )
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "table.tsv"
        for reader, before, number, reads in readers:
            path.write_text(before + text)
            if reads:
                assert reader(path)
                continue
            with pytest.raises(findings.RefusedError) as refused:
                reader(path)
            assert str(refused.value).startswith(f"{path}:{number}: ")
            assert str(refused.value).endswith(f": {row}")


@given(st.binary(), st.sampled_from([biome_domains.domains, biome_domains.nursery]))
def test_any_file_is_read_or_refused(data: bytes, reader: object) -> None:
    """No bytes end in a traceback."""
    assert callable(reader)
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "table.tsv"
        path.write_bytes(data)
        try:
            rows = reader(path)
        except findings.RefusedError as refused:
            assert str(refused)
        else:
            assert isinstance(rows, list)


VERSION = st.from_regex(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", fullmatch=True)


@given(STATUS | st.just(0), VERSION, st.none() | st.binary())
def test_a_version_is_read_or_refused(
    status: int, version: str, other: bytes | None
) -> None:
    """Only from a run that ended 0 and printed one."""
    printed = f"Version: {version}\n".encode() if other is None else b"\xff " + other
    refused = said = None
    with answering(lambda _: Answer(status, printed)):
        try:
            said = biome_domains.version()
        except findings.RefusedError as refusal:
            refused = str(refusal)
    if status:
        assert refused == f"biome --version exited {status}"
    elif other is None:
        assert said == version
    elif said is None:
        assert refused is not None
        assert refused.startswith('biome --version printed "')
    else:
        assert biome_domains.VERSION.fullmatch(said)


class Section(NamedTuple):
    """One domain as `biome explain` prints it: no name, no triggers, or both."""

    name: str
    triggers: list[str]

    def text(self) -> str:
        """Print it as biome does.

        Returns:
            Its lines.

        """
        head = f"- Name: {self.name}".rstrip() + "\n- The rule is recommended\n"
        if not self.triggers:
            return head
        listed = "".join(f"  - {name}@>=1.0.0\n" for name in self.triggers)
        said = "- The rule is enabled when one of these dependencies are detected:\n"
        return f"{head}{said}{listed}\n"


SECTION = st.builds(Section, NAME | st.just(""), st.lists(TRIGGER, max_size=3))


def explanation(sections: list[Section]) -> str:
    """Print a rule's explanation, a decoy before and after its domains.

    Returns:
        The text.

    """
    domains = "".join(section.text() for section in sections)
    head = f"Domains\n\n{domains}" if sections else ""
    return (
        "Summary\n\n- Name: decoy\n- No fix available.\n\n"
        f"{head}\nDescription\n\n- Name: prose\n"
    )


@given(st.lists(SECTION, max_size=3))
def test_an_explanation_reads_back(sections: list[Section]) -> None:
    """Every domain, and the first list of triggers without its floors."""
    text = explanation(sections)
    assert biome_domains.domains_of(text) == [section.name for section in sections]
    first = next((s.triggers for s in sections if s.triggers), [])
    assert biome_domains.triggers_of(text) == ",".join(first)


@given(STATUS | st.just(0), st.text().map(str.encode) | st.binary())
def test_any_explanation_is_read_or_refused(status: int, printed: bytes) -> None:
    """None for a rule biome does not know; bytes that are no text by name."""
    refused = said = None
    with answering(lambda _: Answer(status, printed)):
        try:
            said = biome_domains.explain("useHook")
        except findings.RefusedError as refusal:
            refused = str(refusal)
    if status:
        assert (said, refused) == (None, None)
    elif refused is None:
        assert said is not None
        assert all(isinstance(name, str) for name in biome_domains.domains_of(said))
        assert isinstance(biome_domains.triggers_of(said), str)
    else:
        assert refused.startswith("biome explain useHook: not UTF-8: ")


RULE = st.sampled_from(["noA", "noB", "useC", "useD"])


@given(st.dictionaries(RULE, JSON), st.lists(RULE, max_size=6))
def test_the_config_and_the_table_differ_by_their_rules(
    enforced: dict[str, object], tabled: list[str]
) -> None:
    """A rule the table lists twice is mapped once more than it is enforced."""
    with tempfile.TemporaryDirectory() as scratch:
        config = Path(scratch) / "biome.json"
        config.write_text(
            json.dumps({"linter": {"rules": {"nursery": enforced}}, "x": 1})
        )
        rows = [biome_domains.Nursery(rule, "-") for rule in tabled]
        found = biome_domains.drift(config, rows)
    unmapped = sorted(enforced.keys() - set(tabled))
    unenforced = sorted(
        rule
        for rule, times in Counter(tabled).items()
        for _ in range(times - (rule in enforced))
    )
    assert found == [
        *(f"enforced but unmapped: {rule}" for rule in unmapped),
        *(f"mapped but not enforced: {rule}" for rule in unenforced),
    ]


class World(NamedTuple):
    """The tree and the biome the command meets, each part right or wrong."""

    tracked: tuple[bool, bool]
    biome: tuple[bool, int]
    # Each identity domain's rule: what biome says of it.
    domains: dict[str, str]
    # Each nursery rule: what biome says of it, and whether it is named.
    nursery: dict[str, tuple[str, bool]]
    config: bytes | None


WORLD = st.builds(
    World,
    tracked=st.tuples(st.sampled_from([True, True, False]), st.booleans()),
    biome=st.tuples(st.sampled_from([True, True, False]), st.just(0) | STATUS),
    domains=st.dictionaries(
        st.sampled_from(["react", "vue"]),
        st.sampled_from(["agrees", "agrees", "unknown", "moved", "triggers"]),
    ),
    nursery=st.dictionaries(
        RULE,
        st.tuples(
            st.sampled_from(["agrees", "agrees", "unknown", "moved", "untabled"]),
            st.sampled_from([True, True, False]),
        ),
    ),
    config=st.one_of(
        st.none(), st.none(), st.binary(), JSON.map(lambda v: json.dumps(v).encode())
    ),
)


@given(WORLD)
def test_the_command_is_red_exactly_where_something_disagrees(world: World) -> None:
    """Each table's rows, the rules both name, and the domains between them."""
    owner = "org-domain"

    def explained(rule: str) -> Answer:
        if rule == "useOrg":
            return Answer(out=explanation([Section(owner, [])]).encode())
        if rule in world.nursery:
            said = world.nursery[rule][0]
            named = {"moved": "next", "untabled": "convex"}.get(said, owner)
            triggers: list[str] = []
        else:
            said = world.domains[rule]
            named = "next" if said == "moved" else rule
            triggers = ["other"] if said == "triggers" else [rule]
        if said == "unknown":
            return Answer(1)
        return Answer(out=explanation([Section(named, triggers)]).encode())

    def answer(call: Call) -> Answer:
        if call.program == "git":
            nursery = call.argv[-1].endswith("nursery.tsv")
            return Answer(int(not world.tracked[nursery]))
        if call.argv[1] == "--version":
            return Answer(world.biome[1], b"Version: 1.2.3\n")
        return explained(call.argv[2])

    with (
        tempfile.TemporaryDirectory() as scratch,
        answering(answer),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", lambda _: "biome" if world.biome[0] else None)
        files = [Path(scratch) / n for n in ("domains.tsv", "nursery.tsv", "b.json")]
        rows = [f"{owner}\torg\tuseOrg\n"]
        rows += [f"{name}\tidentity\t{name}\t{name}\n" for name in world.domains]
        files[0].write_text("".join(rows))
        files[1].write_text(
            "".join(
                f"{rule}\t{'convex' if said == 'untabled' else owner}\n"
                for rule, (said, _) in world.nursery.items()
            )
        )
        block = {rule: "on" for rule, (_, named) in world.nursery.items() if named}
        good = json.dumps({"linter": {"rules": {"nursery": block}}}).encode()
        files[2].write_bytes(good if world.config is None else world.config)
        argv = [str(path) for path in files]
        got = ended(TASK, lambda: biome_domains.main(argv))
    if not world.tracked[0]:
        assert got.status == 0
        assert got.out.endswith(
            "the domain table is delivered, not tracked here, skipped\n"
        )
        return
    if not world.biome[0] or world.biome[1]:
        assert (got.status, got.out) == (1, "")
        return
    wrong = any(said != "agrees" for said in world.domains.values())
    if world.tracked[1]:
        wrong |= any(answer != ("agrees", True) for answer in world.nursery.values())
        # A config that is no object, or has no nursery, names no rule.
        wrong |= world.config is not None and bool(world.nursery)
        if world.config is not None and not world.nursery:
            assert (got.status == 0) == bool(got.out)
            wrong |= not got.out
    assert got.status == int(wrong)
    if not wrong:
        counted = f"{len(world.domains) + 1} domains"
        tail = "; no nursery table"
        if world.tracked[1]:
            counted, tail = f"{counted} and {len(world.nursery)} nursery rules", ""
        assert got.out == f"{TASK}: {counted} agree with biome 1.2.3{tail}\n"
