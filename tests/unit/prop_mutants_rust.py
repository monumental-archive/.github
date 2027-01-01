"""mutants_rust.py's readers and its verdict, on inputs nobody wrote.

The properties of `test_mutants_rust.py`'s fixed rows (#1555, #3660), over
generated `.cargo/mutants.toml` files, sources, documents and workspaces:

- Invariance (V): an exclusion entry is unexplained exactly when no
  `#` reason line stands above it (blank lines between allowed), named
  at its own line under its own key, however many entries and keys the
  file holds; adding the reason clears it, removing it reds. An
  `exclude_re` entry that pins a line and column is refused beside it.
- Refusal (R): `unexplained` reads any text and never raises, and a config
  that is not text, or is not there, is refused by its name.
- Round trip (T): a record in a file reads back as its line, its site, its
  mutation and its reason, malformed or not, and each line that names the
  skip attribute as itself; in a vendored file neither is read.
- Invariance (V): a record is idle exactly where the listing names no
  mutant of its text at its site, whatever a regex would read in it.
- Round trip (T): a mutant's name gives its file and line; the counts a
  document states are the whole numbers it gives, and no others; each file
  the compiler's dep-info names is read, blanks in it and all.
- Invariance (V): each crate has the run its kind, its default major and
  its provisioning give it, or the words that say why it has none.
- Invariance (V): over a drawn workspace, weekly or in the gate, sharded or
  not, in place or not, each mutant is counted once and lands where its
  tests, its doc tests, the build and the coverage put it; a target that
  judged nothing, or that a changed tree kept from starting, is red by
  name; and `listing` starts no more shards than the mutants fill.
- Refusal (R): a cargo or a rustc that fails, or prints what is not text,
  is refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import os
import re
from dataclasses import dataclass, field
from functools import partial
from itertools import chain, pairwise, starmap
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    cargo_workspace,
    decoded,
    findings,
    mutation_diff,
    pgrx_env,
    session,
)
from belt import mutants_rust as mr
from belt.gate_surface import Crate, surface
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import captured, ended
from tests.support.prop_cargo_metadata import MAJOR, ROOT, WORKSPACES, Package
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

ENTRY = st.one_of(
    st.from_regex(r"[a-z_:]{1,12}", fullmatch=True),
    # An entry that pins a line and column, and two that only look like it.
    st.sampled_from(["src/a.rs:3:14: delete !", "a:3:b:", ":3:"]),
)


class Drawn(NamedTuple):
    """A config, each entry of it with no reason, and each that pins a place."""

    text: str
    unexplained: list[tuple[int, str, str]]
    pinning: list[tuple[int, str]]


def draw_config(draw: st.DrawFn) -> Drawn:
    """Write exclusion arrays, some entries with a reason above them.

    Returns:
        The text, the (line, key, entry) of each entry with none, and the
        (line, entry) of each that names a mutant by its position.

    """
    lines = ["# cargo-mutants configuration", ""]
    expected: list[tuple[int, str, str]] = []
    pinning: list[tuple[int, str]] = []
    for key in draw(
        st.lists(st.sampled_from(["exclude_re", "exclude_globs"]), unique=True)
    ):
        lines.append(f"{key} = [")
        for entry in draw(st.lists(ENTRY, max_size=4)):
            explained = draw(st.booleans())
            if explained:
                lines.append(f"  # {draw(ENTRY)} is equivalent")
                lines += [""] * draw(st.integers(0, 2))
            quote = draw(st.sampled_from(['"', "'"]))
            spelt = f"{quote}{entry}{quote},"
            lines.append(f"  {spelt}")
            if not explained:
                expected.append((len(lines), key, spelt.rstrip(",")))
            if key == "exclude_re" and "3:14:" in entry:
                pinning.append((len(lines), spelt.rstrip(",")))
        lines.append("]")
        lines.append(draw(st.sampled_from(["", "timeout_multiplier = 2.0"])))
    return Drawn("\n".join(lines) + "\n", expected, pinning)


config = st.composite(draw_config)


# Each entry without a reason, by line and key.
@given(config())
def test_exactly_the_unexplained_entries(drawn: Drawn) -> None:
    """Named at their lines; explained ones never."""
    assert mr.unexplained(drawn.text) == drawn.unexplained, drawn.text


# The same, as the leg refuses them: a refusal for each, or none.
@given(config())
def test_each_unsound_entry_is_one_refusal(drawn: Drawn) -> None:
    """Each with no reason by its line, then each that pins a place."""
    config_file = mr.ADOPTION
    want = [
        *(
            f"{config_file}:{n}: {key} entry {entry} has no # reason line above it"
            for n, key, entry in drawn.unexplained
        ),
        *(
            f"{config_file}:{n}: exclude_re entry {entry} pins a line and column"
            for n, entry in drawn.pinning
        ),
    ]
    said: list[str] = []
    with trees.standing({config_file: drawn.text}):
        try:
            mr.reasons()
        except* findings.RefusedError as group:
            said = [str(refused) for refused in group.exceptions]
    assert said == want


@given(st.text(max_size=200))
def test_any_text_is_read(text: str) -> None:
    """A list of findings, never a traceback."""
    assert isinstance(mr.unexplained(text), list)


# The config's bytes, or none where it is tracked and gone from the disk.
@given(st.one_of(st.none(), st.binary(max_size=12)))
@example(None)
@example(b"\xff")
def test_a_config_that_does_not_read_is_refused(source: bytes | None) -> None:
    """By its name, in the one refusal; any other holds no entry and is sound."""
    said: list[tuple[str, str]] = []
    with trees.standing({mr.ADOPTION: ""}) as root:
        place = root / mr.ADOPTION
        if source is None:
            place.unlink()
        else:
            place.write_bytes(source)
        try:
            mr.reasons()
        except decoded.UndecodableError as refused:
            said = [(refused.subject, str(refused).partition(":")[0])]
    why = "[Errno 2] No such file or directory"
    if source is not None:
        try:
            source.decode()
        except UnicodeDecodeError:
            why = "not UTF-8"
        else:
            why = ""
    assert said == ([(mr.ADOPTION, why)] if why else [])


# --- the records, the skips and what a listing names ---

# What a comment can hold: any character but the newline that ends it.
COMMENT = st.text(
    st.one_of(
        st.sampled_from("ab \r\f\x1c\x85\u2028"),
        st.characters(codec="utf-8", exclude_characters="\n"),
    ),
    max_size=10,
)
# A mutation's text: every character a regex reads as its own among them.
MUTATION = st.one_of(
    st.sampled_from([
        "replace > with >=",
        "delete -",
        "replace f -> [u8; 2] with [0; 2]",
        "replace a::b -> Option<(A, B)> with None",
        r"replace \d+|x* with ^$",
    ]),
    st
    .text("ab.*+?()[]{}|^$\\#&~- <>", min_size=1, max_size=8)
    .map(str.strip)
    .filter(bool),
)
CODE = st.sampled_from(["", "    ", "    a > b; ", "}"])
WRITTEN = st.tuples(CODE, st.one_of(st.just(""), MUTATION), COMMENT)


@given(
    st.sampled_from(["src/lib.rs", "vendor/x/lib.rs"]),
    st.lists(st.one_of(COMMENT, WRITTEN, st.just(mr.SKIP)), max_size=6),
)
def test_records_and_skips_read_back(
    path: str, lines: list[str | tuple[str, str, str]]
) -> None:
    """Each at its line, its site its own where code precedes it, else the next."""
    text = [
        f"// {line}"
        if isinstance(line, str)
        else f"{line[0]}{mr.MARK} {line[1]}: {line[2]}"
        for line in lines
    ]
    want = [
        mr.Record(path, n, n if line[0].strip() else n + 1, line[1], line[2].strip())
        for n, line in enumerate(lines, 1)
        if not isinstance(line, str)
    ]
    with trees.standing({path: "".join(f"{line}\n" for line in text)}):
        records, skips = mr.read_records(), mr.skips()
    if path.startswith("vendor/"):
        assert (records, skips) == ([], [])
        return
    assert records == want
    assert skips == [f"{path}:{n}:{x}" for n, x in enumerate(text, 1) if mr.SKIP in x]
    assert mr.malformed(records) == [
        f"{r.spelled} names no mutation"
        if not r.mutation
        else f"{r.spelled} {r.mutation} gives no reason"
        for r in records
        if not r.mutation or not r.reason
    ]


FILE = st.sampled_from(["src/a.rs", "src/a+b.rs", "src/aXrs", "src/a b.rs"])
LINE = st.integers(1, 4)
SITE = st.tuples(FILE, LINE, MUTATION)


def name_of(path: str, line: int, mutation: str, *, column: int = 5) -> str:
    """Name a mutant as cargo-mutants lists it.

    Returns:
        The name, in a function.

    """
    return f"{path}:{line}:{column}: {mutation} in check"


@given(st.lists(SITE, max_size=5), st.lists(SITE, max_size=5))
def test_a_record_is_idle_where_no_mutant_of_its_text_is_at_its_site(
    mutants: list[tuple[str, int, str]], recorded: list[tuple[str, int, str]]
) -> None:
    """In no mutated file, or stale: its text is never read as a pattern."""
    names = list(starmap(name_of, mutants))
    # The listing as the tool prints it, a blank line in it and a stray one.
    listed = mr.mutant_names("\n".join([*names, "", "  ", "a word"]) + "\n")
    assert listed == [*names, "a word"]
    records = [
        mr.Record(path, line, line, mutation, "why")
        for path, line, mutation in recorded
    ]
    files = {path for path, _, _ in mutants}
    want = []
    for r in records:
        if r.path not in files:
            want.append(f"{r.spelled} {r.mutation} is in no mutated file")
        elif (r.path, r.site, r.mutation) not in mutants:
            want.append(
                f"{r.spelled} {r.mutation} is stale: no such mutant"
                f" at line {r.site} — delete it"
            )
    assert mr.unmatched(records, listed) == want
    assert mr.sites(listed) == [
        (name_of(*mutant), Path(mutant[0]), mutant[1]) for mutant in mutants
    ]


# No file has a line of so many digits: the name is of no site (#3660).
@given(st.integers(10, 5000))
def test_a_line_no_file_has_is_no_site(digits: int) -> None:
    """Its survivor stands, and nothing is a traceback."""
    assert mr.sites([f"a.rs:{'1' * digits}:1: delete !"]) == []


@given(st.one_of(JSON, st.dictionaries(st.sampled_from([*mr.COUNTS, "x"]), JSON)))
def test_a_count_is_stated_where_it_is_a_whole_number(document: object) -> None:
    """Zero is one; null, a boolean, a text and a missing one are not."""
    held = document if isinstance(document, dict) else {}
    want = {k: held[k] for k in mr.COUNTS if type(held.get(k)) is int}
    assert mr.stated(document) == want
    assert mr.missing_counts(document) == [k for k in mr.COUNTS if k not in want]


# A file's name: anything but a newline and a NUL, which no path holds.
NAMED = st.text(
    st.one_of(
        st.sampled_from("ab .:\\\r\u2028"),
        st.characters(codec="utf-8", exclude_characters="\n\0/"),
    ),
    min_size=1,
    max_size=8,
).filter(lambda name: not name.endswith("\r"))


@given(st.lists(st.lists(NAMED, max_size=4), max_size=3), st.sampled_from(["", "/"]))
@example([[":"]], "")
def test_each_file_the_compiler_names_was_read(
    builds: list[list[str]], start: str
) -> None:
    """Every build's, at any depth, each blank escaped as rustc writes it."""
    with trees.standing({}) as root:
        prefix = f"{root}/src/" if start else "src/"
        for at, paths in enumerate(builds):
            spelled = [f"{prefix}{path}".replace(" ", "\\ ") for path in paths]
            info = root / "target" / f"{at}" / "deps" / "a-1.d"
            info.parent.mkdir(parents=True)
            rule = f"/t/a-1.d: {' '.join(['src/lib.rs', *spelled])}\n\n"
            info.write_bytes((rule + "".join(f"{p}:\n\n" for p in spelled)).encode())
        want = {Path(root, "src", p).resolve() for p in chain.from_iterable(builds)}
        assert mr.sources_read(root / "target") == want


