"""belt/gate_shard.py's plan and its rows, over trees nobody wrote.

The properties beside `test_gate_shard.py`'s fixed rows (#3663):

- Cover (C): whatever tasks a tree has, on whatever counts and platforms,
  each task of a leg has its shards 1 to n on each platform the leg runs
  on, in one matrix each, and the lints of the lint shards are every lint,
  each started once.
- Judgment (J): the counts, the canon's table, the plan's rows and the
  shards' reports are read or refused, by what each holds; a row's status
  is mise's, and nothing is started where mise and the plan disagree.
- Refusal (R): no variable, file or tool's answer ends any other way.

git and mise are answered in this process (tests/support/answering.py).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import collections
import contextlib
import fnmatch
import functools
import json
import operator
import os
import re
import shutil
import tempfile
from contextlib import chdir
from dataclasses import dataclass
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    coverage_measure,
    decoded,
    findings,
    gate_shard,
    gate_table,
    mise_config,
    queue_head,
    shard,
    shard_times,
)
from tests.support import git_lists, prop_toml
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended
from tests.support.outcome import outcome, words
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back, runner_in

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from belt.mise_tasks import Task
    from tests.support.answering import Tools

X64, ARM = "linux-x64", "linux-arm64"
CEILING = 8
COSTS = gate_shard.Costs(
    platforms=[X64],
    images={X64: "an-x64-image", ARM: "an-arm-image"},
    lint_shards=2,
    ceiling=CEILING,
    languages={
        "mutants": {"rust": 2, "go": 3, "python": 1, "typescript": 4},
        "deep-tests": {"python": 5, "typescript": 1},
    },
)
type Table = dict[str, object]
# An alias, which a signature prints by name: `Task` is a type checker's alone.
type Tasks = dict[str, Task]


# J: the canon's table.
# Mostly good, or no table drawn would be read.
COUNT = st.sampled_from([1, 2, 3, 8]) | st.integers(-1, 300)
SHARDS: dict[str, st.SearchStrategy[object]] = {
    "platforms": st.lists(st.sampled_from([X64, ARM])),
    "images": st.just({X64: "a", ARM: "b"}),
    "lint": COUNT,
    "ceiling": st.sampled_from([8, 256, 256, 257, 1]),
    "mutants": st.fixed_dictionaries(
        dict.fromkeys(gate_shard.LANGUAGES["mutants"], COUNT)
    ),
    "deep-tests": st.fixed_dictionaries(
        dict.fromkeys(gate_shard.LANGUAGES["deep-tests"], COUNT)
    ),
}
WHOLE = st.fixed_dictionaries(SHARDS)


@given(
    WHOLE
    | st.builds(
        lambda table, key, odd: {**table, key: odd},
        WHOLE,
        st.sampled_from([*SHARDS, "other"]),
        prop_toml.VALUE | st.just(dict.fromkeys(["java", *gate_shard.RUNNERS], 1)),
    )
)
def test_the_canons_table_is_read_or_refused(table: Table) -> None:
    """Every count from 1 to the ceiling, and that within GitHub's limit."""
    source = prop_toml.written({"shards": table}).encode()
    got = outcome(lambda: support.from_file(gate_shard.load, source))
    if isinstance(got, gate_shard.Costs):
        counts = [
            got.lint_shards,
            *(n for t in got.languages.values() for n in t.values()),
        ]
        assert all(1 <= n <= got.ceiling <= gate_shard.MATRIX_LIMIT for n in counts)
        assert (got.lint_shards, got.ceiling) == (table["lint"], table["ceiling"])
        assert got.languages == {leg: table[leg] for leg in gate_shard.LANGUAGES}


# J: the repository's variable.
NAMED = st.integers(-1, CEILING + 1)
TABLES: dict[str, st.SearchStrategy[object]] = {
    "lint": NAMED,
    "test": st.dictionaries(st.sampled_from(["test:a", "test:b"]), NAMED),
    "properties": st.dictionaries(st.text(max_size=3), NAMED),
    "mutants": st.dictionaries(st.sampled_from(["rust", "python", "java"]), NAMED),
    "deep-tests": st.dictionaries(st.sampled_from(["python", "rust"]), NAMED),
}


def is_count(value: object) -> bool:
    """Say whether a value is a count the variable may hold.

    Returns:
        True for a whole number from 1 to the ceiling.

    """
    return type(value) is int and 1 <= value <= CEILING


def is_table(key: str, value: object) -> bool:
    """Say whether a value is what a key of the variable may hold.

    Returns:
        True for a count, or for a table of them by the names it takes.

    """
    if key == "lint":
        return is_count(value)
    if not decoded.is_object(value) or key not in TABLES:
        return False
    known = gate_shard.LANGUAGES.get(key)
    named = known is None or set(value) <= set(known)
    return named and all(map(is_count, value.values()))


