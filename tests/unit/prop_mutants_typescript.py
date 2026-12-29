"""mutants_typescript.py, on trees, reports and settings nobody wrote.

The weekly deal, over generated files of nested nodes, some of them
excluded at their site (#3121):

- Conservation (V): the shards of any `n` are together dealt every
  mutant, and each once.
- Safety (V): the plugin ignores a node that holds none of a shard's own
  live mutants. So a node a shard's run reaches, one inside a range of
  its own that holds such a mutant, has at its own place no live mutant
  of another shard's.

What the leg reads and decides by (#3661):

- Reading (R): a glob built from known parts expands to them, a file is
  named literally, and a report, a runner's result and a plugin's notes
  read back as they were spelled.
- Decision (D): each setting, each fact of the tree and each argument
  leads where the leg says, for every combination drawn.
- Refusal (E): a config, a report or a note of any other shape is the
  belt's refusal, never a traceback.

StrykerJS's run is `prop_session`'s, and its documents `prop_stryker`'s.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import fnmatch
import io
import itertools
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import (
    decoded,
    findings,
    mutation_diff,
    pinned,
    stryker_discover,
    tracked,
)
from belt import mutants_typescript as mt
from belt.skipped import Skip
from belt.stryker_discover import Discovered, Listing, Mutant, Selection
from tests.support import prop_stryker as stryker
from tests.support import refusals, standins
from tests.support import shared as support
from tests.support.prop_json import JSON
from tests.support.prop_session import PLAYED, Played, playing

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

# A node, in the order source opens them: how many nodes it is inside, the
# reasons of its mutants (none where nothing changes it), and whether it
# starts a line.
type Node = tuple[int, list[str | None], bool]
NODES: st.SearchStrategy[list[Node]] = st.lists(
    st.tuples(
        st.integers(0, 3),
        st.lists(st.sampled_from([None, None, "why"]), max_size=2),
        st.booleans(),
    ),
    max_size=10,
)


def laid_out(path: str, nodes: list[Node]) -> Listing:
    """Lay nodes out as source, one bracket a column.

    Returns:
        Each mutant and its reason. A node inside more nodes than are open
        is inside them all.

    """
    listing: Listing = {}
    opened: list[tuple[int, int, list[str | None]]] = []
    line, column = 1, 1
    for depth, reasons, breaks in [*nodes, (0, [], False)]:
        while len(opened) > depth:
            column += 1
            start_line, start, inside = opened.pop()
            listing |= {
                Mutant(
                    *(path, start_line, start, line, column),
                    *("ObjectLiteral", str(index)),
                ): reason
                for index, reason in enumerate(inside)
            }
        line, column = (line + 1, 1) if breaks else (line, column + 1)
        opened.append((line, column, reasons))
    return listing


LISTINGS = st.builds(
    lambda first, second: laid_out("a.ts", first) | laid_out("b.ts", second),
    *(NODES, NODES),
)


@given(LISTINGS, st.integers(1, 6))
def test_every_mutant_is_one_shards(listing: Listing, n: int) -> None:
    """The pieces' mutants are the listing's, so round robin deals each once."""
    pieces = mt.pieces(listing)
    dealt = [m for k in range(n) for piece in pieces[k::n] for m in piece.mutants]
    assert sorted(dealt) == sorted(listing)


@given(LISTINGS, st.integers(1, 6))
def test_no_shard_runs_a_mutant_not_its_own(listing: Listing, n: int) -> None:
    """What the ranges and the plugin leave of the listing is the shard's own."""
    pieces = mt.pieces(listing)
    live = {mutant for mutant, reason in listing.items() if reason is None}
    for k in range(n):
        mine = pieces[k::n]
        own = {m for piece in mine for m in piece.mutants} & live
        run = {
            mutant
            for mutant, piece in itertools.product(live, mine)
            if mt.place(mutant).within(piece.place)
            and any(mt.place(m).within(mt.place(mutant)) for m in own)
        }
        assert run == own


# Text an environment variable can hold.
VALUE = st.text(
    st.characters(exclude_characters="\0", exclude_categories=["Cs"]), max_size=12
)