# A NUL anywhere in a name, which no path holds.
@given(NAMED, NAMED)
def test_a_file_no_path_holds_is_refused(before: str, after: str) -> None:
    """A survivor's, and one the compiler names: refused, never a traceback."""
    name = f"{before}\0{after}"
    escaped = name.replace(" ", "\\ ")
    with pytest.raises(decoded.UndecodableError, match=r" is not a path$"):
        mr.sites([f"{name}:1:1: delete !"])
    with (
        trees.standing({}, untracked={"a.d": f"{escaped}:\n"}) as root,
        pytest.raises(decoded.UndecodableError, match=r" is not a path$"),
    ):
        mr.sources_read(root)


# --- the runs of a workspace ---


class Member(NamedTuple):
    """One crate of a drawn workspace, and whether cargo runs doc tests of it."""

    package: Package
    doc_tests: bool

    @property
    def name(self) -> str:
        """The crate's name."""
        return self.package.name

    @property
    def pgrx(self) -> bool:
        """Whether it is a pgrx extension: it declares a major."""
        return bool(self.package.majors)

    @property
    def record(self) -> dict[str, object]:
        """The member as `cargo metadata` reports it, its library's target last."""
        document = self.package.document([])
        library = {"name": self.name, "kind": ["lib"], "doctest": self.doc_tests}
        targets = [target | {"doctest": False} for target in self.targets]
        return document | {"targets": [*targets, library]}

    @property
    def targets(self) -> list[dict[str, object]]:
        """Its drawn targets, as cargo prints them."""
        return [{"name": n, "kind": list(kinds)} for n, kinds in self.package.targets]