@given(st.fixed_dictionaries({}, optional=TABLES) | prop_toml.document(*TABLES))
@example({"lint": True})
def test_the_variable_is_its_counts_or_every_defect(table: Table) -> None:
    """Read whole where every key is what it may be; else a line a defect."""
    text = prop_toml.written(table)
    red = words(lambda: gate_shard.read_counts(text, CEILING))
    if all(starmap(is_table, table.items())):
        assert red == []
        got = gate_shard.read_counts(text, CEILING)
        legs = {key: table[key] for key in gate_shard.STARTS if key in table}
        languages = {key: table[key] for key in gate_shard.LANGUAGES if key in table}
        assert (got.lint, got.tasks) == (table.get("lint"), legs)
        assert got.languages == languages
        return
    assert all(line.startswith("GATE_SHARDS: ") for line in red)
    bad = [key for key, value in table.items() if not is_table(key, value)]
    assert len(red) >= len(bad)


@given(st.text(max_size=12))
def test_any_text_is_counts_or_refused(text: str) -> None:
    """Typed by hand: a table of counts, or a refusal and no other end."""
    red = words(lambda: gate_shard.read_counts(text, CEILING))
    table = outcome(lambda: decoded.load_toml(text.encode()))
    if isinstance(table, findings.RefusedError):
        assert red == [str(table)]
        return
    assert (red == []) is all(starmap(is_table, table.items()))


# C: the task graph.
PART = st.text("ab.*", max_size=3)


@given(st.lists(PART, min_size=1, max_size=3), st.lists(PART, min_size=1, max_size=3))
def test_a_pattern_matches_group_by_group(pattern: list[str], name: list[str]) -> None:
    """`*` is any text within one `:` group, and every other sign itself."""
    want = len(pattern) == len(name) and all(
        map(fnmatch.fnmatchcase, name, pattern, strict=True)
    )
    found = gate_shard.glob(":".join(pattern)).fullmatch(":".join(name))
    assert (found is not None) is want


TASK = st.sampled_from(["test", "test:a", "test:b", "test:c", "gone"])
WANT = TASK | st.just("test:*")


type Want = tuple[str, bool | None, str]


def spelled(want: Want) -> object:
    """Spell a dependency as a config may.

    Returns:
        A name with its arguments, or a table where `optional` is said.

    """
    name, optional, words = want
    said = f"{name}{words}"
    return said if optional is None else {"task": said, "optional": optional}


DEPENDENCY = st.tuples(
    WANT, st.sampled_from([None, True, False]), st.sampled_from(["", " -x"])
)
GRAPH = st.dictionaries(
    TASK.filter(lambda name: name != "gone"),
    st.tuples(st.lists(DEPENDENCY, max_size=3), st.booleans(), st.booleans()),
)


@given(GRAPH)
def test_a_closure_is_all_a_task_reaches(
    graph: dict[str, tuple[list[Want], bool, bool]],
) -> None:
    """Before it or after it, by name or pattern, and each gap a line."""
    tasks: Tasks = {}
    for name, (wants, after, single) in graph.items():
        said = [spelled(want) for want in wants]
        key = "depends_post" if after else "depends"
        tasks[name] = {key: said[0] if single and said else said}
    edges = {
        name: [
            (want, optional is True)
            for want, optional, _ in (wants[:1] if single and wants else wants)
            # A lone table is no entry: mise takes a string or a list.
            if not (single and optional is not None)
        ]
        for name, (wants, _, single) in graph.items()
    }
    reached = {"test"} & tasks.keys()
    while True:
        found = {
            name
            for at in reached
            for want, _ in edges[at]
            for name in tasks
            if fnmatch.fnmatchcase(name, want)
        }
        if found <= reached:
            break
        reached |= found
    gaps = sorted(
        (at, want)
        for at in reached
        for want, optional in edges[at]
        if want not in tasks and "*" not in want and not optional
    )
    got, red = gate_shard.closure("test", tasks.get, sorted(tasks))
    assert got == sorted(reached, key=lambda name: (name != "test", name))
    assert sorted(red) == [
        f"{at} depends on {want}, which no tracked root mise config or the belt defines"
        for at, want in gaps
    ]


@given(st.dictionaries(st.sampled_from(["depends", "depends_post", "run"]), JSON))
def test_any_dependency_is_read_as_a_name_or_passed_over(task: Task) -> None:
    """A shape that is none is mise's to judge: here it names no task."""
    assert all(" " not in name.strip() for name, _ in gate_shard.depends(task))


# C: a whole tree, its files listed by git's answer.
def matched(files: list[str], specs: list[str]) -> list[str]:
    """List the files git's pathspecs match, `*` crossing a slash.

    Returns:
        The files, sorted.

    """
    kept = [spec.removeprefix(":(glob)") for spec in specs if spec[:2] != ":!"]
    out = [spec.removeprefix(":!") for spec in specs if spec[:2] == ":!"]

    def matches(file: str, patterns: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(file, pattern) for pattern in patterns)

    return sorted(f for f in files if matches(f, kept or ["*"]) and not matches(f, out))


def git(files: list[str], call: Call) -> Answer:
    """Answer `git ls-files` for a tree that tracks these files.

    Returns:
        Its listing, as git writes it.

    """
    assert "ls-files" in call.argv
    specs = call.argv[call.argv.index("--") + 1 :]
    return git_lists.listed(call, matched(files, specs))


