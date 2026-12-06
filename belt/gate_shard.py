"""Plan the gate's rows from the repository's own split, and run one (#2160).

ci.yml's gate job is a matrix of rows, one runner each. The canon
supplies the means to split and shard a leg; the repository decides how
its own work is split and sharded (#2160, decided with the owner):

    belt gate-shard plan                         the gate's matrix, for GITHUB_OUTPUT
    belt gate-shard plan mutants|deep-tests      one count per language, likewise
    belt gate-shard run <leg> <task> <k> <n>     run this row
    belt gate-shard union <dir>                  every shard's share is its whole task
    belt gate-shard deal <n>                     print every lint shard's lints

SPLITTING IS THE REPOSITORY'S TASKS. The plan reads the task graph from
the tracked root mise configs, and the belt's own config beside this
file, with the belt's decoder, before any tool is installed. Every task
in `test`'s dependency closure that has a run gets a row of its own, and
so does `test`'s own run if it has one. A repository that wants its slow
suite on a runner of its own makes that suite a task of its own. The
properties leg is the closure of `ci:properties`, split the same way,
and a belt task there gets a row only where the tree tracks what it
runs (APPLIES): the rule repo-mutants.yml's adoption keeps, decided
from tracked files before any tool is installed. A leg of one row, or
of none, is today's `ci:<leg>`.

A row runs `mise run <task>`, its own depends included: a dependency
that is also a row of its own runs twice, and that is accepted (ruled
on #2160). `test`'s own run-line row runs the run line alone
(`--skip-deps`), because its depends are the other rows. A leg planned
as one row runs `ci:<leg>`, exactly as a laptop runs it; the first row
of a split test leg also runs `build` (where the tree has one) and
`test:pgrx`.

SHARD COUNTS ARE THE REPOSITORY'S CONTENT, in one tracked file it owns
at its root, `shards.toml` (FILE):

    lint = 4                          the lint leg's shards
    [test]
    "test:unit" = 4                   a test task's shards
    [properties]
    "test:python-properties" = 2      a properties task's shards
    [mutants]
    python = 48                       repo-mutants.yml, per language
    [deep-tests]
    python = 8                        repo-deep-tests.yml's properties

Anything the file does not name gets the canon's default from
mise/gate-shards.toml: one runner per task, and its lint and per-language
counts. A repository with no file plans as it does today. The file is
read by the plan only, never a workflow input. A count is an exact
integer from 1 to the canon's ceiling; anything else, an unknown key, a
task that does not exist, or a count above 1 on a task whose command has
no ADAPTER is red by name. Every row of a shard gets ORG_SHARD=k/n, the
one variable every adapter reads (belt/shard.py), and reports what it
ran; `union` holds the reports to each task's whole population.
`plan mutants|deep-tests` names each language's shards 1..n too, the
names the legs read through belt/shard.py (#2199).

The plan can fail a gate, never pass one: the first row of a split leg
re-reads the closure from mise itself and reds when it differs from the
one the plan read.

THE LINT DEAL is longest first: the costliest lint goes to the shard
with the least dealt, then the next. A lint's cost is its row in
mise/gate-shards.toml where its `when` names a tracked file, and the
table's default otherwise. Ties go by name, then by shard number: every
shard computes the whole deal from the same tree and gets the same
answer.

stdlib only.
"""

import argparse
import collections
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    arguments,
    coverage_measure,
    decoded,
    embedded_shell,
    findings,
    mise_tasks,
    shard,
    typescript_properties,
)
from belt.gate_tools import matches
from belt.tracked import has, tracked
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Callable