# cargo refuses a workspace with two members of one name.
MEMBERS = (
    WORKSPACES
    .map(lambda workspace: workspace.members)
    .filter(lambda held: len({package.name for package in held}) == len(held))
    .flatmap(
        lambda held: st.tuples(
            *(st.builds(Member, st.just(package), st.booleans()) for package in held)
        )
    )
)
type Members = tuple[Member, ...]


def document(members: Members) -> dict[str, object]:
    """Write a workspace as `cargo metadata --no-deps` reports it.

    Returns:
        The document.

    """
    return {
        "packages": [member.record for member in members],
        "workspace_members": [member.package.id for member in members],
        "workspace_root": ROOT,
    }


class Postgres(NamedTuple):
    """What the machine holds: whether it provisions, and the pinned majors."""

    provisions: bool
    default: str | None
    pinned: frozenset[str]

    def stand_in(self, patched: pytest.MonkeyPatch) -> None:
        """Answer for pgrx_env's three steps, which need a Postgres."""

        def provision(env: Mapping[str, str]) -> str | None:
            del env
            if not self.provisions:
                raise findings.RefusedError("no postgres")
            return self.default

        def check(major: str, env: Mapping[str, str]) -> dict[str, str]:
            del env
            if major not in self.pinned:
                raise findings.RefusedError(f"no icu for {major}")
            return {}

        def compile_env(major: str | None, env: Mapping[str, str]) -> dict[str, str]:
            del env
            return {} if major is None else {"ICU": major}

        patched.setattr(pgrx_env, "provision", provision)
        patched.setattr(pgrx_env, "check", check)
        patched.setattr(pgrx_env, "compile_env", compile_env)


POSTGRES = st.builds(
    Postgres,
    st.sampled_from([True, True, False]),
    st.one_of(st.none(), MAJOR.map(str)),
    # Most majors, or a few.
    st.one_of(
        st.just(frozenset(map(str, range(13, 20)))),
        st.frozensets(MAJOR.map(str), max_size=4),
    ),
)


