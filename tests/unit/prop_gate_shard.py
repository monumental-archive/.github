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
import json
import os
import shutil
import tempfile
from contextlib import chdir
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
    mise_config,
    queue_head,
    shard,
    shard_times,
)
from tests.support import prop_toml
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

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


def ends[T](call: Callable[[], T]) -> T | findings.RefusedError | list[str]:
    """Make a call that may refuse, once or with a group.

    Returns:
        What it returns, its refusal, or each refusal's words.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return refused
    except ExceptionGroup as group:
        kinds = {type(each) for each in group.exceptions}
        assert kinds == {findings.RefusedError}
        return [str(each) for each in group.exceptions]


# J: the canon's table.
COUNT = st.integers(-1, 300)
SHARDS: dict[str, st.SearchStrategy[object]] = {
    "platforms": st.lists(st.sampled_from([X64, ARM])),
    "images": st.just({X64: "a", ARM: "b"}),
    "lint": COUNT,
    "ceiling": COUNT,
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
        prop_toml.VALUE,
    )
)
def test_the_canons_table_is_read_or_refused(table: Table) -> None:
    """Every count from 1 to the ceiling, and that within GitHub's limit."""
    source = prop_toml.written({"shards": table}).encode()
    got = ends(lambda: support.from_file(gate_shard.load, source))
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
    got = ends(lambda: gate_shard.read_counts(prop_toml.written(table), CEILING))
    if all(is_table(key, value) for key, value in table.items()):
        legs = {key: table[key] for key in gate_shard.STARTS if key in table}
        languages = {key: table[key] for key in gate_shard.LANGUAGES if key in table}
        assert got == gate_shard.Counts(table.get("lint"), legs, languages)
        return
    assert isinstance(got, list)
    assert all(line.startswith("GATE_SHARDS: ") for line in got)
    bad = [key for key, value in table.items() if not is_table(key, value)]
    assert len(got) >= len(bad)


@given(st.text(max_size=12))
def test_any_text_is_counts_or_a_refusal_of_the_variable(text: str) -> None:
    """Typed by hand: read, or refused by the variable's name."""
    got = ends(lambda: gate_shard.read_counts(text, CEILING))
    if isinstance(got, findings.RefusedError):
        assert got.subject == gate_shard.VARIABLE


# C: the task graph.
PART = st.text("ab.*", max_size=3)


@given(st.lists(PART, min_size=1, max_size=3), st.lists(PART, min_size=1, max_size=3))
def test_a_pattern_matches_group_by_group(pattern: list[str], name: list[str]) -> None:
    """`*` is any text within one `:` group, and every other sign itself."""
    want = len(pattern) == len(name) and all(map(fnmatch.fnmatchcase, name, pattern))
    found = gate_shard.glob(":".join(pattern)).fullmatch(":".join(name))
    assert (found is not None) is want


TASK = st.sampled_from(["test", "test:a", "test:b", "test:c", "gone"])
WANT = TASK | st.just("test:*")


def spelled(name: str, optional: bool | None, words: str) -> object:  # ruff: ignore
    """Spell a dependency as a config may.

    Returns:
        A name with its arguments, or a table where `optional` is said.

    """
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
    graph: dict[str, tuple[list[tuple[str, bool | None, str]], bool, bool]],
) -> None:
    """Before it or after it, by name or pattern, and each gap a line."""
    tasks: dict[str, Task] = {}
    for name, (wants, after, single) in graph.items():
        said = [spelled(*want) for want in wants]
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
    """mise judges a config's shapes; here one that is none names no task."""
    assert all(" " not in name.strip() for name, _ in gate_shard.depends(task))