TABLE = MISE / "gate-shards.toml"
BELT = MISE / "config.toml"
# The repository's own counts, at its root (#2160).
FILE = "shards.toml"
LINTS = "lint:*"
LEGS = ("lint", "test", "properties")
# The root mise configs a repository's tasks are defined in.
CONFIGS = ("mise.toml", ".mise.toml", ".config/mise.toml", ".config/mise/config.toml")
# Where each split leg's closure starts, and whether the start's own run
# is part of the leg (`test`'s is the suite; `ci:properties`'s is an echo).
STARTS = {"test": ("test", True), "properties": ("ci:properties", False)}
# What each belt task the plan may leave out runs over (#2160, the
# owner's ruling): a tracked file whose NAME matches one of the patterns,
# outside vendor/, exactly the population the task's own guard lists
# (test:python-properties: `prop_*.py` at any depth; the TypeScript
# leg's own PROPERTY_FILES, `*.prop.test.{ts,tsx,mts,cts}`). The plan
# gives the task no row where the tree tracks none: it would skip clean
# there. tests/test_gate_shard.py holds the Python row to its task's
# guard.
APPLIES = {
    "test:python-properties": ("prop_*.py",),
    "test:typescript-properties": typescript_properties.PROPERTY_FILES,
}
# GitHub refuses a matrix of more than 256 jobs.
MATRIX_LIMIT = 256
# The languages each per-language count is for; a count above 1 needs
# the leg's shard support, ADAPTED below.
LANGUAGES = {
    "mutants": ("rust", "go", "python", "typescript"),
    "deep-tests": ("python", "typescript", "rust"),
}
ADAPTED = {
    "mutants": ("rust", "go", "python", "typescript"),
    "deep-tests": ("python",),
}


@dataclass(frozen=True)
class Costs:
    """mise/gate-shards.toml as decoded: the canon's defaults and costs."""

    lint_shards: int
    ceiling: int
    default: int
    rows: dict[str, tuple[int, tuple[str, ...] | None]]
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class Counts:
    """The repository's shards.toml as decoded; empty where it has none."""

    lint: int | None = None
    tasks: dict[str, dict[str, int]] = field(default_factory=dict)
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


class PlanError(ValueError):
    """The plan cannot be laid out; each line names one defect."""

    def __init__(self, lines: list[str]) -> None:
        """Keep the defects."""
        super().__init__("\n".join(lines))
        self.lines = lines


def load(path: Path = TABLE) -> Costs:
    """Read the cost table.

    Returns:
        Its shard defaults, ceiling, default cost and rows.

    Raises:
        ValueError: a field is missing, or not the type it must be.

    """
    doc = decoded.load_toml(path.read_bytes())
    shards = decoded.as_object(doc.get("shards"), "shards")
    lint_shards = decoded.as_int(shards.get("lint"), "shards.lint")
    ceiling = decoded.as_int(shards.get("ceiling"), "shards.ceiling")
    languages: dict[str, dict[str, int]] = {}
    for leg, names in LANGUAGES.items():
        table = decoded.as_object(shards.get(leg), f"shards.{leg}")
        languages[leg] = {
            n: decoded.as_int(table.get(n), f"shards.{leg}.{n}") for n in names
        }
        if set(table) - set(names):
            msg = f"shards.{leg}: unknown {sorted(set(table) - set(names))}"
            raise ValueError(msg)
    lint = decoded.as_object(doc.get("lint"), "lint")
    default = decoded.as_int(lint.get("default"), "lint.default")
    rows: dict[str, tuple[int, tuple[str, ...] | None]] = {}
    for name, value in decoded.as_object(lint.get("cost", {}), "lint.cost").items():
        row = decoded.as_object(value, f"lint.cost.{name}")
        seconds = decoded.as_int(row.get("seconds"), f"lint.cost.{name}.seconds")
        when: tuple[str, ...] | None = None
        if "when" in row:
            raw = row["when"]
            if not decoded.is_strings(raw) or not raw:
                msg = f"lint.cost.{name}.when: a non-empty list of pathspecs"
                raise ValueError(msg)
            when = tuple(raw)
        rows[name] = (seconds, when)
    counts = [lint_shards, *(n for t in languages.values() for n in t.values())]
    if min(counts) < 1 or max(counts) > ceiling or ceiling > MATRIX_LIMIT:
        msg = (
            "shards: every count from 1 to the ceiling, and the ceiling at"
            f" most {MATRIX_LIMIT}"
        )
        raise ValueError(msg)
    return Costs(lint_shards, ceiling, default, rows, languages)