def planned(members: Members, postgres: Postgres) -> list[mr.Target | str]:
    """Name the runs a workspace is owed, with no environment in them.

    Returns:
        Each run, or why there is none.

    """
    crates = dict(zip(members, surface(document(members)), strict=True))
    plain = [member for member in members if not member.pgrx]
    pgrx = [member for member in members if member.pgrx]
    shared = postgres.default if pgrx and postgres.provisions else None
    runs: list[mr.Target | str] = []
    if plain and shared is not None and shared not in postgres.pinned:
        runs.append(
            f"workspace at pg{shared}: no ICU headers for it are pinned (above)"
        )
    elif plain:
        documented = [member.name for member in plain if member.doc_tests]
        runs.append(
            mr.Target(
                "workspace",
                [*flags([m.name for m in plain]), "--all-features"],
                {} if shared is None else {"ICU": shared},
                documented=[*flags(documented), "--all-features"] if documented else [],
                crates=[crates[member] for member in plain],
            )
        )
    for member in pgrx:
        name = member.name
        majors = [f for f in member.package.default or () if f[2:].isdecimal()]
        major = majors[0] if len(majors) == 1 else ""
        digits = major.removeprefix("pg")
        if not major:
            runs.append(f"{name}: {mr.NO_SINGLE_MAJOR}")
        elif not postgres.provisions:
            runs.append(f"{name} at {major}: no Postgres could be provisioned")
        elif digits not in postgres.pinned:
            runs.append(f"{name} at {major}: no ICU headers for it are pinned (above)")
        else:
            own = [*flags([name]), "--features", "pg_test"]
            runs.append(mr.Target(f"{name}-{major}", own, {"ICU": digits}, pgrx=True))
    return runs


def flags(names: list[str]) -> list[str]:
    """Spell the flags that name packages.

    Returns:
        Two for each.

    """
    return [*chain.from_iterable(("--package", name) for name in names)]


@given(MEMBERS, POSTGRES)
def test_each_crate_has_its_run_or_the_words_why_not(
    members: Members, postgres: Postgres
) -> None:
    """The plain ones in one, each extension in its own, at its one major."""
    with pytest.MonkeyPatch.context() as patched:
        for name in list(os.environ):
            patched.delenv(name)
        postgres.stand_in(patched)
        if not members:
            with pytest.raises(findings.RefusedError, match="no crate in the work"):
                list(mr.targets(document(members)))
            return
        runs = captured(lambda: list(mr.targets(document(members)))).returned
    assert runs == planned(members, postgres)


@given(st.sampled_from([None, 3, [3], [{"name": 3}], [{"name": "a", "features": 3}]]))
def test_metadata_of_another_shape_is_refused(packages: object) -> None:
    """The field by its name, under the leg's."""
    extension = Crate("a", "a@1", (17,), "a")
    with pytest.raises(findings.RefusedError, match=r"^cargo metadata: packages"):
        list(mr.extensions({"packages": packages}, [extension], provisioned=True))


# --- a whole run, cargo stood in for ---


class Mutant(NamedTuple):
    """One mutant of a drawn workspace, and all that becomes of it."""

    crate: str
    name: str
    line: int
    # Whether the config leaves it out, a record explains it, and the change
    # touches its line.
    excluded: bool
    recorded: bool
    touched: bool
    # What the tests make of it, and the doc tests where they are asked.
    tests: str
    doc_tests: str
    # Whether the build read its file, and how often its line ran, if known.
    built: bool
    ran: int | None

    @property
    def path(self) -> str:
        """Its file: one for those the build reads, one for the others."""
        return f"{self.crate}/src/{'lib' if self.built else 'windows'}.rs"


OUTCOME = st.sampled_from([
    "caught",
    "missed",
    "missed",
    "missed",
    "timeout",
    "unviable",
])
NEVER_JUDGED = 4


class World(NamedTuple):
    """A workspace, its mutants, and how each tool answers of it."""

    members: Members
    mutants: list[Mutant]
    # Each source, its records in it.
    files: dict[str, str]
    # The place of each record that names no mutant.
    stale: list[tuple[str, int]]
    named: tuple[int, int]
    gating: bool
    in_place: bool
    # The start of cargo-mutants that leaves the tree changed, from 1; 0 for none.
    leaves: int
    # The starts that judge nothing.
    fails: frozenset[int]
    # Whether the check of the survivors' files fails, and the measurement.
    unchecked: bool
    unmeasured: bool
    # What the first run leaves for its counts, and why they are not read; the
    # document it owes, and "", in most.
    counts: tuple[str | None, str]


FLAG = st.sampled_from([False, False, False, True])
COUNTED = ("", "")
# A run that leaves no counts, or a document that does not state them all.
COUNTS = st.sampled_from([
    *[COUNTED] * 5,
    (None, "cargo mutants wrote no outcomes.json"),
    ("{", "outcomes.json: Expecting property name"),
    ("[]", "outcomes.json states no total_mutants"),
])