PROPERTIES: Tasks = {
    "ci:properties": {
        "depends": ["test:python-properties", "test:typescript-properties"],
        "run": "echo",
    },
    "test:python-properties": {"file": "p"},
    "test:typescript-properties": {"file": "t"},
}
# The belt's lints: some of its own tools, some of the repository's toolchain.
BELT: Tasks = {
    **PROPERTIES,
    "lint:toolbelt-lock": {"file": "l"},
    "lint:typos": {"file": "y"},
    "lint:rust": {"file": "r", "mise_env": "rust"},
    "lint:go": {"file": "g", "mise_env": "go,python"},
    "audit:x": {"file": "x"},
}
TOOLCHAIN = {"lint:rust", "lint:go", "test:python-properties"}


@contextlib.contextmanager
def standing(
    config: Table, files: dict[str, str], mise: Callable[[Call], Answer], **env: str
) -> Generator[Tools]:
    """Stand in a tree that tracks these files, git and mise answered.

    Yields:
        The commands started.

    """
    held = {"mise.toml": prop_toml.written(config), "mise.lock": "", **files}

    def answer(call: Call) -> Answer:
        return git([*held], call) if call.program == "git" else mise(call)

    with tempfile.TemporaryDirectory() as scratch, chdir(scratch):
        for name, text in held.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text)
        with (
            answering(answer, **env) as tools,
            pytest.MonkeyPatch.context() as patched,
        ):
            patched.setattr(gate_shard, "load", lambda: COSTS)
            patched.setattr(mise_config, "belt_tasks", lambda: BELT)
            patched.setattr(mise_config, "toolchain_tasks", lambda: TOOLCHAIN)
            patched.setattr(shutil, "which", str)
            yield tools


def not_asked(call: Call) -> Answer:
    """Fail a plan that starts mise: it runs before any tool is installed."""
    pytest.fail(f"the plan started {call.argv}")


def step(call: Callable[[], int]) -> tuple[Ended, dict[str, str]]:
    """Run a command as a job's step does, its output file the runner's.

    Returns:
        How it ended, and each output as the runner reads it back.

    """
    with (
        tempfile.TemporaryDirectory() as beside,
        pytest.MonkeyPatch.context() as patched,
    ):
        runner = runner_in(Path(beside), patched)
        done = ended("gate", call)
        return done, dict(read_back(runner.outputs()))


# The last is a file's name that reads as an output of its own (#3708).
SUITES = ["test:a", "test:b", "test:c\nrows=[]"]
# Each property task, and the files whose presence gives it something to run.
PROPERTY = {
    "test:python-properties": {"prop_x.py": ""},
    "test:typescript-properties": {
        "a.prop.test.ts": "",
        "pnpm-lock.yaml": "packages:\n\n  fast-check@4.9.0:\n",
    },
}
SUITE = st.fixed_dictionaries(
    {}, optional={"run": st.just("x"), "mise_env": st.just("rust")}
)
LIKELY = st.integers(1, 4)
COUNTS = st.fixed_dictionaries(
    {},
    optional={
        "lint": LIKELY | NAMED,
        "test": st.dictionaries(st.sampled_from(["test", *SUITES]), LIKELY, max_size=2),
        "properties": st.dictionaries(st.sampled_from([*PROPERTY]), LIKELY, max_size=2),
    },
)
PLATFORMS = st.none() | st.lists(st.sampled_from([X64, ARM, "amiga"]), max_size=2)


def rows_of(text: object) -> list[Table]:
    """Read a printed matrix's rows.

    Returns:
        The rows.

    """
    document = decoded.as_object(decoded.load_json(str(text).encode()), "a matrix")
    return [
        decoded.as_object(row, "a row")
        for row in decoded.as_array(document["include"], "include")
    ]


@dataclass(frozen=True)
class Repository:
    """What the plan reads of a repository."""

    # The suites `test` depends on, and whether it runs a line of its own.
    suites: dict[str, Table]
    own: bool
    counts: Table
    platforms: list[str] | None
    crate: bool
    # The property tasks that have a file to run.
    properties: set[str]
    # The suites that are files, each of which says it runs from its
    # platform's build (#4014).
    marked: frozenset[str] = frozenset()

    @property
    def tasks(self) -> dict[str, Table]:
        """Write its tasks, as `[tasks]` holds them: those that are no file."""
        line: Table = {"run": "x"} if self.own else {}
        # A dependency ends at its first space, so a pattern names a name with one.
        wants = [re.sub(r"\s.*", "*", name) for name in {*self.suites, *self.marked}]
        written = {n: suite for n, suite in self.suites.items() if n not in self.marked}
        return {"test": {"depends": wants, **line}, **written}

    @property
    def files(self) -> dict[str, str]:
        """Write the files it tracks beside its config."""
        # An environment that pins nothing has no lock.
        found = {"Cargo.toml": "", "mise.rust.toml": ""} if self.crate else {}
        for task in self.properties:
            found |= PROPERTY[task]
        for task in self.marked:
            path = f"mise-tasks/{task.replace(':', '/')}"
            found[path] = f"#!x\n{mise_config.PLATFORM_BUILD}\n"
        if self.platforms is not None:
            named: Table = {"platforms": self.platforms}
            found[gate_table.FILE] = prop_toml.written(named)
        return found

    @property
    def running(self) -> list[str]:
        """Name the tasks of the test leg that run something."""
        written = [name for name, task in self.tasks.items() if "run" in task]
        return [*written, *self.marked]

    def named(self, leg: str) -> Table:
        """Read the counts it names for a leg's tasks.

        Returns:
            Each task's.

        """
        return decoded.as_object(self.counts.get(leg, {}), leg)

    @property
    def where(self) -> list[str]:
        """Name the platforms its test leg runs on."""
        return self.platforms or [X64]

    def refused(self) -> bool:
        """Say whether the plan must be refused.

        Returns:
            True for a count, a task or a platform that is none, a
            platform twice, or a list of none.

        """
        platforms = [X64] if self.platforms is None else self.platforms
        return (
            not is_count(self.counts.get("lint", 1))
            or not set(self.named("test")) <= set(self.running)
            or not set(self.named("properties")) <= self.properties
            or not platforms
            or "amiga" in platforms
            or len(set(platforms)) < len(platforms)
        )

    def shares(self, leg: str) -> dict[str, int]:
        """Give each row's task of a split leg its shards.

        Returns:
            Each task's, or `ci:<leg>` alone for a leg of one row or none.

        """
        tasks = self.running if leg == "test" else sorted(self.properties)
        where = self.where if leg == "test" else [X64]
        named = self.named(leg)
        shares = {task: decoded.as_int(named.get(task, 1), task) for task in tasks}
        alone = len(where) == 1 and [*shares.values()] == [1]
        return {f"ci:{leg}": 1} if alone or not shares else shares