def count(value: object, where: str, ceiling: int, red: list[str]) -> int | None:
    """Read one count of the repository's file.

    Returns:
        The count, or None after naming why it is not one.

    """
    if isinstance(value, bool) or not isinstance(value, int):
        red.append(f"{FILE}: {where} = {value!r} is not a whole number of shards")
        return None
    if not 1 <= value <= ceiling:
        red.append(
            f"{FILE}: {where} = {value} is not from 1 to the canon's ceiling, {ceiling}"
        )
        return None
    return value


def table_of(key: str, value: object, ceiling: int, red: list[str]) -> dict[str, int]:
    """Read one table of the repository's file: a count per task or language.

    Returns:
        Each name's count; a defect is named in `red` and left out.

    """
    if not decoded.is_object(value):
        red.append(f"{FILE}: [{key}] is not a table of counts")
        return {}
    out: dict[str, int] = {}
    for name, raw in value.items():
        if key in LANGUAGES and name not in LANGUAGES[key]:
            known = ", ".join(LANGUAGES[key])
            red.append(f"{FILE}: [{key}] {name}: not a language ({known})")
            continue
        got = count(raw, f"[{key}] {name}", ceiling, red)
        if got is not None:
            out[name] = got
    return out


def counts_of(doc: dict[str, object], ceiling: int) -> Counts:
    """Read the repository's file, as decoded.

    Returns:
        Its counts.

    Raises:
        PlanError: a key the file may not hold, or a count that is not one.

    """
    red: list[str] = []
    lint = None
    tasks: dict[str, dict[str, int]] = {}
    languages: dict[str, dict[str, int]] = {}
    for key, value in doc.items():
        if key == "lint":
            lint = count(value, "lint", ceiling, red)
        elif key in STARTS or key in LANGUAGES:
            into = (tasks if key in STARTS else languages).setdefault(key, {})
            into.update(table_of(key, value, ceiling, red))
        else:
            known = ", ".join(("lint", *STARTS, *LANGUAGES))
            red.append(f"{FILE}: {key}: not a key the file holds ({known})")
    for leg, table in languages.items():
        for name, got in sorted(table.items()):
            if got > 1 and name not in ADAPTED[leg]:
                red.append(
                    f"{FILE}: [{leg}] {name} = {got}: {name} has no way to take a"
                    " share there, so every shard would run all of it"
                )
    if red:
        raise PlanError(red)
    return Counts(lint, tasks, languages)


def read_counts(files: list[str], root: Path, ceiling: int) -> Counts:
    """Read the repository's file where it is tracked.

    Returns:
        Its counts, or none where the tree tracks no file.

    Raises:
        PlanError: the file does not decode, or holds a defect.

    """
    if FILE not in files:
        return Counts()
    try:
        doc = decoded.load_toml((root / FILE).read_bytes())
    except (OSError, ValueError) as err:
        raise PlanError([f"{FILE}: {err}"]) from err
    return counts_of(doc, ceiling)


type Task = dict[str, object]


def task_table(files: list[str], root: Path, belt: Path = BELT) -> dict[str, Task]:
    """Read every task the tree's tracked root configs and the belt define.

    A file task carries its file's text as `source`, so its command
    lines are read as a `run`'s were (#2189). A tracked file in one of
    mise's task directories at the root that no stanza names is a task
    of its own, as mise lists it.

    Returns:
        Each task by name; a repository's own definition wins over the belt's.

    """
    layers = (
        *(config_tasks(root / n) for n in reversed(CONFIGS) if n in files),
        directory_tasks(files, root),
        config_tasks(belt, {"ORG_BELT_DIR": str(belt.parent)}),
    )
    return dict(collections.ChainMap(*layers))


def config_tasks(path: Path, given: dict[str, str] | None = None) -> dict[str, Task]:
    """Read the tasks one mise config defines, where it is there.

    `given` states variables a task's `file` names ahead of the
    environment: the belt's own directory, for the belt's tasks.

    Returns:
        Each task by name; none for a config that is not there or holds
        no task table.

    """
    if not path.is_file():
        return {}
    table = decoded.load_toml(path.read_bytes()).get("tasks")
    if not decoded.is_object(table):
        return {}
    found: dict[str, Task] = {}
    for name, value in table.items():
        if decoded.is_object(value):
            found[name] = sourced(value, path, given)
        elif isinstance(value, str) or decoded.is_strings(value):
            found[name] = {"run": value}
    return found