def draw_world(draw: st.DrawFn) -> World:
    """Draw a workspace of a crate or more, a source file or two in each.

    Returns:
        The world.

    """
    members = draw(MEMBERS.filter(lambda held: any(not m.pgrx for m in held)))
    mutants: list[Mutant] = []
    files: dict[str, list[str]] = {}
    stale: list[tuple[str, int]] = []
    for member in members:
        for number in range(draw(st.integers(1, 5))):
            mutant = Mutant(
                member.name,
                "",
                0,
                *(draw(FLAG), draw(FLAG), not draw(FLAG)),
                *(draw(OUTCOME), draw(OUTCOME)),
                draw(st.sampled_from([True, True, False])),
                draw(st.sampled_from([None, 0, 3])),
            )
            lines = files.setdefault(mutant.path, [])
            text = draw(MUTATION)
            if mutant.recorded:
                lines.append(f"{mr.MARK} {text}: one value")
            elif draw(FLAG):
                lines.append(f"{mr.MARK} no such text: gone")
                stale.append((mutant.path, len(lines)))
            lines.append("code")
            name = name_of(mutant.path, len(lines), text, column=number + 1)
            mutants.append(mutant._replace(name=name, line=len(lines)))
    n = draw(st.sampled_from([1, 1, 2, 3]))
    return World(
        members,
        mutants,
        {path: "".join(f"{x}\n" for x in lines) for path, lines in files.items()},
        stale,
        (draw(st.integers(1, n)), n),
        *(draw(st.booleans()), draw(st.booleans())),
        draw(st.sampled_from([0, 0, 0, 1, 2])),
        frozenset({draw(st.sampled_from([0, 0, 0, 1, 2, 3]))}),
        *(draw(FLAG), draw(FLAG)),
        draw(COUNTS),
    )


WORLD = st.composite(draw_world)()


def values(argv: list[str], flag: str) -> list[str]:
    """Read every value a command line gives a flag.

    Returns:
        The values, in order.

    """
    return [value for name, value in pairwise(argv) if name == flag]


@dataclass
class Cargo:
    """cargo-mutants as the leg starts it, answering from a world."""

    world: World
    starts: int = 0
    changed: bool = False

    def selected(self, argv: list[str]) -> list[Mutant]:
        """Pick the mutants a command line names, in the listing's order.

        Returns:
            Those of its packages, less what its flags leave out.

        """
        packages = values(argv, "--package")
        left_out = values(argv, "--exclude-re")
        only = values(argv, "--re")
        found = [
            m
            for m in self.world.mutants
            if m.crate in packages
            and ("--no-config" in argv or not m.excluded)
            and ("--in-diff" not in argv or m.touched)
            and not any(re.search(pattern, m.name) for pattern in left_out)
            and (not only or any(re.search(pattern, m.name) for pattern in only))
        ]
        for spelled in values(argv, "--shard"):
            k, n = map(int, spelled.split("/"))
            found = found[k::n]
        return found

    def answer(self, call: Call) -> Answer | None:
        """Answer a listing, or rustc's platform.

        Returns:
            What it prints; None for a command the leg does not start here.

        """
        if call.argv == ["rustc", "--print", "host-tuple"]:
            return Answer(out=b"planted-host\n")
        if call.argv[:3] != ["cargo", "mutants", "--list"]:
            return None
        names = (f"{mutant.name}\n" for mutant in self.selected(call.argv))
        return Answer(out="".join(names).encode())

    def echoed(self, argv: list[str], env: Mapping[str, str]) -> int:
        """Mutate as cargo-mutants does: judge what is named, and say so.

        Returns:
            Its status.

        """
        assert env["CARGO_INCREMENTAL"] == "1"
        self.starts += 1
        self.changed |= self.starts == self.world.leaves
        out = Path(*values(argv, "--output"))
        out.mkdir(exist_ok=True)
        if self.starts in self.world.fails:
            return NEVER_JUDGED
        doc_tests = "--cargo-test-arg=--doc" in argv
        judged = self.selected(argv)
        held = {
            outcome: [
                m.name
                for m in judged
                if (m.doc_tests if doc_tests else m.tests) == outcome
            ]
            for outcome in ("caught", "missed", "timeout", "unviable")
        }
        (out / "mutants.out").mkdir()
        for outcome, names in held.items():
            text = "".join(f"{name}\n" for name in names)
            (out / "mutants.out" / f"{outcome}.txt").write_text(text)
        counts = {outcome: len(names) for outcome, names in held.items()}
        owed = json.dumps(counts | {"total_mutants": len(judged)})
        left = self.world.counts[0] if self.starts == 1 else ""
        if left is not None:
            (out / "mutants.out" / "outcomes.json").write_text(left or owed)
        return 2 if held["missed"] else 3 if held["timeout"] else 0

    def unrestored(self, language: str, tool: str) -> list[findings.RefusedError]:
        """Name the file a start left changed, once one has.

        Returns:
            Its refusal, or none.

        """
        del tool
        left = findings.RefusedError("left changed", subject=language)
        return [left] if self.changed else []

    def built(self, run: mr.Run) -> set[Path]:
        """Say which files were built.

        Returns:
            The world's own.

        Raises:
            RefusedError: the world's check fails.

        """
        del run
        if self.world.unchecked:
            raise findings.RefusedError("built nothing", subject="rust")
        return {Path(m.path).resolve() for m in self.world.mutants if m.built}

    def measure(self, run: mr.Run) -> dict[str, dict[int, int]]:
        """Say which lines ran, which the weekly run alone asks (#3907).

        Returns:
            The world's own.

        Raises:
            RefusedError: the world's measurement fails.

        """
        del run
        assert not self.world.gating
        if self.world.unmeasured:
            raise findings.RefusedError("measured nothing", subject="rust")
        ran: dict[str, dict[int, int]] = {}
        for m in self.world.mutants:
            if m.ran is not None:
                ran.setdefault(m.path, {})[m.line] = m.ran
        return ran

    def stand_in(self, patched: pytest.MonkeyPatch, postgres: Postgres) -> None:
        """Take cargo's place, and the change's, for the leg."""
        workspace = document(self.world.members)
        patched.setattr(mr, "tools", lambda: None)
        patched.setattr(cargo_workspace, "workspace", lambda: workspace)
        patched.setattr(session, "echoed", self.echoed)
        patched.setattr(mr, "built", self.built)
        patched.setattr(mr, "measure", self.measure)
        patched.setattr(mutation_diff, "measured", lambda _: "base")
        patched.setattr(mutation_diff, "patch", lambda _: b"")
        patched.setattr(mutation_diff, "uncommitted", lambda _: [])
        patched.setattr(mutation_diff, "unrestored", self.unrestored)
        postgres.stand_in(patched)