@contextlib.contextmanager
def tree() -> Generator[pytest.MonkeyPatch]:
    """Work in an empty directory, its environment and the belt to patch.

    Yields:
        What patches them, undone with the block.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(scratch)
        yield patched


def tracking(patched: pytest.MonkeyPatch, files: Sequence[str]) -> None:
    """Stand git in: these are the tracked files."""

    def listed(*pathspecs: str) -> list[str]:
        return [
            file
            for file in files
            if not pathspecs or any(fnmatch.fnmatchcase(file, p) for p in pathspecs)
        ]

    patched.setattr(tracked, "tracked", listed)
    patched.setattr(tracked, "has", lambda path: path in files)


# The config.
MUTATE = st.lists(st.text(max_size=4), max_size=3)
CONFIG = st.fixed_dictionaries(
    {},
    optional={
        "mutate": MUTATE | JSON,
        "mutator": st.fixed_dictionaries({"excludedMutations": MUTATE | JSON}) | JSON,
        "ignoreStatic": st.booleans() | JSON,
        "ignorers": MUTATE | JSON,
        "thresholds": st.fixed_dictionaries({"break": st.none() | JSON}) | JSON,
        "incremental": st.booleans() | JSON,
    },
)


@given(CONFIG | JSON)
def test_each_setting_that_buys_the_denominator_is_read(config: object) -> None:
    """Every answer, whatever the config's other fields hold."""
    found = mt.read_config(config)
    if not isinstance(config, dict):
        assert found is None
        return
    mutate, mutator = config.get("mutate"), config.get("mutator")
    thresholds = config.get("thresholds")
    assert found == mt.StrykerConfig(
        names_mutate=isinstance(mutate, list)
        and mutate != []
        and all(isinstance(entry, str) and entry != "" for entry in mutate),
        excludes_mutations=isinstance(mutator, dict)
        and mutator.get("excludedMutations")
        not in (None, False, 0, "", [], {}),  # What JSON holds that sets nothing.
        ignores_static=config.get("ignoreStatic") is True,
        sets_ignorers=config.get("ignorers") not in (None, False, 0, "", [], {}),
        sets_break=isinstance(thresholds, dict) and thresholds.get("break") is not None,
        incremental=config.get("incremental") is True,
    )


@given(JSON.map(json.dumps).map(str.encode) | st.binary())
def test_a_config_is_an_object_or_refused_by_its_path(source: bytes) -> None:
    """Whatever the file's bytes."""
    with tree():
        Path("it.json").write_bytes(source)
        found = refusals.outcome(lambda: mt.settings("it.json"))
    if isinstance(found, findings.RefusedError):
        assert "it.json" in {found.subject, str(found).split()[0]}
    else:
        assert found == json.loads(source)


# A glob, and what its braces spell: text, a list, a range or a literal brace.
type Glob = tuple[str, list[str]]


def joined(parts: list[Glob]) -> Glob:
    """Put globs one after another.

    Returns:
        The glob, and every way through its parts, the first slowest.

    """
    spelled = "".join(text for text, _ in parts)
    ways = itertools.product(*(ways for _, ways in parts))
    return spelled, ["".join(way) for way in ways]


def numbers(ends: tuple[int, int]) -> Glob:
    """Spell a range of numbers, counted either way.

    Returns:
        The glob, and each number.

    """
    a, b = ends
    step = 1 if a <= b else -1
    return f"{{{a}..{b}}}", [str(n) for n in range(a, b + step, step)]


def letters(ends: tuple[int, int]) -> Glob:
    """Spell a range of letters, counted either way.

    Returns:
        The glob, and each letter.

    """
    _, found = numbers(ends)
    first, last = (chr(ord("a") + end) for end in ends)
    return f"{{{first}..{last}}}", [chr(ord("a") + int(n)) for n in found]


def a_list(items: list[Glob]) -> Glob:
    """Spell a list of globs.

    Returns:
        The glob, and what each item spells, in order.

    """
    ways = [way for _, ways in items for way in ways]
    return f"{{{','.join(text for text, _ in items)}}}", ways


def no_list(inside: Glob) -> Glob:
    """Put braces round one glob, which are then read literally.

    Returns:
        The glob, and what is inside, still in them.

    """
    text, ways = inside
    return f"{{{text}}}", [f"{{{way}}}" for way in ways]


TEXT: st.SearchStrategy[Glob] = st.sampled_from([
    "a",
    "b/",
    "*",
    "\\{",
    "\\}",
    "\\,",
    "\\\\",
]).map(lambda text: (text, [text]))
ENDS = st.tuples(st.integers(0, 5), st.integers(0, 5))
SIGNED = st.tuples(st.integers(-4, 4), st.integers(-4, 4))


def inside(globs: st.SearchStrategy[Glob]) -> st.SearchStrategy[Glob]:
    """Build a glob of others.

    Returns:
        The strategy one level deeper.

    """
    row = st.lists(globs, min_size=1, max_size=3).map(joined)
    return row | st.lists(row, min_size=2, max_size=3).map(a_list) | row.map(no_list)


GLOB = st.recursive(
    TEXT | SIGNED.map(numbers) | ENDS.map(letters), inside, max_leaves=6
)


@given(GLOB)
def test_braces_spell_every_way_through_them(glob: Glob) -> None:
    """Lists, ranges and literal braces, nested, in order."""
    pattern, ways = glob
    # A literal brace round two dots is the range they spell.
    assume(not re.search(r"\{\{[^{}]*\}\}", pattern))
    assert mt.braces(pattern) == ways


# Any glob, its numbers too short to spell a range nobody could list.
ANY_GLOB = st.text(st.sampled_from("{},.\\[]^!*?/ab13-"), max_size=14).filter(
    lambda pattern: not re.search(r"\d{4}", pattern)
)