# C: a whole tree, its files listed by git's answer.
def listed(files: list[str], specs: list[str]) -> list[str]:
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
        Its listing, or git's 1 for the one path it does not track.

    """
    assert "ls-files" in call.argv
    specs = call.argv[call.argv.index("--") + 1 :]
    found = listed(files, specs)
    if "--error-unmatch" in call.argv:
        return Answer(0 if found else 1)
    return Answer(out=b"".join(name.encode() + b"\0" for name in found))


PROPERTIES = {
    "ci:properties": {
        "depends": ["test:python-properties", "test:typescript-properties"],
        "run": "echo",
    },
    "test:python-properties": {"file": "p"},
    "test:typescript-properties": {"file": "t"},
}
# The belt's lints: some of its own tools, some of the repository's toolchain.
BELT: dict[str, Task] = {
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


SUITES = ["test:a", "test:b", "test:c"]
SUITE = st.fixed_dictionaries(
    {}, optional={"run": st.just("x"), "mise_env": st.just("rust")}
)
LIKELY = st.integers(1, 4)
COUNTS = st.fixed_dictionaries(
    {},
    optional={
        "lint": LIKELY | NAMED,
        "test": st.dictionaries(st.sampled_from(["test", *SUITES]), LIKELY, max_size=2),
    },
)
PLATFORMS = st.none() | st.lists(st.sampled_from([X64, ARM, "amiga"]), max_size=2)


def rows_of(text: str) -> list[Table]:
    """Read a printed matrix's rows.

    Returns:
        The rows.

    """
    document = decoded.as_object(decoded.load_json(text.encode()), "a matrix")
    return [
        decoded.as_object(row, "a row")
        for row in decoded.as_array(document["include"], "include")
    ]


@given(
    suites=st.dictionaries(st.sampled_from(SUITES), SUITE),
    own=st.booleans(),
    counts=COUNTS,
    platforms=PLATFORMS,
    beside=st.sets(st.sampled_from(["Cargo.toml", "prop_x.py"])),
)
@example(
    suites={"test:a": {"run": "x"}},
    own=True,
    counts={"test": {"test:a": 3}},
    platforms=[X64, ARM],
    beside={"Cargo.toml"},
)
def test_a_plan_runs_every_task_whole_on_every_platform(
    *,
    suites: dict[str, Table],
    own: bool,
    counts: Table,
    platforms: list[str] | None,
    beside: set[str],
) -> None:
    """Each task's shards 1 to n where its leg runs, in one matrix each."""
    test: Table = {"depends": [*suites], **({"run": "x"} if own else {})}
    files = dict.fromkeys(beside, "")
    if platforms is not None:
        files[gate_shard.FILE] = prop_toml.written({"platforms": platforms})
    text = prop_toml.written(counts)
    config: Table = {"tasks": {"test": test, **suites}}
    with standing(config, files, not_asked, **{gate_shard.COUNTS: text}):
        done = ended("plan", lambda: gate_shard.main(["plan"]))
    running = [n for n, t in [("test", test), *suites.items()] if "run" in t]
    named = decoded.as_object(counts.get("test", {}), "test")
    refused = (
        not is_count(counts.get("lint", 1))
        or not set(named) <= set(running)
        or platforms == []
        or (platforms is not None and "amiga" in platforms)
        or (platforms is not None and len(set(platforms)) < len(platforms))
    )
    if refused:
        assert (done.status, done.out) == (1, "")
        return
    assert (done.status, done.err) == (0, "")
    said = dict(line.split("=", 1) for line in done.out.splitlines())
    where = platforms or [X64]
    share = {task: named.get(task, 1) for task in running}
    if not share or (len(where) == 1 and [*share.values()] == [1]):
        share = {"ci:test": 1}
    want: dict[tuple[object, ...], object] = {
        ("lint", "ci:lint", X64): counts.get("lint", COSTS.lint_shards),
        # One property task applies at most, so its leg is one row.
        ("properties", "ci:properties", X64): 1,
        **{("test", task, at): n for task, n in share.items() for at in where},
    }
    crate = "Cargo.toml" in beside
    if crate:
        want |= {("lint", gate_shard.CLIPPY, at): 1 for at in where if at != X64}
    rows = rows_of(said["rows"])
    got: dict[tuple[object, ...], list[Table]] = {}
    for row in rows:
        got.setdefault((row["leg"], row["task"], row["platform"]), []).append(row)
    assert {key: [row["shard"] for row in held] for key, held in got.items()} == {
        key: [*range(1, int(str(n)) + 1)] for key, n in want.items()
    }
    # The jobs' own matrices hold those rows once each, and a build a packed task.
    calls = rows_of(said["platforms"])
    shards = [row for call in calls for row in rows_of(str(call["shards"]))]
    built = [row for call in calls for row in rows_of(str(call["builds"]))]
    legs = rows_of(said["legs"])
    assert sorted(map(str, [*legs, *shards])) == sorted(map(str, rows))
    assert {(row["task"], row["platform"]) for row in built} == {
        (task, at) for task, n in share.items() for at in where if crate and n > 1
    }
    # Each that compiles keeps its own caches, and mise is held to once a leg.
    slots = [(row["platform"], row["slot"]) for row in [*legs, *built]]
    assert len(set(slots)) == len(slots)
    first = collections.Counter(
        (row["leg"], row["platform"]) for row in [*legs, *built] if row["first"]
    )
    assert set(first.values()) == {1}
    labels = [row["label"] for row in [*rows, *built]]
    assert len(set(labels)) == len(labels)
    assert said["test-split"] == json.dumps("ci:test" not in share)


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
        done = ended("plan", lambda: gate_shard.main(["plan", leg]))
    if not all(is_table(key, value) for key, value in counts.items()):
        assert (done.status, done.out) == (1, "")
        return
    want = COSTS.languages[leg] | decoded.as_object(counts.get(leg, {}), leg)
    if leg == "mutants" and event == "pull_request":
        want = {name: min(int(str(n)), needs) for name, n in want.items()}
    lines = [
        line
        for name, n in want.items()
        for line in (
            f"{name}-shards={json.dumps([*range(1, int(str(n)) + 1)])}",
            f"{name}-of={n}",
        )
    ]
    slot = ["test-slot=test"] if leg == "mutants" else []
    assert (done.status, done.out.splitlines()) == (0, [*lines, *slot])