def directory_tasks(files: list[str], root: Path) -> dict[str, Task]:
    """Read the tasks the tracked files in mise's task directories are.

    Returns:
        Each file in a task directory at the root as a file task, by
        the name mise lists it under; the first file wins a name.

    """
    at_root = tuple(f"{d}/" for d in embedded_shell.TASK_DIRS)
    found: dict[str, Task] = {}
    for f in files:
        name = embedded_shell.task_name(f)
        if name and f.startswith(at_root):
            found.setdefault(name, with_source({"file": f}, root / f))
    return found


def sourced(task: Task, path: Path, given: dict[str, str] | None) -> Task:
    """Give a config's file task its file's text, where the file resolves.

    Returns:
        The task, with `source` beside its `file` when the file is there.

    """
    raw = task.get("file")
    if not isinstance(raw, str):
        return task
    target = embedded_shell.resolved(raw, path, given)
    return task if isinstance(target, str) else with_source(task, target)


def with_source(task: Task, target: Path) -> Task:
    """Give a file task the text of the file it runs.

    Returns:
        The task, with `source` beside its `file` when the file is there.

    """
    return {**task, "source": target.read_text()} if target.is_file() else task


def runs(task: Task) -> bool:
    """Say whether a task has a command of its own.

    Returns:
        True for a run line, a run list or a file task.

    """
    run = task.get("run")
    return bool(run) or bool(task.get("file")) or bool(task.get("run_windows"))


def lines(task: Task) -> list[str]:
    """Read a task's command lines.

    Returns:
        Its run line, each line of its run list, or each line of a file
        task's file; a file task's path when its file is not there.

    """
    run = task.get("run")
    if isinstance(run, str):
        return [run]
    if decoded.is_array(run):
        return [s for s in run if isinstance(s, str)]
    source = task.get("source")
    if isinstance(source, str):
        return source.splitlines()
    file = task.get("file")
    return [file] if isinstance(file, str) else []


def glob(pattern: str) -> re.Pattern[str]:
    """Compile a mise task pattern: `*` stays within one `:` group.

    Returns:
        The pattern as a regular expression.

    """
    return re.compile("".join("[^:]*" if c == "*" else re.escape(c) for c in pattern))


def depends(task: Task) -> list[tuple[str, bool]]:
    """Read what a task depends on, before and after it runs.

    Returns:
        (name or pattern, optional) for each entry.

    """
    out: list[tuple[str, bool]] = []
    for key in ("depends", "depends_post"):
        raw = task.get(key)
        entries = (
            [raw] if isinstance(raw, str) else raw if decoded.is_array(raw) else []
        )
        for entry in entries:
            if isinstance(entry, str) and entry.split():
                out.append((entry.split()[0], False))
            elif decoded.is_object(entry) and isinstance(
                name := entry.get("task"), str
            ):
                out.append((
                    name.split()[0] if name.split() else name,
                    entry.get("optional") is True,
                ))
    return out


def closure(
    start: str, lookup: Callable[[str], Task | None], names: list[str]
) -> tuple[list[str], list[str]]:
    """Walk a task's dependency closure.

    Returns:
        The tasks reached, `start` first then by name, and one line per
        dependency nothing defines; nothing when nothing defines `start`.

    """
    first = lookup(start)
    if first is None:
        return [], []
    seen: list[str] = []
    red: list[str] = []
    todo = [(start, first)]
    while todo:
        name, task = todo.pop()
        if name in seen:
            continue
        seen.append(name)
        for want, optional in depends(task):
            if "*" in want:
                todo += [
                    (n, t)
                    for n in names
                    if glob(want).fullmatch(n) and (t := lookup(n)) is not None
                ]
            elif (defined := lookup(want)) is not None:
                todo.append((want, defined))
            elif not optional:
                red.append(
                    f"{name} depends on {want}, which no tracked root mise"
                    " config or the belt defines"
                )
    return [start, *sorted(n for n in seen if n != start)], red