REPOSITORY = st.builds(
    Repository,
    suites=st.dictionaries(st.sampled_from(SUITES), SUITE),
    own=st.booleans(),
    counts=COUNTS,
    platforms=PLATFORMS,
    crate=st.booleans(),
    properties=st.sets(st.sampled_from([*PROPERTY])),
    marked=st.frozensets(st.sampled_from(["test:a", "test:b"])),
)


def planned(tree: Repository) -> tuple[Ended, dict[str, str]]:
    """Plan a repository.

    Returns:
        How `gate-shard plan` ended, and its outputs.

    """
    env = {gate_shard.COUNTS: prop_toml.written(tree.counts)}
    with standing({"tasks": tree.tasks}, tree.files, not_asked, **env):
        return step(lambda: gate_shard.main(["plan"]))


PACKED = Repository(
    {"test:a": {"run": "x"}},
    own=True,
    counts={"test": {"test:a": 3}},
    platforms=[X64, ARM],
    crate=True,
    properties=set(PROPERTY),
)
MARKED = Repository(
    {"test:b": {"run": "x"}},
    own=True,
    counts={"test": {"test:b": 2}},
    platforms=[X64, ARM],
    crate=True,
    properties=set(),
    marked=frozenset({"test:a"}),
)


@given(REPOSITORY)
@example(PACKED)
@example(MARKED)
def test_a_plan_runs_every_task_whole_on_every_platform(tree: Repository) -> None:
    """Each task's shards 1 to n where its leg runs, and no other row."""
    done, said = planned(tree)
    if tree.refused():
        assert (done.status, said) == (1, {})
        return
    assert (done.status, done.out, done.err) == (0, "", "")
    shares = tree.shares("test")
    want: dict[tuple[object, ...], object] = {
        ("lint", "ci:lint", X64): tree.counts.get("lint", COSTS.lint_shards),
        **{
            ("properties", task, X64): n
            for task, n in tree.shares("properties").items()
        },
        **{("test", task, at): n for task, n in shares.items() for at in tree.where},
    }
    if tree.crate:
        want |= {("lint", gate_shard.CLIPPY, at): 1 for at in tree.where if at != X64}
    got: dict[tuple[object, ...], list[object]] = {}
    for row in rows_of(said["rows"]):
        key = (row["leg"], row["task"], row["platform"])
        got.setdefault(key, []).append(row["shard"])
    assert got == {key: [*range(1, int(str(n)) + 1)] for key, n in want.items()}
    assert said["test-split"] == json.dumps("ci:test" not in shares)


@given(REPOSITORY.filter(lambda tree: not tree.refused()))
@example(PACKED)
@example(MARKED)
def test_a_plans_rows_are_in_one_matrix_each(tree: Repository) -> None:
    """A packed task's in its platform's call, with one build; the rest in `legs`."""
    _, said = planned(tree)
    calls = rows_of(said["platforms"])
    shards = [row for call in calls for row in rows_of(call["shards"])]
    builds = [row for call in calls for row in rows_of(call["builds"])]
    legs = rows_of(said["legs"])
    assert sorted(map(str, [*legs, *shards])) == sorted(map(str, rows_of(said["rows"])))
    packed = {
        task
        for task, n in tree.shares("test").items()
        if task in tree.marked or (tree.crate and n > 1)
    }
    assert {(row["task"], row["platform"]) for row in shards} == {
        (task, at) for task in packed for at in tree.where
    }
    # One build a platform, by its first packed task, and its caches' name.
    assert sorted((str(row["task"]), str(row["platform"])) for row in builds) == sorted(
        (min(packed), at) for at in tree.where if packed
    )
    shared = {(row["platform"], row["slot"], row["archive"]) for row in builds}
    assert {(r["platform"], r["slot"], r["archive"]) for r in shards} == shared
    # Each that compiles keeps its own caches, and mise is held to once a leg.
    compiling = [*legs, *builds]
    slots = collections.Counter((row["platform"], row["slot"]) for row in compiling)
    first = collections.Counter(
        (row["leg"], row["platform"]) for row in compiling if row["first"]
    )
    labels = collections.Counter(row["label"] for row in [*compiling, *shards])
    assert {*slots.values(), *first.values(), *labels.values()} == {1}