@dataclass
class Owed:
    """What the leg owes a world, worked out mutant by mutant."""

    total: int = 0
    killed: int = 0
    excluded: int = 0
    survivors: list[str] = field(default_factory=list)
    not_covered: list[str] = field(default_factory=list)
    not_built: list[str] = field(default_factory=list)
    timed_out: list[str] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    unmeasured: int = 0
    left: bool = False

    @property
    def red(self) -> bool:
        """Whether anything of the runs is red."""
        survived = [*self.survivors, *self.not_covered]
        return bool(survived or self.runs or self.unmeasured or self.left)


def uncounted(world: World, target: mr.Target, asked: Owed, *, survived: bool) -> int:
    """Add what the first run comes to where its counts do not read.

    Its doc tests are started before its counts are read, and say nothing.

    Returns:
        How many times cargo-mutants has been started by its end.

    """
    starts = 1
    if survived and target.documented and asked.left:
        asked.runs.append(f"{target.name}'s doc tests: {mr.NOT_STARTED}")
    elif survived and target.documented:
        starts = 2
        asked.left = world.in_place and 0 < world.leaves <= starts
    asked.runs.append(f"{target.name}: {world.counts[1]}")
    return starts


def judged_by(world: World, target: mr.Target, asked: Owed, starts: int) -> int:
    """Add what one target's run comes to.

    Returns:
        How many times cargo-mutants has been started by its end.

    """
    names = values(target.flags, "--package")
    own = [m for m in world.mutants if m.crate in names]
    touched = [m for m in own if m.touched or not world.gating]
    # A record explains each mutant of its text at its site, its own alone here.
    listed = [m for m in touched if not m.excluded and not m.recorded]
    asked.excluded += len(touched) - len(listed)
    k, n = world.named
    here = listed[k - 1 :: n]
    if not here:
        return starts
    if asked.left:
        asked.runs.append(f"{target.name}: {mr.NOT_STARTED}")
        return starts
    starts += 1
    asked.left = world.in_place and 0 < world.leaves <= starts
    if starts in world.fails:
        asked.runs.append(mr.exited(target.name, NEVER_JUDGED))
        return starts
    missed = [m for m in here if m.tests == "missed"]
    if starts == 1 and world.counts != COUNTED:
        return uncounted(world, target, asked, survived=bool(missed))
    asked.total += len(here)
    asked.killed += sum(m.tests in {"caught", "timeout"} for m in here)
    asked.timed_out += [m.name for m in here if m.tests == "timeout"]
    if missed and target.documented and asked.left:
        asked.runs.append(f"{target.name}'s doc tests: {mr.NOT_STARTED}")
    elif missed and target.documented:
        starts += 1
        asked.left = world.in_place and 0 < world.leaves <= starts
        if starts in world.fails:
            asked.runs.append(mr.exited(f"{target.name}'s doc tests", NEVER_JUDGED))
        else:
            of = values(target.documented, "--package")
            noticed = [
                m
                for m in missed
                if m.crate in of and m.doc_tests in {"caught", "timeout"}
            ]
            asked.timed_out += [m.name for m in noticed if m.doc_tests == "timeout"]
            asked.killed += len(noticed)
            missed = [m for m in missed if m not in noticed]
    asked.survivors += [m.name for m in missed]
    return starts


def owed(world: World, postgres: Postgres) -> Owed:
    """Work out what every mutant of a world comes to.

    Returns:
        The counts, and each name under what became of it.

    """
    asked = Owed()
    starts = 0
    plain: list[str] = []
    for target in planned(world.members, postgres):
        if isinstance(target, str):
            asked.runs.append(target)
            continue
        before = len(asked.survivors)
        starts = judged_by(world, target, asked, starts)
        if not target.pgrx:
            plain = asked.survivors[before:]
    # The survivors of the plain crates are asked about, where the tree is still
    # the commit when every run has ended.
    if not plain or asked.left:
        return asked
    if world.unchecked:
        asked.unmeasured = 1
        return asked
    by_name = {m.name: m for m in world.mutants}
    asked.not_built = [name for name in plain if not by_name[name].built]
    built = [name for name in plain if by_name[name].built]
    # The weekly run alone asks of those left which lines ran (#3907).
    if built and not world.gating:
        if world.unmeasured:
            asked.unmeasured = 1
        else:
            asked.not_covered = [name for name in built if by_name[name].ran == 0]
    taken = {*asked.not_built, *asked.not_covered}
    asked.survivors = [name for name in asked.survivors if name not in taken]
    return asked


@contextlib.contextmanager
def standing(
    world: World, postgres: Postgres, environment: dict[str, str]
) -> Generator[Path]:
    """Step into a world's tree, cargo stood in for, its output taken.

    Yields:
        The tree.

    """
    cargo = Cargo(world)
    with (
        trees.standing(world.files | {mr.ADOPTION: ""}) as root,
        answering(cargo.answer, real=["git"], **environment),
        pytest.MonkeyPatch.context() as patched,
    ):
        if "CI" not in environment:
            patched.delenv("CI", raising=False)
        cargo.stand_in(patched, postgres)
        yield root