@given(ANY_GLOB)
def test_every_pair_is_of_two_braces_no_backslash_escapes(pattern: str) -> None:
    """In order, one inside another or beside it, never across it."""
    pairs = mt.groups(pattern)
    bare = re.sub(r"\\.", "__", pattern)
    assert pairs == sorted(pairs)
    assert all(bare[a] + bare[b] == "{}" for a, b in pairs)
    for (_, end), (start, last) in itertools.combinations(pairs, 2):
        assert end < start or last < end
    # What is left, the pairs taken out, closes before it opens.
    ends = {index for pair in pairs for index in pair}
    left = [c for i, c in enumerate(bare) if c in "{}" and i not in ends]
    assert left == sorted(left, reverse=True)


@given(ANY_GLOB)
def test_a_body_with_no_comma_and_no_range_is_literal(body: str) -> None:
    """And any other's items are the body, its own commas taken out."""
    items = mt.alternatives(body)
    if items is None:
        assert ".." not in body or not re.fullmatch(r"-?\d+\.\.-?\d+", body)
        return
    ranged = re.fullmatch(r"(-?\d+|[a-z])\.\.(-?\d+|[a-z])", body)
    assert ranged or (len(items) > 1 and ",".join(items) == body)


@given(stryker.PATH, stryker.PATH)
def test_a_name_spelled_literally_matches_itself_alone(path: str, other: str) -> None:
    """Whatever characters it holds, a leading dot among them."""
    pattern = stryker_discover.literal(path)
    assert mt.matches(path, pattern)
    assert mt.matches(other, pattern) == (other == path)


@given(stryker.PATH, st.sampled_from("abc"), st.sampled_from("abc.é"))
def test_a_wildcard_passes_over_a_dotted_name(path: str, no: str, name: str) -> None:
    """At any depth; and a class negated either way takes any other character."""
    dotted = any(part.startswith(".") for part in path.split("/"))
    assert mt.matches(path, "**/*") == (not dotted)
    for negated in (f"[^{no}]", f"[!{no}]"):
        assert mt.full_match_spelling(negated) == f"[!{no}]"
        assert mt.matches(name, negated) == (name not in {no, "."})


@given(stryker.PATH, ANY_GLOB)
def test_any_glob_matches_or_does_not(path: str, pattern: str) -> None:
    """Of any syntax, whole or broken: an answer for every file."""
    for glob in mt.braces(pattern):
        assert mt.matches(path, mt.relative(glob, "/tree")) in {True, False}


# Names a list of braces can carry: no comma, and no `:`, which a range has.
FILES = st.lists(
    stryker.PATH.filter(lambda path: not set(path) & set(",:")),
    min_size=1,
    max_size=5,
    unique=True,
)
BEFORE = st.sampled_from(["", "./", "/tree/", "/tree/x/../"])
UNREADABLE = {"src/a.ts:1-5": "mutation range", "src/+(a|b).ts": "extglob"}


@given(files=FILES, data=st.data())
def test_a_list_adds_and_subtracts_in_its_own_order(
    files: list[str], data: st.DataObject
) -> None:
    """Each entry names some of the files, one way or another, or none reads."""
    mutate: list[str] = []
    chosen: set[str] = set()
    refused = ""
    for _ in range(data.draw(st.integers(1, 4))):
        some = data.draw(st.lists(st.sampled_from(files), max_size=3))
        negate = data.draw(st.booleans())
        where = data.draw(BEFORE)
        names = [f"{where}{stryker_discover.literal(name)}" for name in some]
        glob = f"{{{','.join(names)}}}" if len(names) > 1 else "".join(names)
        if not names:
            glob = data.draw(st.sampled_from(["none/of/them", *UNREADABLE]))
            refused = refused or UNREADABLE.get(glob, "")
        mutate.append(f"{'!' * negate}{glob}")
        chosen = chosen - {*some} if negate else chosen | {*some}
    if refused or not chosen:
        with pytest.raises(findings.RefusedError) as raised:
            mt.expand(mutate, files, "/tree")
        assert (refused or "matches no tracked file") in str(raised.value)
    else:
        assert mt.expand(mutate, files, "/tree") == sorted(chosen)


RUN = st.builds(lambda a, n: range(a, a + n), st.integers(1, 99), st.integers(1, 9))
CARRIED = stryker.PATH | st.sampled_from(["a,b.ts", "a.ts:1-2", "a.ts:1:2-3:4"])


@given(st.dictionaries(CARRIED, st.lists(RUN, max_size=3), max_size=4))
def test_an_argument_names_each_file_and_each_run_of_its_lines(
    selection: dict[str, list[range]],
) -> None:
    """Read back as StrykerJS splits it; a name it would split is refused."""
    bad = [p for p in selection if "," in p or re.search(r":\d+(:\d+)?-\d", p)]
    if bad and any(mt.RANGE.match(p) or "," in p for p in bad):
        with pytest.raises(findings.RefusedError, match="cannot name this file"):
            mt.argument(selection)
        return
    said = mt.argument(selection)
    want = [
        f"{stryker_discover.literal(path)}{lines}"
        for path, runs in selection.items()
        for lines in ([f":{run[0]}-{run[-1]}" for run in runs] or [""])
    ]
    assert (said.split(",") if selection else []) == want