# C: one workflow's counts by language.
@given(
    leg=st.sampled_from(["mutants", "deep-tests"]),
    event=st.sampled_from(["pull_request", "push", ""]),
    counts=st.fixed_dictionaries({}, optional={"mutants": TABLES["mutants"]}),
    needs=st.integers(0, CEILING),
)
def test_a_language_takes_the_runners_its_count_and_change_give(
    *, leg: str, event: str, counts: Table, needs: int
) -> None:
    """The canon's count or the repository's, cut to a pull request's need."""
    env = {gate_shard.COUNTS: prop_toml.written(counts), "GITHUB_EVENT_NAME": event}

    def runners(base: str, count: int) -> int:
        assert base == "the base"
        return min(count, needs)

    with (
        standing({}, {}, not_asked, **env),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(queue_head, "base", lambda: "the base")
        patched.setattr(
            gate_shard, "RUNNERS", dict.fromkeys(gate_shard.RUNNERS, runners)
        )
        done, said = step(lambda: gate_shard.main(["plan", leg]))
    if not all(starmap(is_table, counts.items())):
        assert (done.status, said) == (1, {})
        return
    want = COSTS.languages[leg] | decoded.as_object(counts.get(leg, {}), leg)
    if leg == "mutants" and event == "pull_request":
        want = {name: min(int(str(n)), needs) for name, n in want.items()}
    outputs = {"test-slot": "test"} if leg == "mutants" else {}
    for name, n in want.items():
        outputs[f"{name}-shards"] = json.dumps([*range(1, int(str(n)) + 1)])
        outputs[f"{name}-of"] = f"{n}"
    assert (done.status, said) == (0, outputs)


# C, J: the lint shards' two starts.
OWN = st.dictionaries(
    st.sampled_from(["lint:own", "lint:web", "fix:own", "audit:own"]),
    st.fixed_dictionaries({"run": st.just("x")}, optional={"mise_env": st.just("go")}),
)


def mise(
    tasks: Tasks, statuses: list[int], current: bytes = b"{}"
) -> Callable[[Call], Answer]:
    """Answer as a mise that lists these tasks, its runs ending in turn.

    Returns:
        The answers.

    """
    ends_ = iter(statuses)

    def answer(call: Call) -> Answer:
        match call.argv[1:3]:
            case ["tasks", "ls"]:
                named = [
                    {"source": "s", **task, "name": n} for n, task in tasks.items()
                ]
                return Answer(out=json.dumps(named).encode())
            case ["ls", "--current"]:
                return Answer(out=current)
            case ["env", "--json"]:
                return Answer(out=b'{"MARK": "rust", "N": 1}')
            case _:
                assert call.argv[1] == "run"
                return Answer(next(ends_, 0))

    return answer


def started(tools: Tools) -> list[tuple[list[str], str | None]]:
    """Read each `mise run`: the tasks it was given, and the shard it is.

    Returns:
        One pair a run, a flag kept with its task.

    """
    found: list[tuple[list[str], str | None]] = []
    for call in tools.calls:
        if call.argv[:2] == ["mise", "run"]:
            line = call.argv[2:]
            if line[:1] == ["--report-file"]:
                line = line[2:]
            tasks = " ".join(line).split(" ::: ")
            found.append((tasks, call.env.get(shard.VARIABLE)))
    return found


@given(
    own=OWN,
    n=st.integers(1, 4),
    recorded=st.booleans(),
    times=st.dictionaries(st.sampled_from([*BELT]), st.floats(0, 9)),
)
def test_the_lint_shards_start_every_lint_once(
    *, own: Tasks, n: int, recorded: bool, times: dict[str, float]
) -> None:
    """Over both starts of every shard, and in the start its tools ask for."""
    lints = {name for name in [*own, *BELT] if name.startswith("lint:")}
    kept = {"times.json": json.dumps({shard_times.LINTS: times})}
    env = {shard.TIMES: "times.json", "PATH": "/bin"}
    if recorded:
        env[shard.REPORTS] = "reports"

    def begun(mode: str) -> list[str]:
        """Run one of the two starts on every shard.

        Returns:
            Each lint started, in order.

        """
        argv = ["run", "lint", "ci:lint"] if mode == "run" else [mode]
        last = ["false"] if mode == "run" else []
        found: list[str] = []
        for k in range(1, n + 1):
            before = len(started(tools))
            assert gate_shard.main([*argv, f"{k}", f"{n}", *last]) == 0
            hand = [task for tasks, _ in started(tools)[before:] for task in tasks]
            # The lint that asks mise is started when the others have ended.
            assert gate_shard.LAST not in hand[:-1]
            found += hand
        return found

    with standing({"tasks": own}, kept, mise(BELT | own, []), **env) as tools:
        belts, rest = begun("belt-lints"), begun("run")
        assert any("--report-file" in call.argv for call in tools.calls) is recorded
    assert sorted([*belts, *rest]) == sorted(lints)
    assert set(belts) == (lints & BELT.keys()) - TOOLCHAIN


@given(OWN, st.integers(1, 4))
def test_the_deal_prints_every_lint_and_each_shards_caches(own: Tasks, n: int) -> None:
    """One hand a shard; a cache for each language that builds, and the tools."""
    lints = {name for name in [*own, *BELT] if name.startswith("lint:")}
    with standing({"tasks": own}, {}, not_asked):
        dealt = ended("deal", lambda: gate_shard.main(["deal", f"{n}"]))
        slots = [
            step(functools.partial(gate_shard.main, ["deal", f"{n}", f"{k}"]))
            for k in range(1, n + 1)
        ]
    hands = [line.partition(": ")[2].split() for line in dealt.out.splitlines()]
    assert len(hands) == n
    assert sorted(lint for hand in hands for lint in hand) == sorted(lints)
    for done, said in slots:
        assert (done.status, [*said]) == (0, ["go", "rust", "tools"])


@given(
    listed_=st.dictionaries(
        st.sampled_from(["test", *SUITES, "build"]), st.just({"run": "x"})
    ),
    task=st.sampled_from(["test", "test:a"]),
    at=st.sampled_from([(1, 1), (1, 2), (2, 2)]),
    first=st.booleans(),
    statuses=st.lists(st.integers(0, 3), min_size=2, max_size=2),
)
def test_a_rows_status_is_mises_and_a_first_row_holds_the_plan(
    *,
    listed_: Tasks,
    task: str,
    at: tuple[int, int],
    first: bool,
    statuses: list[int],
) -> None:
    """Its task under its shard's name; nothing where mise lists another tree."""
    tracked: Tasks = {
        "test": {"depends": ["test:a"], "run": "x"},
        "test:a": {"run": "x"},
        "build": {"run": "x"},
    }
    tasks = {**listed_, **({"test": tracked["test"]} if "test" in listed_ else {})}
    k, n = at
    argv = ["run", "test", task, f"{k}", f"{n}", json.dumps(first)]
    answers = mise(BELT | tasks, statuses)
    with standing({"tasks": tracked}, {}, answers, PATH="/bin") as tools:
        done = ended("gate", lambda: gate_shard.main(argv))
    runs = started(tools)
    if first and not {"test", "test:a"} <= tasks.keys():
        assert (done.status, runs) == (1, [])
        assert "the plan of the test leg has test" in done.err
        return
    others = [["build", "test:pgrx"] if "build" in tasks else ["test:pgrx"]]
    own = [f"--skip-deps {task}" if task == "test" else task]
    if not first:
        want = [own]
    elif task == "test":
        want = [own, *others]
    else:
        want = [[*own, *others[0]]]
    assert runs == [(tasks_, f"{k}/{n}") for tasks_ in want]
    red = [status for status in statuses[: len(want)] if status]
    assert done.status == (red[0] if red else 0)


@given(
    leg=st.sampled_from(["test", "properties", "lint"]),
    status=st.integers(0, 3),
)
def test_a_leg_of_one_row_is_its_own_task(leg: str, status: int) -> None:
    """`ci:<leg>` as a laptop runs it, under no shard's name; and clippy's row."""
    task = gate_shard.CLIPPY if leg == "lint" else f"ci:{leg}"
    argv = ["run", leg, task, "1", "1", "true"]
    with standing({}, {}, mise(BELT, [status]), PATH="/bin") as tools:
        assert ended("gate", lambda: gate_shard.main(argv)).status == status
    assert started(tools) == [([task], None)]


def is_environment(document: object) -> bool:
    """Say whether a document is an environment a process can be given.

    Returns:
        True for an object whose every text is a variable's.

    """
    return decoded.is_object(document) and all(
        name and "=" not in name and "\0" not in f"{name}{value}"
        for name, value in document.items()
        if isinstance(value, str)
    )


GIVEN = {"MARK": "rust", "N": 1}
VARIABLE = st.sampled_from(["", "=", "\0", "a"])


@given(
    held=st.sets(st.sampled_from(["Cargo.toml", ".coverage-floor", "run"])),
    status=st.integers(0, 2),
    document=st.just(GIVEN)
    | st.dictionaries(VARIABLE, VARIABLE).map(lambda odd: {**GIVEN, **odd})
    | JSON
    | st.just(b"mise\xff"),
    export=st.integers(0, 2),
    platform=st.sampled_from(["linux-x64", "linux-x64", "windows-x64"]),
)
@example(
    held={"Cargo.toml", ".coverage-floor", "run"},
    status=0,
    document=GIVEN,
    export=2,
    platform="linux-x64",
)
def test_a_measured_rust_row_exports_in_the_rust_environment(
    *, held: set[str], status: int, document: object, export: int, platform: str
) -> None:
    """On Linux x64, with a crate, a floor and a run to keep it in; else nothing."""
    seen: list[tuple[list[str], str | None, str | None]] = []

    def measured(argv: list[str]) -> int:
        seen.append((argv, os.environ.get("MARK"), os.environ.get("MISE_ENV")))
        return export

    def answers(call: Call) -> Answer:
        assert call.argv == ["mise", "env", "--json"]
        assert call.env["MISE_ENV"] == "rust"
        said = document if isinstance(document, bytes) else None
        return Answer(status, said or json.dumps(document).encode())

    files = dict.fromkeys(held - {"run"}, "")
    env = {
        "ORG_COVERAGE_RUN": "run" if "run" in held else "",
        "ORG_GATE_PLATFORM": platform,
    }
    with standing({}, files, answers, **env), pytest.MonkeyPatch.context() as patched:
        patched.delenv("MARK", raising=False)
        patched.setattr(coverage_measure, "main", measured)
        got = outcome(lambda: gate_shard.rust_export("test:a"))
        assert "MARK" not in os.environ
    if len(held) < 3 or platform != "linux-x64":
        assert (got, seen) == (0, [])
    elif status:
        assert (got, seen) == (status, [])
    elif not is_environment(document):
        assert isinstance(got, findings.RefusedError)
        assert str(got).startswith("`mise env --json` printed no environment: ")
        assert seen == []
    else:
        mark = decoded.as_object(document, "the environment").get("MARK")
        want = mark if isinstance(mark, str) else None
        assert (got, seen) == (export, [(["test:a", "rust-export"], want, "rust")])


@given(first=st.booleans(), k=st.integers(1, 2), status=st.integers(0, 3))
def test_a_properties_row_is_its_task_alone(
    *, first: bool, k: int, status: int
) -> None:
    """Under its shard's name, with nothing of the test leg's beside it."""
    task = "test:python-properties"
    argv = ["run", "properties", task, f"{k}", "2", json.dumps(first)]
    answers = mise(BELT, [status])
    with standing({}, PROPERTY[task], answers, PATH="/bin") as tools:
        assert ended("gate", lambda: gate_shard.main(argv)).status == status
    assert started(tools) == [([task], f"{k}/2")]


# J: the tools mise lists.
@given(
    st.dictionaries(
        st.sampled_from(["conda:a", "conda:b", "aqua:c"]),
        st.lists(st.sampled_from(["here", "bare", "gone"]), max_size=2),
    )
)
def test_a_conda_tools_programs_are_found_or_may_yet_come(
    installs: dict[str, list[str]],
) -> None:
    """Its `Library/bin`, but where the tool is there and has none."""
    with tempfile.TemporaryDirectory() as scratch:
        (Path(scratch) / "here" / "Library" / "bin").mkdir(parents=True)
        (Path(scratch) / "bare").mkdir()
        listing = {
            tool: [{"install_path": f"{scratch}/{home}"} for home in homes]
            for tool, homes in installs.items()
        }
        with standing({}, {}, mise({}, [], json.dumps(listing).encode())):
            path = gate_shard.started_in({"PATH": "/bin"})["PATH"]
        want = [
            f"{scratch}/{home}/Library/bin"
            for tool, homes in installs.items()
            for home in homes
            if tool.startswith("conda:") and home != "bare"
        ]
    assert path.split(os.pathsep) == [*want, "/bin"]


INSTALL = JSON | JSON.map(lambda held: {"install_path": held})


@given(
    st.binary(max_size=6)
    | (JSON | st.lists(INSTALL).map(lambda held: {"conda:a": held})).map(
        lambda value: json.dumps(value).encode()
    )
)
def test_any_listing_of_tools_is_read_or_refused(listing: bytes) -> None:
    """What mise prints: its directories, or a refusal that names the command."""
    with standing({}, {}, mise({}, [], listing)):
        got = outcome(lambda: gate_shard.conda_programs({"PATH": "/bin"}))
    if isinstance(got, findings.RefusedError):
        assert str(got).startswith("`mise ls --current --json` printed no")


# J: the union of the rows the plan laid out.
LAID = {"leg": "test", "platform": X64, "task": "test:a", "of": 1}
ROW = st.fixed_dictionaries({
    "leg": st.sampled_from(["lint", "test"]),
    "platform": st.sampled_from([X64, ARM]),
    "task": st.sampled_from(["test:a", "test:b"]),
    "of": st.integers(1, 2),
})


@given(
    rows=st.lists(ROW, max_size=3, unique_by=operator.itemgetter("platform", "task")),
    runner=st.sampled_from(["pytest", "vitest", "typescript-properties"]),
    lost=st.sampled_from(["", "a report", "its times"]),
)
def test_a_union_is_whole_where_every_platform_is(
    *, rows: list[dict[str, str | int]], runner: str, lost: str
) -> None:
    """Every shard of every platform reported, and left its times where owed."""
    owed: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        # A lint row runs no units, so it reports none.
        for row in [row for row in rows if row["leg"] == "test"]:
            where = Path(scratch, str(row["platform"]))
            where.mkdir(exist_ok=True)
            n = int(row["of"])
            for k in range(1, n + 1):
                stem = where / f"{shard.slug(str(row['task']))}.{k}-of-{n}.x.1"
                units = [f"u{i}" for i in range(1, n + 1)]
                body = {"task": row["task"], "runner": runner, "scope": "", "shard": k}
                held = {**body, "of": n, "population": units, "ran": [f"u{k}"]}
                missing = lost if row is rows[0] and k == 1 else ""
                if missing:
                    owed.append(missing)
                if missing != "a report":
                    Path(f"{stem}{shard.RAN}").write_text(json.dumps(held))
                if missing != "its times" and runner in shard_times.FORMATS:
                    Path(f"{stem}{shard_times.FORMATS[runner][0]}").write_text("{}")
        with pytest.MonkeyPatch.context() as env:
            env.setenv(gate_shard.ROWS, json.dumps({"include": rows}))
            done = ended("union", lambda: gate_shard.main(["union", scratch]))
    lone = rows[0]["of"] == 1 if rows else True
    red = [
        each
        for each in owed
        if (each == "a report" and not lone)
        or (each == "its times" and runner in shard_times.FORMATS)
    ]
    assert done.status == (1 if red else 0), done.err


@given(
    st.text(max_size=6)
    | JSON.map(json.dumps)
    | st.lists(ROW | st.just({**LAID, "of": 0}) | JSON).map(
        lambda rows: json.dumps({"include": rows})
    )
)
@example("")
@example('{"include": [{}]}')
def test_any_rows_are_read_or_refused_by_the_variable(handed: str) -> None:
    """What the plan job handed on: each platform's counts, or a refusal."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv(gate_shard.ROWS, handed.replace("\0", ""))
        got = outcome(gate_shard.planned)
    if isinstance(got, findings.RefusedError):
        assert got.subject == (gate_shard.ROWS if handed.replace("\0", "") else "")
        return
    assert isinstance(got, dict)
    assert all(n > 0 for counts in got.values() for n in counts.values())


REPORT = st.fixed_dictionaries({
    "task": st.just("t") | JSON,
    "runner": st.sampled_from(["pytest", "other"]) | JSON,
    "shard": st.integers(1, 2) | JSON,
    "of": st.just(2) | JSON,
    "ran": st.lists(st.text(max_size=2)) | JSON,
})


@given(report=REPORT | JSON, timed=st.booleans())
def test_a_shard_owes_its_times_or_its_report_is_refused(
    *, report: object, timed: bool
) -> None:
    """One line where it ran units and left none; the decoder's refusal else."""
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch, f"x{shard.RAN}").write_text(json.dumps(report))
        if timed:
            Path(scratch, "x.pytest.xml").touch()
        got = outcome(lambda: gate_shard.untimed(Path(scratch)))
    if isinstance(got, findings.RefusedError):
        return
    held = decoded.as_object(report, "report")
    owes = held["runner"] == "pytest" and bool(held["ran"]) and not timed
    assert len(got) == owes