def held_to(
    world: World, postgres: Postgres, verdict: mr.Verdict, records: list[mr.Record]
) -> None:
    """Assert which records are idle: each stale one, and each of no run's file."""
    runs = [t for t in planned(world.members, postgres) if isinstance(t, mr.Target)]
    listed = {name for run in runs for name in values(run.flags, "--package")}
    files = {mutant.path for mutant in world.mutants if mutant.crate in listed}
    idle = [
        f"{r.spelled} {r.mutation} is "
        for r in records
        if (r.path, r.line) in world.stale or r.path not in files
    ]
    assert len(verdict.records) == len(idle)
    assert all(map(str.startswith, verdict.records, idle, strict=True))


# A crate and its one mutant, which no test kills: its name holds a mark the
# runner reads as a command.
CRATE = Member(
    Package(
        name="b",
        version="0.0.0",
        member=True,
        directory="b-0.0.0",
        rust_version=None,
        publish=None,
        features=(),
        default=None,
        pgrx=False,
        harness=False,
        license=None,
        license_file=None,
        targets=(),
    ),
    doc_tests=False,
)
MARKED = World(
    members=(CRATE,),
    mutants=[
        Mutant(
            crate="b",
            name="b/src/lib.rs:1:1: ##[ in check",
            line=1,
            excluded=False,
            recorded=False,
            touched=True,
            tests="missed",
            doc_tests="caught",
            built=True,
            ran=None,
        )
    ],
    files={"b/src/lib.rs": "code\n"},
    stale=[],
    named=(1, 1),
    gating=False,
    in_place=False,
    leaves=0,
    fails=frozenset({0}),
    unchecked=False,
    unmeasured=False,
    counts=COUNTED,
)


# Every way a mutant is judged, in one run or in several.
@given(WORLD, POSTGRES)
@example(MARKED, Postgres(provisions=True, default=None, pinned=frozenset()))
def test_every_mutant_is_counted_where_its_tests_put_it(
    world: World, postgres: Postgres
) -> None:
    """The verdict of `mutate_all`, and what `main` makes of it."""
    want = owed(world, postgres)
    k, n = world.named
    environment = {mr.SHARD: f"{k}/{n}", "MUTANTS_SUMMARY_DIR": "deep/summary"}
    if world.in_place:
        environment["CI"] = "true"
    with standing(world, postgres, environment):
        records = mr.read_records()
        verdict = mr.mutate_all(world.named, records, gating=world.gating)
    with standing(world, postgres, environment) as root:
        argv = ["gate"] if world.gating else []
        said = ended("audit:mutants", lambda: mr.main(argv))
        row = root / "deep" / "summary" / "rust.tsv"
        written = row.read_text() if row.exists() else None
    held_to(world, postgres, verdict, records)
    survived = len(want.survivors) + len(want.not_covered)
    assert (verdict.total, verdict.killed, verdict.survived, verdict.excluded) == (
        *(want.total, want.killed, survived),
        want.excluded,
    )
    assert verdict.survivors == want.survivors
    assert verdict.not_covered == want.not_covered
    assert verdict.not_built == want.not_built
    assert verdict.timed_out == want.timed_out
    # A document that is empty states none of its counts, a line for each.
    runs = [line for line in verdict.runs if not line.endswith(tuple(mr.COUNTS[1:]))]
    assert len(runs) == len(want.runs)
    assert all(map(str.startswith, runs, want.runs, strict=True))
    assert len(verdict.unmeasured) == want.unmeasured
    assert bool(verdict.left) == want.left
    assert said.status == int(want.red or bool(verdict.records))
    counts = f"{want.total}\t{want.killed}\t{survived}\t{want.excluded}"
    assert written == (None if want.runs else f"{k}/{n}\t{counts}\twhole\n")
    lines = said.out.splitlines()
    for name in want.survivors:
        assert f"audit:mutants: rust: survived: {name}" in lines