# Each runner the belt takes a share of, and how its command names it:
# the belt's two property tasks, and the four runners `measured` hands
# the share to in the runner's own terms (shard_runner.py).
ADAPTERS: tuple[tuple[str, Callable[[str], bool]], ...] = (
    (
        "pytest",
        lambda line: "measured" in line and re.search(r"\bpytest\b", line) is not None,
    ),
    (
        "python-properties",
        lambda line: re.search(r'\bbelt"? python-properties\b', line) is not None,
    ),
    (
        "typescript-properties",
        lambda line: re.search(r'/belt"\s+typescript-properties\b', line) is not None,
    ),
    (
        "vitest",
        lambda line: "measured" in line and re.search(r"\bvitest\b", line) is not None,
    ),
    (
        "nextest",
        lambda line: "measured" in line and re.search(r"\bnextest\b", line) is not None,
    ),
    (
        "go test",
        lambda line: (
            "measured" in line and re.search(r"\bgo\s+test\b", line) is not None
        ),
    ),
)


def adapter(task: Task) -> str | None:
    """Name the runner a task's command takes a share through.

    Returns:
        The adapter's name, or None when no line of its command names one.

    """
    for name, test in ADAPTERS:
        if any(test(line) for line in lines(task)):
            return name
    return None


def applies(task: str, files: list[str]) -> bool:
    """Say whether the tree tracks what a task runs over.

    Returns:
        True for a task APPLIES does not name, or one with a tracked
        file outside vendor/ whose name matches one of its patterns.

    """
    patterns = APPLIES.get(task)
    if patterns is None:
        return True
    return any(
        fnmatch.fnmatchcase(Path(f).name, p)
        for f in files
        if not f.startswith("vendor/")
        for p in patterns
    )


def leg_tasks(
    leg: str, tasks: dict[str, Task], files: list[str]
) -> tuple[list[str], list[str], list[str]]:
    """List the tasks that are a split leg's rows.

    Returns:
        The tasks with a command of their own that apply here, the ones
        that do not, and the closure's defects.

    """
    start, own = STARTS[leg]
    reached, red = closure(start, tasks.get, sorted(tasks))
    rows = [n for n in reached if runs(tasks[n]) and (n != start or own)]
    return (
        [n for n in rows if applies(n, files)],
        [n for n in rows if not applies(n, files)],
        red,
    )


def plan(
    costs: Costs, files: list[str], root: Path, belt: Path = BELT
) -> list[dict[str, object]]:
    """Lay out the gate's matrix: one row per runner.

    Returns:
        The rows, lint first, then test, then properties.

    Raises:
        PlanError: a defect in the repository's file or its task graph.

    """
    counts = read_counts(files, root, costs.ceiling)
    tasks = task_table(files, root, belt)
    red: list[str] = []
    lint = counts.lint or costs.lint_shards
    rows: list[dict[str, object]] = [
        {"leg": "lint", "task": "ci:lint", "shard": k, "of": lint}
        for k in range(1, lint + 1)
    ]
    for leg in ("test", "properties"):
        named = counts.tasks.get(leg, {})
        names, idle, defects = leg_tasks(leg, tasks, files)
        red += defects
        for task in sorted(set(named) & set(idle)):
            red.append(
                f"{FILE}: [{leg}] {task}: the tree tracks nothing it runs"
                f" ({', '.join(APPLIES[task])}), so it has no row to shard"
            )
        for task in sorted(set(named) - set(names) - set(idle)):
            known = ", ".join(names) or "none"
            red.append(f"{FILE}: [{leg}] {task}: not a task of the {leg} leg ({known})")
        for task, got in sorted(named.items()):
            if got > 1 and task in names and adapter(tasks[task]) is None:
                red.append(
                    f"{FILE}: [{leg}] {task} = {got}: its command runs no runner the"
                    " belt can take a share of (the property tasks, or pytest,"
                    " vitest, nextest or go test through measured), so"
                    " every shard would run all of it"
                )
        legs = [(t, named.get(t, 1)) for t in names]
        if sum(n for _, n in legs) <= 1:
            legs = [(f"ci:{leg}", 1)]
        rows += [
            {"leg": leg, "task": task, "shard": k, "of": of}
            for task, of in legs
            for k in range(1, of + 1)
        ]
    for row in rows:
        row["label"] = label(row)
    if len(rows) > MATRIX_LIMIT:
        red.append(
            f"the plan is {len(rows)} rows, and GitHub runs at most"
            f" {MATRIX_LIMIT} in one matrix"
        )
    if red:
        raise PlanError(red)
    return rows