# R: a command line.
def exits(argv: list[str]) -> int:
    """Run a command line, argparse's own exit read as its status.

    Returns:
        The status.

    """
    try:
        return gate_shard.main(argv)
    except SystemExit as gone:
        return int(str(gone.code))


NUMBER = st.sampled_from(["1", "2", "3", "0", "x", ""])
LINE = st.one_of(
    st.tuples(st.just("plan"), st.sampled_from(["mutants", "deep-tests", "lint"])),
    st.tuples(st.sampled_from(["plan", "deal", "union", "run", ""])),
    st.tuples(st.sampled_from(["deal", "belt-lints"]), NUMBER, NUMBER),
    st.tuples(
        st.just("build"),
        st.sampled_from(["test:a", ""]),
        st.sampled_from(["true", "false", "1"]),
    ),
    st.tuples(
        st.just("run"),
        st.sampled_from(["lint", "test", "build"]),
        st.sampled_from(["ci:lint", "test:a", gate_shard.CLIPPY, ""]),
        NUMBER,
        NUMBER,
        st.sampled_from(["true", "false", "1"]),
    ),
)


def is_shard(k: str, n: str) -> bool:
    """Say whether two words name a shard.

    Returns:
        True for whole numbers with 1 <= k <= n.

    """
    return k.isdecimal() and n.isdecimal() and 1 <= int(k) <= int(n)