@given(WORLD, POSTGRES, st.integers(1, 9))
def test_the_listing_starts_no_more_than_the_mutants_fill(
    world: World, postgres: Postgres, most: int
) -> None:
    """Every run's mutants counted, the largest one's shards, stale records red."""
    # Nothing is compiled, so each extension counts, whatever run it would have.
    names = [[m.name for m in world.members if not m.pgrx]]
    names += [[m.name] for m in world.members if m.pgrx]
    counts = [
        sum(
            m.crate in crates and m.touched and not (m.excluded or m.recorded)
            for m in world.mutants
        )
        for crates in names
    ]
    with standing(world, postgres, {"GITHUB_OUTPUT": "output"}) as root:
        said = ended("audit:mutants", lambda: mr.main(["listing", str(most)]))
        output = root / "output"
        written = output.read_text() if output.exists() else None
    assert said.status == int(bool(world.stale))
    assert len(said.err.splitlines()) == len(world.stale)
    largest = max(counts)
    of = min(most, max(1, largest // mutation_diff.SLICE)) if largest else 0
    shards = json.dumps(list(range(1, of + 1)))
    want = f"count={sum(counts)}\nshards={shards}\nof={of}\n"
    assert written == (None if world.stale else want)


# `build` makes what every run starts from, and stops at the first that fails.
@given(MEMBERS.filter(bool), POSTGRES, st.sampled_from([0, 0, 1, 2]))
def test_the_build_makes_each_run_its_start(
    members: Members, postgres: Postgres, fails: int
) -> None:
    """Every plain crate alone, then all, then each extension; or a refusal."""
    world = World(
        *(members, [], {}, [], (1, 1)),
        gating=False,
        in_place=False,
        leaves=0,
        fails=frozenset(),
        unchecked=False,
        unmeasured=False,
        counts=COUNTED,
    )
    started: list[list[str]] = []

    def echoed(argv: list[str], env: Mapping[str, str]) -> int:
        assert env["CARGO_INCREMENTAL"] == "1"
        started.append(argv)
        return 101 if len(started) == fails else 0

    want: list[list[str]] = []
    why = ""
    for run in planned(members, postgres):
        if isinstance(run, str):
            why = run
            break
        if run.pgrx:
            want.append(["cargo", "test", "--no-run", *run.flags])
            continue
        alone = [flags([crate.name]) for crate in run.crates]
        every = [*alone, flags([crate.name for crate in run.crates])]
        nextest = ["cargo", "nextest", "run", "--no-run"]
        want += [
            [*nextest, *named, "--all-features"]
            for named in (every if len(alone) > 1 else alone)
        ]
    if 0 < fails <= len(want):
        want = want[:fails]
        why = f"{' '.join(want[-1])} exited 101"
    with (
        standing(world, postgres, {}),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(session, "echoed", echoed)
        said = ended("test:rust-mutants", lambda: mr.main(["build"]))
    assert started == want
    assert said.status == int(bool(why))
    assert said.err.endswith(f"test:rust-mutants: rust: {why}\n" if why else "")


# What stops the leg before it starts a tool, whichever use it is put to.
@given(
    st.sampled_from([[], ["gate"], ["listing", "2"], ["build"]]),
    st.sampled_from(["unadopted", "skip", "malformed", "edited"]),
)
def test_a_tree_that_cannot_be_judged_starts_nothing(
    argv: list[str], fault: str
) -> None:
    """Skipped, or red by name: a skip, a malformed record, an edited tree."""
    source = {"skip": f"#[{mr.SKIP}]", "malformed": f"{mr.MARK} delete !:"}
    files = {"src/lib.rs": f"{source.get(fault, 'code')}\n"}
    if fault != "unadopted":
        files[mr.ADOPTION] = ""
    dirty = [" M src/lib.rs"] if fault == "edited" else []
    with trees.standing(files), pytest.MonkeyPatch.context() as patched:
        patched.setenv("CI", "true")
        patched.setattr(mr, "tools", lambda: None)
        patched.setattr(mutation_diff, "dirty", lambda: dirty)
        patched.setattr(cargo_workspace, "workspace", dict)
        said = ended("audit:mutants", lambda: mr.main(argv))
    whys = {
        "unadopted": "",
        "skip": "#[mutants::skip] in the tree:",
        "malformed": f"src/lib.rs:1: {mr.MARK} delete ! gives no reason",
        "edited": "uncommitted:  M src/lib.rs",
    }
    why = whys[fault]
    # `build` reads no record, and neither it nor `listing` writes in the tree.
    late = argv == ["build"] or (argv[:1] == ["listing"] and fault == "edited")
    if why and late:
        why = f"{mr.ADOPTION} tracked but no crate in the workspace"
    assert said.status == int(bool(why))
    assert said.err.startswith(f"audit:mutants: rust: {why}\n" if why else "")
    assert bool(said.out) == (fault == "unadopted")


# What a tool prints, some of it no text, and the status it ends with.
@given(
    st.sampled_from(["cargo", "rustc"]),
    st.sampled_from([0, 0, 1, 101]),
    st.one_of(
        st.lists(MUTATION, max_size=3).map(lambda said: "\n".join(said).encode()),
        st.binary(max_size=12),
    ),
)
@example("cargo", 0, b"src/caf\xe9.rs:1:1: delete !\n")
@example("rustc", 0, b"\xff\n")
def test_a_tools_answer_is_read_or_refused(
    tool: str, status: int, printed: bytes
) -> None:
    """Its lines, or its one; a failure, or bytes that are no text, by name."""
    asked = (
        "cargo mutants --list --x" if tool == "cargo" else "rustc --print host-tuple"
    )
    with answering(lambda _: Answer(status, printed)):
        ask = partial(mr.listing, ["--x"]) if tool == "cargo" else mr.host
        if status:
            with pytest.raises(findings.RefusedError, match="exited") as refused:
                ask()
            assert str(refused.value) == f"{asked} exited {status}"
            return
        try:
            text = printed.decode().replace("\r\n", "\n")
        except UnicodeDecodeError:
            with pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte "):
                ask()
            return
        said = ask()
    lines = [line for line in text.split("\n") if line.strip()]
    assert said == (lines if tool == "cargo" else text.strip())


@given(st.sampled_from([None, "", "deep/summary"]), st.text("0123/\tabc", max_size=9))
def test_a_row_is_written_where_the_totals_job_reads_one(
    folder: str | None, row: str
) -> None:
    """One line in the directory named, made if need be; else nothing."""
    with trees.standing({}) as root, pytest.MonkeyPatch.context() as patched:
        patched.delenv("MUTANTS_SUMMARY_DIR", raising=False)
        if folder is not None:
            patched.setenv("MUTANTS_SUMMARY_DIR", folder)
        mr.summary(row)
        written = {p.name: p.read_text() for p in root.rglob("*.tsv")}
    assert written == ({"rust.tsv": f"{row}\n"} if folder else {})