def label(row: dict[str, object]) -> str:
    """Name a row for its job: its task where split, else its leg; its shard.

    A task named as its leg is (the canon's one `test`) is said once,
    and so is a task whose name begins with its leg's and a colon
    (#2407): `test:unit` already says its leg.

    Returns:
        `lint 2/4`, `test`, `test 3/8`, `test:unit`, `test:unit 3/4`.

    """
    leg, task, at, of = row["leg"], row["task"], row["shard"], row["of"]
    if task in {leg, f"ci:{leg}"}:
        name = str(leg)
    elif str(task).startswith(f"{leg}:"):
        name = str(task)
    else:
        name = f"{leg} {task}"
    return f"{name} {at}/{of}" if of != 1 else name


def plan_languages(
    leg: str, costs: Costs, files: list[str], root: Path
) -> dict[str, int]:
    """Lay out one per-language workflow's counts.

    Returns:
        Each language's count: the repository's where it names one.

    """
    counts = read_counts(files, root, costs.ceiling)
    return costs.languages[leg] | counts.languages.get(leg, {})


def cost(name: str, costs: Costs, files: list[str]) -> int:
    """Weigh one lint in this tree.

    Returns:
        Its row's seconds where its `when` names a tracked file (or it
        has none), else the default.

    """
    row = costs.rows.get(name)
    if row is None:
        return costs.default
    seconds, when = row
    if when is None or any(matches(p, f) for p in when for f in files):
        return seconds
    return costs.default


def deal(names: list[str], of: int, weigh: dict[str, int]) -> list[list[str]]:
    """Deal the lints across `of` shards, costliest first.

    Returns:
        Each shard's lints, shard 1 first, each list sorted by name.

    """

    def weight(hand: list[str]) -> int:
        return sum(weigh[n] for n in hand)

    hands: list[list[str]] = [[] for _ in range(of)]
    # Costliest first; a stable sort keeps equal costs in name order.
    for name in sorted(sorted(names), key=weigh.__getitem__, reverse=True):
        # `min` keeps the first of equal loads: the lowest shard number.
        min(hands, key=weight).append(name)
    return [sorted(h) for h in hands]


def lint_tasks() -> list[str]:
    """List the tasks `ci:lint`'s `lint:*` collects, as mise lists them.

    Returns:
        The task names, sorted.

    """
    every = mise_tasks.tasks("mise")
    return sorted(n for n in every if fnmatch.fnmatchcase(n, LINTS))


def hands(of: int, costs: Costs) -> list[list[str]]:
    """Deal this tree's lints over `of` shards.

    Returns:
        Each shard's lints.

    """
    names = lint_tasks()
    files = tracked()
    return deal(names, of, {n: cost(n, costs, files) for n in names})


def held(leg: str, every: dict[str, Task]) -> list[str]:
    """Hold the plan's closure of a split leg to mise's own.

    Returns:
        One line per difference; empty when mise agrees with the plan.

    """
    start, own = STARTS[leg]
    reached, _ = closure(start, every.get, sorted(every))
    files = tracked()
    live = [
        n
        for n in reached
        if (t := every.get(n)) is not None
        and runs(t)
        and (n != start or own)
        and applies(n, files)
    ]
    planned, _, _ = leg_tasks(leg, task_table(files, Path.cwd()), files)
    if live == planned:
        return []
    line = (
        f"the plan read the {leg} leg's tasks as {', '.join(planned) or 'none'}, and"
        f" mise reads them as {', '.join(live) or 'none'}: a task defined where"
        " the plan cannot read it (a file task, an untracked config) cannot be split"
    )
    return [line]


def run_args(tasks: list[list[str]]) -> list[str]:
    """Spell tasks as one `mise run`, side by side.

    Returns:
        The argument vector.

    """
    args = ["mise", "run"]
    for at, words in enumerate(tasks):
        args += [*([":::"] if at else []), *words]
    return args