def is_line(line: tuple[str, ...]) -> bool:
    """Say whether a command line is one of the command's.

    Returns:
        True where argparse and the command take it.

    """
    match line:
        case ("plan",) | ("plan", "mutants" | "deep-tests"):
            return True
        case ("deal", n, k) | ("belt-lints", k, n):
            return is_shard(k, n)
        case ("build", task, "true" | "false"):
            return bool(task)
        case ("run", "test", task, k, n, "true" | "false"):
            return bool(task) and is_shard(k, n)
        case ("run", "lint", task, k, n, "true" | "false"):
            alone = (task, n) == (gate_shard.CLIPPY, "1")
            return (task == "ci:lint" or alone) and is_shard(k, n)
        case _:
            return False


@given(line=LINE, installed=st.booleans())
def test_a_command_line_is_run_or_a_usage_error(
    *, line: tuple[str, ...], installed: bool
) -> None:
    """Exit 2 with nothing started; and a row with no mise says that alone."""
    with (
        standing({}, {}, mise(BELT, []), PATH="/bin") as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", lambda _: "mise" if installed else None)
        done, said = step(lambda: exits([*line]))
    began = [call for call in tools.calls if call.program != "git"]
    if not is_line(line):
        assert (done.status, began, said) == (support.USAGE, [], {})
    elif line[0] != "plan" and not installed:
        assert (done.status, began) == (1, [])
        assert done.err == "gate: mise is not on PATH\n"
    else:
        assert done.status in {0, 1}