@given(
    config=st.fixed_dictionaries({"mutate": st.just(["src/*.ts", "!src/b.ts"])})
    | st.fixed_dictionaries({}, optional={"mutate": JSON}),
    files=st.sets(st.sampled_from(["src/a.ts", "src/b.ts", "src/c.ts", "x.js"])),
    among=st.none() | st.sets(st.sampled_from(["src/a.ts", "src/b.ts"])),
)
def test_the_population_is_the_configs_list_of_the_tracked_files(
    config: dict[str, object], files: set[str], among: set[str] | None
) -> None:
    """Or those of some, and a config with no such list is refused."""
    found: list[str] = []
    with tree() as patched:
        tracking(patched, sorted(files))
        Path("it.json").write_text(json.dumps(config))
        refused = refusals.words(lambda: found.extend(mt.population("it.json", among)))
    matched = files & {"src/a.ts", "src/c.ts"}
    if config.get("mutate") == ["src/*.ts", "!src/b.ts"] and matched:
        assert refused == []
        assert found == sorted(matched if among is None else matched & among)
    else:
        assert len(refused) == 1


# The report.
@given(JSON)
def test_a_field_left_out_is_empty_and_one_of_another_type_refused(
    value: object,
) -> None:
    """Absent and null alike, for an object and for an array."""
    readers: list[tuple[Callable[[object, str], object], object]] = [
        (mt.optional_object, {}),
        (mt.optional_array, []),
    ]
    for read, empty in readers:
        if value is None:
            assert read(value, "it") == empty
        elif type(value) is type(empty):
            assert read(value, "it") == value
        else:
            with pytest.raises(decoded.UndecodableError, match=r"^it is not "):
                read(value, "it")


ID = st.sampled_from(["0", "1", "2"]) | st.text(max_size=3)
# Each test file, and its tests by id.
TESTS = st.dictionaries(
    stryker.PATH, st.dictionaries(ID, st.text(max_size=5), max_size=3), max_size=3
)
RAN = st.builds(
    mt.Outcome,
    st.sampled_from([*sorted(mt.JUDGED - {mt.CAPPED}), mt.CRASHED, "Pending"]),
    st.lists(ID, max_size=3).map(tuple),
    st.none() | st.text(max_size=6) | st.just(f"it ended {mt.SIGNAL}\nwhy"),
)
OUTCOMES = st.dictionaries(stryker.MUTANT, RAN, max_size=4)


def reported(
    outcomes: Mapping[Mutant, mt.Outcome], tests: dict[str, dict[str, str]]
) -> dict[str, object]:
    """Spell a report as StrykerJS does, each outcome's tests by their ids.

    Returns:
        The report.

    """
    told: dict[Mutant, dict[str, object]] = {}
    for mutant, outcome in outcomes.items():
        told[mutant] = {"status": outcome.status}
        if outcome.tests:
            told[mutant]["coveredBy"] = [*outcome.tests]
        if outcome.reason is not None:
            told[mutant]["statusReason"] = outcome.reason
    return {
        "files": stryker.files_of(told),
        "testFiles": {
            path: {"tests": [{"id": i, "name": name} for i, name in named.items()]}
            for path, named in tests.items()
        },
    }


@given(OUTCOMES, TESTS, st.integers(0, 2))
def test_a_report_reads_as_what_was_run(
    outcomes: dict[Mutant, mt.Outcome], tests: dict[str, dict[str, str]], capped: int
) -> None:
    """Each test by its name; a crash by the signal is the cap's where it ended any."""
    report = reported(outcomes, tests)
    names = {
        i: f"{p}: {name}" for p, named in tests.items() for i, name in named.items()
    }
    assert mt.read_tests(report) == names
    read = mt.read_report(report, "it.json", capped)
    assert len(read) == len(outcomes)
    for mutant, found in read:
        ran = outcomes[mutant]
        ended = capped and ran.status == mt.CRASHED and mt.SIGNAL in (ran.reason or "")
        assert found == mt.Outcome(
            mt.CAPPED if ended else ran.status,
            tuple(names.get(test, f"test {test}") for test in ran.tests),
            ran.reason,
        )


REPORT = st.builds(reported, OUTCOMES, TESTS)


@given(REPORT.flatmap(stryker.broken) | JSON, st.integers(0, 1))
def test_any_report_reads_or_is_refused_by_its_file(
    report: object, capped: int
) -> None:
    """No report at all is a run no test reached."""
    read = refusals.outcome(lambda: mt.read_report(report, "it.json", capped))
    if isinstance(read, findings.RefusedError):
        assert read.subject == "it.json"
        assert str(read).startswith("StrykerJS's report could not be read: ")
    elif report is None:
        assert read == []
    else:
        files = decoded.as_object(report, "it")["files"]
        assert [mutant for mutant, _ in read] == [
            mutant for mutant, _, _ in stryker_discover.mutants(files)
        ]