def run_tasks(tasks: list[list[str]], env: dict[str, str]) -> int:
    """Run tasks side by side, as one `mise run`.

    Returns:
        mise's exit status.

    """
    sys.stdout.flush()
    return subprocess.run(run_args(tasks), env=os.environ | env).returncode


def run_row(leg: str, task: str, at: int, of: int) -> int:
    """Run one row of a split test or properties leg.

    The first row holds the plan's closure to mise's before anything
    runs; a split test leg's first row also runs `build` (where the
    tree has one) and `test:pgrx`.

    Returns:
        mise's exit status, or 1 when the plan and mise disagree.

    """
    others: list[list[str]] = []
    if at == 1 and task == first_task(leg):
        every = mise_tasks.tasks("mise")
        red = held(leg, every)
        for line in red:
            findings.finding("", line)
        if red:
            return 1
        if leg == "test":
            others = [["build"], ["test:pgrx"]] if "build" in every else [["test:pgrx"]]
    start, _ = STARTS[leg]
    env = {shard.VARIABLE: f"{at}/{of}", shard.TASK: task}
    # `--skip-deps` applies to a whole `mise run`, so `test`'s own run
    # line goes in a run of its own, beside the one that runs the rest.
    if task != start:
        status = run_tasks([[task], *others], env)
    elif others:
        status = run_side_by_side([[["--skip-deps", task]], others], env)
    else:
        status = run_tasks([["--skip-deps", task]], env)
    if leg == "test" and status == 0:
        status = rust_export(task)
    return status


def run_side_by_side(groups: list[list[list[str]]], env: dict[str, str]) -> int:
    """Run several `mise run`s at once.

    Returns:
        0 when every run passed, else the first non-zero status.

    """
    sys.stdout.flush()
    procs = [subprocess.Popen(run_args(g), env=os.environ | env) for g in groups]
    codes = [p.wait() for p in procs]
    return next((c for c in codes if c), 0)


def rust_export(task: str) -> int:
    """Keep this row's Rust measurement as a report the coverage job can read.

    A row's profiles need its own instrumented binaries, so the row
    renders them here (`belt coverage-measure <task> rust-export`) into
    the run directory ORG_GATE_COVERAGE_RUN names, where it is set and
    the tree tracks a crate and has a floor; elsewhere it does nothing.
    The row runs outside mise, so the measurement is called in this
    process under the environment mise gives the tree's tasks (`mise env
    --json`: the tools on PATH, and ORG_COVERAGE_RUN naming the row's
    run), put back after it.

    Returns:
        0, or the export's status.

    """
    if (
        not os.environ.get("ORG_GATE_COVERAGE_RUN")
        or not has("Cargo.toml")
        or not Path(".coverage-floor").is_file()
    ):
        return 0
    done = subprocess.run(["mise", "env", "--json"], stdout=subprocess.PIPE)
    if done.returncode != 0:
        return done.returncode
    try:
        answer = decoded.as_object(decoded.load_json(done.stdout), "mise env --json")
    except decoded.UndecodableError as err:
        findings.finding("", str(err))
        return 1
    given = {k: v for k, v in answer.items() if isinstance(v, str)}
    with coverage_measure.overriding(given):
        return coverage_measure.main([task, "rust-export"])


def first_task(leg: str) -> str:
    """Name the task of a split leg's first row, from the plan's own order.

    Returns:
        The first row's task, as the plan laid it out in this tree.

    """
    rows = plan(load(), tracked(), Path.cwd())
    return next(str(r["task"]) for r in rows if r["leg"] == leg)


def run(leg: str, task: str, at: int, of: int) -> int:
    """Run one row: `ci:<leg>` alone, a lint shard's share, or one task's.

    Returns:
        mise's exit status.

    """
    if task == f"ci:{leg}" and of == 1:
        return run_tasks([[task]], {})
    if leg == "lint":
        hand = hands(of, load())[at - 1]
        print(f"gate_shard: lint {at}/{of}: {len(hand)} lints: {' '.join(hand)}")
        return run_tasks([[n] for n in hand], {}) if hand else 0
    return run_row(leg, task, at, of)