# C, J: the lint shards' two starts.
OWN = st.dictionaries(
    st.sampled_from(["lint:own", "lint:web", "fix:own", "audit:own"]),
    st.fixed_dictionaries({"run": st.just("x")}, optional={"mise_env": st.just("go")}),
)


def mise(
    tasks: dict[str, Task], statuses: list[int], current: bytes = b"{}"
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
            words = call.argv[2:]
            if words[:1] == ["--report-file"]:
                words = words[2:]
            tasks = " ".join(words).split(" ::: ")
            found.append((tasks, call.env.get(shard.VARIABLE)))
    return found


@given(
    OWN,
    st.integers(1, 4),
    st.booleans(),
    st.dictionaries(st.sampled_from([*BELT]), st.floats(0, 9)),
)
def test_the_lint_shards_start_every_lint_once(
    own: dict[str, Task],
    n: int,
    recorded: bool,
    times: dict[str, float],  # ruff: ignore
) -> None:
    """Over both starts of every shard, and in the start its tools ask for."""
    lints = {name for name in [*own, *BELT] if name.startswith("lint:")}
    config: Table = {"tasks": own}
    begun: dict[str, list[str]] = {"belt-lints": [], "run": []}
    kept = {"times.json": json.dumps({shard_times.LINTS: times})}
    env = {shard.TIMES: "times.json", "PATH": "/bin"}
    if recorded:
        env[shard.REPORTS] = "reports"
    dealt: list[str] = []
    slots: list[str] = []
    with standing(config, kept, mise(BELT | own, []), **env) as tools:
        for k in range(1, n + 1):
            for mode, argv in (
                ("belt-lints", ["belt-lints", f"{k}", f"{n}"]),
                ("run", ["run", "lint", "ci:lint", f"{k}", f"{n}", "false"]),
            ):
                before = len(started(tools))
                assert gate_shard.main(argv) == 0
                runs = [task for tasks, _ in started(tools)[before:] for task in tasks]
                begun[mode] += runs
                if mode == "belt-lints" and gate_shard.LAST in runs:
                    assert runs[-1] == gate_shard.LAST
            slots += gate_shard.cache_slots(k, n)
        reported = [call for call in tools.calls if "--report-file" in call.argv]
        assert bool(reported) is recorded
        done = ended("deal", lambda: gate_shard.main(["deal", f"{n}"]))
        named = ended("deal", lambda: gate_shard.main(["deal", f"{n}", "1"]))
    assert sorted([*begun["belt-lints"], *begun["run"]]) == sorted(lints)
    assert set(begun["belt-lints"]) == (lints & BELT.keys()) - TOOLCHAIN
    for line in done.out.splitlines():
        dealt += line.partition(": ")[2].split()
    assert sorted(dealt) == sorted(lints)
    assert named.out.splitlines() == slots[:3]
    assert [slot.partition("=")[0] for slot in slots] == ["go", "rust", "tools"] * n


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
    listed_: dict[str, Task],
    task: str,
    at: tuple[int, int],
    first: bool,
    statuses: list[int],
) -> None:
    """Its task under its shard's name; nothing where mise lists another tree."""
    tracked: dict[str, Task] = {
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
    assert runs == [(words, f"{k}/{n}") for words in want]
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


@given(
    held=st.sets(st.sampled_from(["Cargo.toml", ".coverage-floor", "run"])),
    env=st.integers(0, 2),
    answer=st.just(b'{"MARK": "rust", "N": 1}')
    | JSON.map(lambda v: json.dumps(v).encode()),
    export=st.integers(0, 2),
)
def test_a_measured_rust_row_exports_in_the_rust_environment(
    *, held: set[str], env: int, answer: bytes, export: int
) -> None:
    """Where there is a crate, a floor and a run to keep it in; else nothing."""
    seen: list[tuple[list[str], str | None, str | None]] = []

    def measured(argv: list[str]) -> int:
        seen.append((argv, os.environ.get("MARK"), os.environ.get("MISE_ENV")))
        return export

    def answers(call: Call) -> Answer:
        assert call.argv == ["mise", "env", "--json"]
        assert call.env["MISE_ENV"] == "rust"
        return Answer(env, answer)

    files = dict.fromkeys(held - {"run"}, "")
    given_ = {"ORG_COVERAGE_RUN": "run" if "run" in held else ""}
    document = decoded.load_json(answer)
    # An environment no process can be given is mise's never to print.
    variables = document if decoded.is_object(document) else {}
    if any("=" in k or "\0" in f"{k}{v}" or not k for k, v in variables.items()):
        return
    with (
        standing({}, files, answers, **given_),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.delenv("MARK", raising=False)
        patched.setattr(coverage_measure, "main", measured)
        got = ends(lambda: gate_shard.rust_export("test:a"))
        assert "MARK" not in os.environ
    if len(held) < 3:
        assert (got, seen) == (0, [])
    elif env:
        assert (got, seen) == (env, [])
    elif not decoded.is_object(document):
        assert isinstance(got, decoded.UndecodableError)
    else:
        mark = document.get("MARK")
        want = mark if isinstance(mark, str) else None
        assert (got, seen) == (export, [(["test:a", "rust-export"], want, "rust")])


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
        got = ends(lambda: gate_shard.conda_programs({"PATH": "/bin"}))
    if isinstance(got, findings.RefusedError):
        assert str(got).startswith("`mise ls --current --json` printed no listing")


# J: the union of the rows the plan laid out.
ROW = st.fixed_dictionaries({
    "leg": st.sampled_from(["lint", "test"]),
    "platform": st.sampled_from([X64, ARM]),
    "task": st.sampled_from(["test:a", "test:b"]),
    "of": st.integers(1, 2),
})


@given(
    rows=st.lists(
        ROW, max_size=3, unique_by=lambda row: (row["platform"], row["task"])
    ),
    runner=st.sampled_from(["pytest", "vitest", "typescript-properties"]),
    lost=st.sampled_from(["", "a report", "its times"]),
)
def test_a_union_is_whole_where_every_platform_is(
    *, rows: list[dict[str, str | int]], runner: str, lost: str
) -> None:
    """Every shard of every platform reported, and left its times where owed."""
    owed: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        for row in rows:
            where = Path(scratch, str(row["platform"]))
            where.mkdir(exist_ok=True)
            n = int(row["of"])
            for k in range(1, n + 1):
                stem = where / f"{shard.slug(str(row['task']))}.{k}-of-{n}.x.1"
                units = [f"u{i}" for i in range(1, n + 1)]
                body = {"task": row["task"], "runner": runner, "scope": "", "shard": k}
                held = {**body, "of": n, "population": units, "ran": [f"u{k}"]}
                missing = lost if row is rows[0] and k == 1 else ""
                if missing and row["leg"] == "test":
                    owed.append(missing)
                if missing != "a report":
                    Path(f"{stem}{shard.RAN}").write_text(json.dumps(held))
                if missing != "its times" and runner in shard_times.FORMATS:
                    Path(f"{stem}{shard_times.FORMATS[runner][0]}").write_text("{}")
        with pytest.MonkeyPatch.context() as env:
            env.setenv(gate_shard.ROWS, json.dumps({"include": rows}))
            done = ended("union", lambda: gate_shard.main(["union", scratch]))
    # A lint row reports no units, so what it left belongs to no task planned.
    foreign = {row["platform"] for row in rows if row["leg"] == "lint"} & {
        row["platform"] for row in rows if row["leg"] == "test"
    }
    if foreign:
        return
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
    | (JSON | st.lists(ROW | JSON).map(lambda r: {"include": r})).map(json.dumps)
)
@example("")
@example('{"include": [{}]}')
def test_any_rows_are_read_or_refused_by_the_variable(handed: str) -> None:
    """What the plan job handed on: each platform's counts, or a refusal."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv(gate_shard.ROWS, handed.replace("\0", ""))
        got = ends(gate_shard.planned)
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


@given(REPORT | JSON, st.booleans())
def test_a_shard_owes_its_times_or_its_report_is_refused(
    report: object,
    timed: bool,  # ruff: ignore
) -> None:
    """One line where it ran units and left none; the decoder's refusal else."""
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch, f"x{shard.RAN}").write_text(json.dumps(report))
        if timed:
            Path(scratch, "x.pytest.xml").touch()
        got = ends(lambda: gate_shard.untimed(Path(scratch)))
    if isinstance(got, findings.RefusedError):
        return
    held = decoded.as_object(report, "report")
    owes = held["runner"] == "pytest" and bool(held["ran"]) and not timed
    assert len(got) == owes


# R: a command line.
WORD = st.sampled_from([
    "plan",
    "union",
    "deal",
    "belt-lints",
    "run",
    "test",
    "0",
    "2",
    "9",
])


@given(st.lists(WORD | st.just(""), max_size=6))
def test_a_malformed_command_line_is_a_usage_error(argv: list[str]) -> None:
    """Exit 2 and the usage, with nothing started; a good one is no traceback."""
    env = {gate_shard.ROWS: '{"include": []}', "PATH": "/bin"}

    def usage() -> Ended:
        return ended("gate", lambda: gate_shard.main(argv))

    with standing({}, {}, mise(BELT, []), **env) as tools:
        try:
            done = usage()
        except SystemExit as gone:
            assert gone.code == support.USAGE
            assert tools.calls == []
            return
    assert done.status in {0, 1}