@given(stryker.MUTANT)
def test_a_site_is_one_line(mutant: Mutant) -> None:
    """The place, the mutator, and the first line of what it writes."""
    path, line, column, _, _, mutator, replacement = mutant
    said = mt.site(mutant)
    head = f"{path}:{line}:{column}: {mutator}: "
    assert said.startswith(head)
    first = said.removeprefix(head)
    assert "\n" not in first
    assert first == replacement.split("\n")[0].strip()


@given(st.lists(RAN, max_size=4), st.sets(st.sampled_from(["Timeout", "Pending"])))
def test_the_words_are_the_first_reason_of_those_asked_about(
    outcomes: list[mt.Outcome], statuses: set[str]
) -> None:
    """Its first line, or what is said where none gives one."""
    given_ = [one.reason for one in outcomes if one.status in statuses and one.reason]
    want = given_[0].splitlines()[0] if given_ else "none"
    assert mt.said(outcomes, statuses, "none") == want


# The disk.
FAILED = st.none() | st.sampled_from([
    OSError(13, "refused"),
    subprocess.CalledProcessError(3, ["docker"]),
])


def failing(why: Exception | None) -> None:
    """Read the disk, or fail to."""
    if why is not None:
        raise why


@given(VALUE.filter(lambda text: not set(text) & set("%\r\n")), FAILED)
def test_a_reading_that_fails_is_said_and_its_group_closed(
    heading: str, failed: Exception | None
) -> None:
    """Under its heading; nothing it cannot read ends the step."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), mt.reading(heading):
        failing(failed)
    said = "" if failed is None else f"not read: {failed}\n"
    assert out.getvalue() == f"::group::{heading}\n{said}::endgroup::\n"


# A docker that exits as its command's own file says.
DOCKER = """#!/bin/sh
exit "$(cat "${0%/*}/$1")"
"""


@pytest.fixture(scope="module")
def docker(tmp_path_factory: pytest.TempPathFactory, store: standins.Store) -> Path:
    """Plant that docker.

    Returns:
        Its path.

    """
    return store.plant(tmp_path_factory.mktemp("docker") / "docker", DOCKER)


@given(statuses=st.none() | st.tuples(st.integers(0, 3), st.integers(0, 3)))
def test_the_disk_is_said_whatever_docker_answers(
    docker: Path, statuses: tuple[int, int] | None
) -> None:
    """Its two readings where there is one, each that fails with its status."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stdout(out):
        found = "" if statuses is None else f"{docker.parent}{os.pathsep}/bin"
        patched.setenv("PATH", found)
        for name, status in zip(("system", "ps"), statuses or (), strict=False):
            docker.with_name(name).write_text(str(status))
        mt.disk()
    said = out.getvalue()
    assert re.match(r"::group::disk\ndisk free: \d+ MiB\n::endgroup::\n", said)
    assert said.count("::group::") == (1 if statuses is None else 3)
    assert re.findall(r"exit status (\d)", said) == [
        str(s) for s in statuses or () if s
    ]


# The run.
@given(st.none() | VALUE)
def test_node_is_given_the_ceiling_after_the_callers_options(
    given_: str | None,
) -> None:
    """Its last word, since Node takes the last; nothing else changes."""
    with pytest.MonkeyPatch.context() as patched:
        if given_ is not None:
            patched.setenv("NODE_OPTIONS", given_)
        got = mt.environment()
        others = {**os.environ}
    options = got.pop("NODE_OPTIONS")
    others.pop("NODE_OPTIONS", None)
    assert got == others
    assert options.split() == [*(given_ or "").split(), mt.HEAP]


@given(run=PLAYED, selecting=st.lists(st.sampled_from(["--mutate", "a.ts"])))
@example(run=Played([b"line\n"] * 60, 1, 0), selecting=[])
def test_a_run_is_copied_whole_however_it_is_written(
    run: Played, selecting: list[str]
) -> None:
    """Every line once, a progress line with the disk; the last ones kept."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, playing(run) as commands:
        patched.setattr(mt, "disk_free", lambda: "disk free: 1 MiB")
        with contextlib.redirect_stdout(out):
            status, tail, capped = mt.stryker("it.json", selecting)
    lines = b"".join(run.writes).split(b"\n")
    said = [
        f"{line}, disk free: 1 MiB" if line.startswith(mt.PROGRESS) else line
        for line in (one.decode(errors="replace") for one in lines)
    ]
    # What follows the last line's end is a line only where it holds anything.
    said = said if lines[-1] else said[:-1]
    assert out.getvalue() == "".join(f"{line}\n" for line in said)
    assert (status, tail, capped) == (run.status, said[-mt.TAIL :], run.ended)
    ((_, asked, config, *rest),) = commands
    assert (asked, config, rest[1 : 1 + len(selecting)]) == (
        "run",
        "it.json",
        selecting,
    )


# What the tree must be, and the word of each refusal where it is not.
HELD = {
    "ci": "CI is unset",
    "config": "sets `ignoreStatic`",
    "stryker": "is missing",
    "node": "no node",
    "report": "is tracked; it is StrykerJS's output",
    "clean": "uncommitted",
}


@given(st.sets(st.sampled_from([*HELD])), st.none() | st.just(""))
def test_every_fact_the_tree_lacks_is_refused_at_once(
    lacking: set[str], unset: str | None
) -> None:
    """Each by its own words, in one group, and none that holds."""

    def missing(command: str, _find: object) -> list[findings.RefusedError]:
        return [findings.RefusedError(f"no {command}")] if "node" in lacking else []

    def uncommitted(_language: str) -> list[findings.RefusedError]:
        said = [findings.RefusedError("uncommitted: M a.ts")]
        return said if "clean" in lacking else []

    with tree() as patched:
        if "ci" not in lacking:
            patched.setenv("CI", "true")
        elif unset is not None:
            patched.setenv("CI", unset)
        config = {"mutate": ["a.ts"], "ignoreStatic": "config" in lacking}
        Path(mt.ADOPTION).write_text(json.dumps(config))
        binary = Path(mt.STRYKER)
        binary.parent.mkdir(parents=True)
        binary.touch(0o644 if "stryker" in lacking else 0o755)
        tracking(patched, [mt.REPORT] if "report" in lacking else [])
        patched.setattr(pinned, "missing", missing)
        patched.setattr(mutation_diff, "uncommitted", uncommitted)
        refused = refusals.words(mt.held)
    found = {fact for fact, said in HELD.items() if any(said in x for x in refused)}
    assert found == lacking
    # The config's own refusal is followed by its remedy.
    assert len(refused) == len(lacking) + ("config" in lacking)


CONFIGS = st.lists(
    st.sampled_from([
        mt.ADOPTION,
        "stryker.config.mjs",
        "stryker.conf.js",
        ".stryker.conf.json",
        "sub/stryker.config.json",
        "package.json",
    ]),
    unique=True,
)


@given(CONFIGS)
def test_a_config_adopts_is_a_stray_or_is_none_of_the_legs(files: list[str]) -> None:
    """The one the leg reads adopts; another at the root is refused by its name."""
    others = [
        file
        for file in files
        if re.match(r"\.?stryker\.conf(ig)?\.", file) and file != mt.ADOPTION
    ]
    with tree() as patched:
        tracking(patched, files)
        strays = [str(one) for one in mt.strays()]
        found: list[str | Skip] = []
        refused = refusals.words(lambda: found.append(mt.adoption()))
    want = [f"a StrykerJS config the leg cannot read: {item}" for item in others]
    assert strays == want
    if mt.ADOPTION in files:
        assert (found, refused) == ([mt.ADOPTION], [])
    elif others:
        assert (found, refused) == ([], want)
    else:
        assert found == [Skip("no stryker.config.json tracked")]


SOURCE = st.lists(
    st.binary(max_size=4)
    | st.sampled_from([b"// Stryker disable next-line all: why", b"Stryker  disable"]),
    max_size=3,
).map(b"".join)


@given(st.lists(SOURCE, max_size=4))
def test_the_files_that_may_hold_a_comment_are_those_with_its_words(
    sources: list[bytes],
) -> None:
    """By their bytes, which need be no text, and in the order given."""
    with tree():
        for index, source in enumerate(sources):
            Path(f"{index}.ts").write_bytes(source)
        found = mt.holding([f"{index}.ts" for index in range(len(sources))])
    assert found == [
        f"{i}.ts" for i, s in enumerate(sources) if b"Stryker disable" in s
    ]


LINES = st.lists(st.integers(1, 99), max_size=3)


@given(
    listing=stryker.LISTING,
    comments=st.dictionaries(st.sampled_from(["a.ts", "é b.ts"]), LINES),
    index=st.none() | st.integers(0, 2),
    noise=st.lists(VALUE.filter(lambda line: "comments" not in line), max_size=3),
)
def test_the_comments_are_what_the_plugin_noted_of_each_file(
    listing: Listing,
    comments: dict[str, list[int]],
    index: int | None,
    noise: list[str],
) -> None:
    """Whatever else StrykerJS logs; and the plugin is told what to blank."""
    blanked = {} if index is None else dict.fromkeys(comments, index)
    told: list[object] = []

    def discover(_stryker: str, config: str, selection: Selection) -> Discovered:
        running = decoded.as_object(decoded.json_file(Path(config)), "it")
        told.append((running["comments"], running["kept"], {**selection}))
        notes = [{"path": name, "lines": lines} for name, lines in absolute.items()]
        log = [f"02:57:09 (1) WARN comments {json.dumps(note)}" for note in notes]
        return Discovered(stryker.listed(listing), "\n".join([*noise, *log]))

    with tree() as patched:
        absolute = {str(Path.cwd() / path): lines for path, lines in comments.items()}
        patched.setattr(stryker_discover, "discover", discover)
        found = mt.commented({"kept": True}, [*comments], blanked)
    assert found == (listing, comments)
    assert told == [
        (
            {} if index is None else dict.fromkeys(absolute, index),
            True,
            dict.fromkeys(comments, ()),
        )
    ]


NOTE = st.fixed_dictionaries({"path": st.just("/a.ts"), "lines": LINES})


@given(NOTE.flatmap(stryker.broken))
@example({"path": [], "lines": []})
@example({"path": {}, "lines": []})
def test_a_note_of_another_shape_is_refused(note: object) -> None:
    """The plugin's words are StrykerJS's log, which another version may change."""
    log = f"02:57:09 (1) WARN comments {json.dumps(note)}\n"
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(stryker_discover, "discover", lambda *_: Discovered({}, log))
        patched.setattr(Path, "cwd", lambda: Path("/"))
        found: list[mt.Commented] = []
        refused = refusals.words(lambda: found.append(mt.commented({}, ["a.ts"], {})))
    assert len(refused) + len(found) == 1
    for one in found:
        assert isinstance(note, dict)
        assert one.comments == {"a.ts": note["lines"]}


# What the gate's runners keep.
LEFT = st.lists(st.sampled_from(["a.ts:1-2", "b.ts:3-3"]), max_size=2)
KEPT = st.tuples(
    stryker.LISTING.map(stryker.listed),
    st.none() | REPORT,
    st.integers(0, 2),
    LEFT,
)
type Kept = tuple[dict[str, object], dict[str, object] | None, int, list[str]]


@given(KEPT)
def test_a_runners_result_reads_back(kept: Kept) -> None:
    """Its listing, its report under its own cap, and what the cap left."""
    files, report, capped, left = kept
    with tree():
        path = Path("typescript-1-of-1.json")
        path.write_text(mt.result(files, report, capped, left))
        assert mt.read_result(path) == mt.Result(
            stryker_discover.read_listing(files),
            mt.read_report(report, "it", capped),
            left,
        )


@given(
    KEPT
    .map(lambda kept: decoded.load_json(mt.result(*kept).encode()))
    .flatmap(stryker.broken)
    .map(json.dumps)
    .map(str.encode)
    | st.binary()
)
def test_any_result_reads_or_is_refused_by_its_file(source: bytes) -> None:
    """Whatever the artifact holds."""
    with tree():
        path = Path("typescript-1-of-1.json")
        path.write_bytes(source)
        found = refusals.outcome(lambda: mt.read_result(path))
    if isinstance(found, findings.RefusedError):
        assert found.subject == str(path)
    else:
        kept = decoded.as_object(decoded.load_json(source), "it")
        assert found.left == kept["left"]
        assert found.listing == stryker_discover.read_listing(kept["listing"])


RUNNERS = st.sets(st.tuples(st.integers(0, 4), st.integers(0, 4)), max_size=5)


@given(RUNNERS, st.data())
@example({(5, 3)}, None)
@example({(1, 0)}, None)
def test_the_runners_are_one_whole_run_or_are_refused(
    wrote: set[tuple[int, int]], data: st.DataObject | None
) -> None:
    """Each that wrote none by its name, and each that listed other mutants."""
    lefts: dict[tuple[int, int], list[str]] = {}
    for one in sorted(wrote):
        # Most runners of a run agree.
        others = data is not None and data.draw(st.integers(0, 5)) == 0
        lefts[one] = ["a.ts:1-2"] if others else []
    with tree():
        Path("typescript.tsv").touch()
        for (k, n), left in lefts.items():
            text = mt.result({}, None, 0, left)
            Path(f"typescript-{k}-of-{n}.json").write_text(text)
        found: list[mt.Result] = []
        refused = refusals.words(lambda: found.extend(mt.gathered(".")))
    real = sorted((n, k) for k, n in wrote if 1 <= k <= n)
    if not real:
        assert refused == ["no runner wrote a result in ."]
        return
    whole = [(k, n) for n in sorted({n for n, _ in real}) for k in range(1, n + 1)]
    (count, first), *rest = real
    want = [f"runner {k}/{n} wrote no result" for k, n in whole if (k, n) not in wrote]
    want += [
        f"runner {k}/{n} did not list the mutants runner {first}/{count} did"
        for n, k in rest
        if lefts[k, n] != lefts[first, count]
    ]
    assert refused == want
    assert [one.left for one in found] == (
        [] if want else [lefts[k, n] for n, k in real]
    )


# The commands.
@given(
    skips=st.booleans(),
    listing=stryker.LISTING,
    left=LEFT,
    stale=st.lists(st.sampled_from(["a.ts:1: stale", "b.ts:2: stale"]), max_size=2),
    output=st.sampled_from([None, "", "out"]),
)
def test_the_count_is_written_and_a_stale_comment_red_after_it(
    listing: Listing,
    left: list[str],
    stale: list[str],
    *,
    skips: bool,
    output: str | None,
) -> None:
    """Where no mutant is, what the cap left out is named here."""
    out = io.StringIO()
    skip = Skip("nothing adopted") if skips else None
    with tree() as patched, contextlib.redirect_stdout(out):
        if output is not None:
            patched.setenv("GITHUB_OUTPUT", output)
        patched.setattr(mt, "ready", lambda: skip)
        patched.setattr(mutation_diff, "measured", lambda _language: "base")
        patched.setattr(mt, "listed", lambda _base: mt.Listed({}, left, {}, listing))
        patched.setattr(mt, "stranded", lambda _base: mt.refusals(stale))
        refused = refusals.words(mt.count_mutants)
        wrote = Path("out").read_text() if Path("out").exists() else ""
    said = out.getvalue()
    if skips:
        assert (refused, wrote) == ([], "")
        assert "nothing adopted, skipped" in said
        return
    assert said.count("left to the weekly run") == (0 if listing else len(left))
    if output:
        assert (refused, wrote) == (stale, f"mutants={len(listing)}\n")
    else:
        assert (len(refused), wrote) == (1, "")
        assert "GITHUB_OUTPUT" in refused[0]


SHARD = (
    st.tuples(st.integers(0, 4), st.integers(0, 4)).map(
        lambda one: f"{one[0]}/{one[1]}"
    )
    | st.sampled_from(["", " ", " 1/2\n", "1", "a/b"])
    | VALUE
)


@given(
    named=st.none() | SHARD,
    folder=st.sampled_from([None, "", "kept"]),
    skips=st.booleans(),
    gating=st.booleans(),
)
def test_a_run_is_of_its_shard_and_its_use(
    named: str | None, folder: str | None, *, skips: bool, gating: bool
) -> None:
    """One that is no shard is refused, and a gate's with nowhere to keep it."""
    ran: list[tuple[object, ...]] = []
    skip = Skip("nothing adopted") if skips else None
    with tree() as patched, contextlib.redirect_stdout(io.StringIO()):
        for name, value in {mt.SHARD: named, mt.SUMMARY: folder}.items():
            if value is not None:
                patched.setenv(name, value)
        patched.setattr(mt, "ready", lambda: skip)
        patched.setattr(mt, "weekly", lambda *shard: ran.append(("weekly", *shard)))
        patched.setattr(mt, "gate", lambda *shard: ran.append(("gate", *shard)))
        refused = refusals.words(lambda: mt.run(gating=gating))
        counts = [path.read_text() for path in Path().rglob("typescript.tsv")]
    text = (named or "").strip()
    shard = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", text or "1/1", re.ASCII)
    if shard is None or int(shard[1]) > int(shard[2]):
        assert refused == [f"MUTANTS_SHARD={named!r} is not a shard (k/n, 1 <= k <= n)"]
        assert ran == []
    elif skips:
        assert (refused, ran) == ([], [])
        assert counts == ([f"{text or '1/1'}\tskipped\n"] if folder else [])
    elif gating and not folder:
        assert (len(refused), ran) == (1, [])
        assert refused[0].startswith("MUTANTS_SUMMARY_DIR names no directory")
    else:
        use = "gate" if gating else "weekly"
        assert (refused, ran) == ([], [(use, int(shard[1]), int(shard[2]), folder)])


WORD = st.sampled_from(["listing", "gate", "verdict", "disk", "whole", "--all", "a"])
USES = {
    (): ("run", False),
    ("gate",): ("run", True),
    ("listing",): ("count_mutants",),
    ("disk",): ("disk",),
}


@given(
    st.lists(WORD, max_size=3)
    | st.tuples(st.just("verdict"), VALUE.filter(support.not_help)).map(list)
)
def test_the_command_runs_the_step_it_is_given(argv: list[str]) -> None:
    """The verdict alone takes a directory, and any other word is a usage error."""
    ran: list[tuple[object, ...]] = []

    def noting(*what: object) -> int:
        ran.append(what)
        return 0

    steps = {**USES}
    if argv[:1] == ["verdict"] and len(argv) == 2 and not argv[1].startswith("-"):
        steps["verdict", argv[1]] = ("judge_gate", argv[1])
    with (
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        patched.setattr(mt, "run", lambda *, gating: noting("run", gating))
        patched.setattr(mt, "count_mutants", lambda: noting("count_mutants"))
        patched.setattr(mt, "disk", lambda: noting("disk"))
        patched.setattr(mt, "judge_gate", lambda where: noting("judge_gate", where))
        if tuple(argv) in steps:
            assert mt.main(argv) == 0
            assert ran == [steps[tuple(argv)]]
        else:
            with pytest.raises(SystemExit) as ended:
                mt.main(argv)
            assert (ended.value.code, ran) == (2, [])