def language_lines(leg: str) -> list[str]:
    """Lay out one per-language workflow's outputs.

    Every leg names a shard from 1, as belt/shard.py reads it (#2199).

    Returns:
        `<language>-shards` and `<language>-of` for each language.

    """
    said: list[str] = []
    for name, n in plan_languages(leg, load(), tracked(), Path.cwd()).items():
        shards: list[int] = list(range(1, n + 1))
        said += [f"{name}-shards={json.dumps(shards)}", f"{name}-of={n}"]
    return said


def matrix_lines() -> list[str]:
    """Lay out the gate's matrix outputs.

    Returns:
        `legs`, the matrix; `split`, whether any leg is split; and
        `test-split`, whether the test leg is.

    """
    rows = plan(load(), tracked(), Path.cwd())
    split = {str(r["leg"]) for r in rows if r["task"] != f"ci:{r['leg']}"}
    matrix = {"include": rows}
    return [
        f"legs={json.dumps(matrix, separators=(',', ':'))}",
        f"split={json.dumps(bool(split))}",
        f"test-split={json.dumps('test' in split)}",
    ]


def print_plan(leg: str) -> int:
    """Print a plan for GITHUB_OUTPUT: a per-language leg's, else the matrix.

    Returns:
        0, or 1 after naming every defect.

    """
    try:
        said = language_lines(leg) if leg else matrix_lines()
    except PlanError as err:
        for line in err.lines:
            findings.finding("", line)
        return 1
    for line in said:
        print(line)
    return 0


def union(directory: str) -> int:
    """Hold every row's shard reports to the plan's tasks.

    Returns:
        0 when every sharded task's union is its whole population.

    """
    try:
        rows = plan(load(), tracked(), Path.cwd())
    except PlanError as err:
        for line in err.lines:
            findings.finding("", line)
        return 1
    planned = {str(r["task"]): int(str(r["of"])) for r in rows if r["leg"] != "lint"}
    return shard.main([
        "union",
        directory,
        *(f"{t}={n}" for t, n in sorted(planned.items())),
    ])


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed; each mode sets its own."""

    mode: str
    leg: str
    task: str
    reports: str
    at: int
    of: int


def main(argv: list[str]) -> int:
    """Plan, run a row, check the union, or print the deal.

    Returns:
        The exit status: mise's for `run`, 2 for a malformed command line.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-shard", description="Plan the gate's runners, and run one"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    planned: list[str] = ["", *LANGUAGES]
    modes.add_parser("plan", help="print the plan for GITHUB_OUTPUT").add_argument(
        "leg",
        nargs="?",
        default="",  # pragma: no mutate -- None is as false: print_plan only tests the leg for truth
        choices=planned,
        metavar="LEG",
    )
    modes.add_parser("union", help="hold every shard's share").add_argument(
        "reports", metavar="REPORTS_DIR"
    )
    modes.add_parser("deal", help="print each lint shard's hand").add_argument(
        "of", type=arguments.count, metavar="OF"
    )
    running = modes.add_parser("run", help="run one row")
    running.add_argument("leg", choices=LEGS)
    running.add_argument("task")
    running.add_argument("at", type=arguments.count, metavar="SHARD")
    running.add_argument("of", type=arguments.count, metavar="OF")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "plan":
        return print_plan(args.leg)
    if args.mode == "union":
        return union(args.reports)
    if args.mode == "run" and not args.task:
        parser.error("the task is empty")
    if args.mode == "run" and args.at > args.of:
        parser.error(f"shard {args.at} is past {args.of}")
    if shutil.which("mise") is None:
        print("gate_shard: mise is not on PATH", file=sys.stderr)
        return 1
    try:
        if args.mode == "run":
            return run(args.leg, args.task, args.at, args.of)
        dealt = hands(args.of, load())
    except mise_tasks.MiseUnanswerableError as err:
        findings.finding("", str(err))
        return 1
    for k, hand in enumerate(dealt, 1):
        print(f"lint {k}/{args.of}: {' '.join(hand)}")
    return 0
