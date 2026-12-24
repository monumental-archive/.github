"""Plan the gate's rows from the repository's own split, and run one (#2160).

ci.yml's gate job is a matrix of rows, one runner each. The canon
supplies the means to split and shard a leg; the repository decides how
its own work is split and sharded (#2160, decided with the owner):

    belt gate-shard plan                         the gate's matrix, for GITHUB_OUTPUT
    belt gate-shard plan mutants|deep-tests      one count per language, likewise;
                                                 on a pull request, mutants' as the
                                                 change needs (#3059)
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
and a belt task there gets a row only where its command's own first
step finds something to run (APPLIES, #2885), asked before any tool is
installed, as belt/audit_legs.py asks each scheduled job's. A leg of
one row, or of none, is today's `ci:<leg>`.

A row runs `mise run <task>`, its own depends included: a dependency
that is also a row of its own runs twice, and that is accepted (ruled
on #2160). `test`'s own run-line row runs the run line alone
(`--skip-deps`), because its depends are the other rows. A leg planned
as one row runs `ci:<leg>`, exactly as a laptop runs it; the first row
of a split test leg also runs `build` (where the tree has one) and
`test:pgrx`.

SHARD COUNTS ARE THE REPOSITORY'S CONTENT, in one tracked file it owns
at its root, `shards.toml` (FILE):

    platforms = ["linux-x64", "linux-arm64"]
                                      the test leg's platforms (#2932)
    lint = 4                          the lint leg's shards
    [test]
    "test:unit" = 4                   a test task's shards
    [properties]
    "test:python-properties" = 2      a properties task's shards
    [mutants]
    python = 48                       its mutation, per language, weekly and in
                                      the gate (#2977)
    [deep-tests]
    python = 8                        repo-deep-tests.yml's properties,
                                      per language; rust's are one job,
                                      so its count is never above 1

Anything the file does not name gets the canon's default from
mise/gate-shards.toml: its platform, one job per task, and its lint and
per-language counts. A repository with no file plans as it does today. The file is
read by the plan only, never a workflow input. A count is an exact
integer from 1 to the canon's ceiling; anything else, an unknown key, a
task that does not exist, or a count above 1 on a task whose command has
no ADAPTER is red by name. Every row of a shard gets ORG_SHARD=k/n, the
one variable every adapter reads (belt/shard.py), and reports what it
ran; `union` holds the reports to each task's whole population, and
holds every shard that ran units to the time report its runner writes
beside its report (belt/shard_times.py's FORMATS): a shard dealt
nothing runs `true` and owes none.
`plan mutants|deep-tests` names each language's shards 1..n too, the
names the legs read through belt/shard.py (#2199).

A PULL REQUEST'S MUTATION IS PLANNED FROM ITS CHANGE (#3059). On that
event `plan mutants` asks each leg the gate judges (RUNNERS) how many
runners the change needs, given its count and the change's base
(belt/queue_head.py's `base`): none where the change touches none of its
language, so no runner starts to judge nothing; and for TypeScript twice
the count where the change is large (#2996), never above the canon's
ceiling. On every other event the counts are the repository's, as
repo-mutants.yml takes them.

The plan can fail a gate, never pass one: the first row of a split leg
re-reads the closure from mise itself and reds when it differs from the
one the plan read.

THE TEST LEG RUNS ON EVERY PLATFORM THE FILE NAMES (#2932): one row per
platform, per task and per shard of one, each platform running the whole
leg. The lint and properties legs read the source, the same on every
platform, and keep the canon's own, the first of its default list. A
test leg on two platforms is a split leg, so its floor is judged once,
over what every platform measured. A row on a platform other than the
canon's own says so in its label. Each platform's rows report under a
directory of its own name, and `union` holds each platform's shards to
the population that platform reported.

THE CANON ALONE NAMES IMAGES (#2940). A repository names a platform,
mise's own lock platform name. mise/gate-shards.toml maps each one the
gate has to the hosted image that serves it, the one place a label
is written, and Renovate moves it there; a row carries both, `runs-on`
reads the image, and everything a person reads names the platform. A
platform that table does not hold, or the belt's lock does not cover, is
red by name.

THE LINT DEAL is belt/shard.py's `deal`, longest first by the times the
default branch kept (#2664): each lint shard's one `mise run` writes its
`--report-file` into the row's reports directory, the default branch's
push keeps every lint's duration (`belt shard-times merge`), and every
lint shard reads the same times from ORG_SHARD_TIMES, so every shard
computes the same deal. A lint with no time costs the mean of the known
ones; with none known the deal is a count deal.

stdlib only.
"""

import argparse
import collections
import fnmatch
import functools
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
    coverage_run,
    decoded,
    embedded_shell,
    findings,
    launcher,
    lock_platforms,
    mise_tasks,
    mutants_go,
    mutants_python,
    mutants_rust,
    mutants_typescript,
    python_properties,
    queue_head,
    shard,
    shard_times,
    typescript_properties,
)
from belt.skipped import Skip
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
# Each belt task the plan may leave out (#2160, the owner's ruling), and
# its command's first step (#2885): the plan gives the task no row where
# that returns a `Skip`, as the task would skip clean there.
APPLIES: dict[str, Callable[[], object]] = {
    "test:python-properties": python_properties.property_files,
    "test:typescript-properties": functools.partial(
        typescript_properties.population, "gate"
    ),
}
# Each leg the gate mutates on a pull request, and its answer to how many
# runners a change needs, given the change's base and the count (#3059).
RUNNERS: dict[str, Callable[[str, int], int]] = {
    "rust": mutants_rust.runners,
    "go": mutants_go.runners,
    "python": mutants_python.runners,
    "typescript": mutants_typescript.runners,
}
# GitHub refuses a matrix of more than 256 jobs.
MATRIX_LIMIT = 256
# The languages each per-language count is for.
LANGUAGES = {
    "mutants": ("rust", "go", "python", "typescript"),
    "deep-tests": ("python", "typescript", "rust"),
}
# Each leg's language that cannot take a share, so its count is never
# above 1.
UNSHARED = {
    # repo-deep-tests.yml runs the repository's whole `test` task at a
    # random proptest seed, as one job.
    ("deep-tests", "rust"),
}


@dataclass(frozen=True)
class Costs:
    """mise/gate-shards.toml as decoded: the canon's defaults.

    `images` is each platform the gate has, and the hosted runner label
    that serves it.
    """

    platforms: list[str]
    images: dict[str, str]
    lint_shards: int
    ceiling: int
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class Counts:
    """The repository's shards.toml as decoded; empty where it has none."""

    platforms: list[str] = field(default_factory=list)
    lint: int | None = None
    tasks: dict[str, dict[str, int]] = field(default_factory=dict)
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


def load(path: Path = TABLE) -> Costs:
    """Read the canon's defaults.

    Returns:
        Its platforms, their images, its shard defaults and ceiling.

    Raises:
        findings.RefusedError: a field is missing, or not the type it
            must be.

    """
    doc = decoded.load_toml(path.read_bytes())
    shards = decoded.as_object(doc.get("shards"), "shards")
    named = decoded.as_array(shards.get("platforms"), "shards.platforms")
    platforms = [decoded.as_str(p, "shards.platforms") for p in named]
    images = {
        platform: decoded.as_str(image, f"shards.images.{platform}")
        for platform, image in decoded.as_object(
            shards.get("images"), "shards.images"
        ).items()
    }
    lint_shards = decoded.as_int(shards.get("lint"), "shards.lint")
    ceiling = decoded.as_int(shards.get("ceiling"), "shards.ceiling")
    languages: dict[str, dict[str, int]] = {}
    for leg, names in LANGUAGES.items():
        table = decoded.as_object(shards.get(leg), f"shards.{leg}")
        languages[leg] = {
            n: decoded.as_int(table.get(n), f"shards.{leg}.{n}") for n in names
        }
        if set(table) - set(names):
            raise findings.RefusedError(
                f"shards.{leg}: unknown {sorted(set(table) - set(names))}"
            )
    counts = [lint_shards, *(n for t in languages.values() for n in t.values())]
    if min(counts) < 1 or max(counts) > ceiling or ceiling > MATRIX_LIMIT:
        raise findings.RefusedError(
            "shards: every count from 1 to the ceiling, and the ceiling at"
            f" most {MATRIX_LIMIT}"
        )
    return Costs(platforms, images, lint_shards, ceiling, languages)


def platforms_of(value: object, images: dict[str, str], red: list[str]) -> list[str]:
    """Read the test leg's platforms from the repository's file.

    Returns:
        The platforms, in the file's order; none where the value is no
        list of them. Each defect is added to `red`, and the caller
        refuses a file that has one.

    """
    if not decoded.is_strings(value) or not value:
        red.append(f"{FILE}: platforms = {value!r} is not a list of platforms")
        return []
    known = ", ".join(images)
    red += [
        f"{FILE}: platforms: {name}: not a platform the gate has ({known})"
        for name in value
        if name not in images
    ]
    red += [
        f"{FILE}: platforms: {name}: named {n} times"
        for name, n in collections.Counter(value).items()
        if n > 1
    ]
    return value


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


def counts_of(doc: dict[str, object], costs: Costs) -> Counts:
    """Read the repository's file, as decoded, within the canon's bounds.

    Returns:
        Its counts.

    Raises:
        ExceptionGroup: a refusal for each key the file may not hold, and
            each count that is not one.

    """
    red: list[str] = []
    platforms: list[str] = []
    lint = None
    tasks: dict[str, dict[str, int]] = {}
    languages: dict[str, dict[str, int]] = {}
    for key, value in doc.items():
        if key == "platforms":
            platforms = platforms_of(value, costs.images, red)
        elif key == "lint":
            lint = count(value, "lint", costs.ceiling, red)
        elif key in STARTS or key in LANGUAGES:
            into = (tasks if key in STARTS else languages).setdefault(key, {})
            into.update(table_of(key, value, costs.ceiling, red))
        else:
            known = ", ".join(("platforms", "lint", *STARTS, *LANGUAGES))
            red.append(f"{FILE}: {key}: not a key the file holds ({known})")
    for leg, table in languages.items():
        for name, got in sorted(table.items()):
            if got > 1 and (leg, name) in UNSHARED:
                red.append(
                    f"{FILE}: [{leg}] {name} = {got}: {name} has no way to take a"
                    " share there, so every shard would run all of it"
                )
    if red:
        raise ExceptionGroup(
            f"{FILE} holds defects", [findings.RefusedError(line) for line in red]
        )
    return Counts(platforms, lint, tasks, languages)


def read_counts(files: list[str], root: Path, costs: Costs) -> Counts:
    """Read the repository's file where it is tracked.

    Returns:
        Its counts, or none where the tree tracks no file.

    Raises:
        findings.RefusedError: the file does not read or decode; a file
            that holds defects is counts_of's group.

    """
    if FILE not in files:
        return Counts()
    try:
        doc = decoded.load_toml((root / FILE).read_bytes())
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(str(err), subject=FILE) from err
    return counts_of(doc, costs)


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
    if not target.is_file():
        return task
    return {**task, "source": decoded.load_text(target.read_bytes())}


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
        lambda line: "python-properties" in launcher.launched(line),
    ),
    (
        "typescript-properties",
        lambda line: "typescript-properties" in launcher.launched(line),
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


def leg_tasks(
    leg: str, tasks: dict[str, Task]
) -> tuple[list[str], dict[str, Skip], list[str]]:
    """List the tasks that are a split leg's rows, in the tree this runs in.

    Returns:
        The tasks with a command of their own that apply here, each one
        that does not with its skip, and the closure's defects.

    """
    start, own = STARTS[leg]
    reached, red = closure(start, tasks.get, sorted(tasks))
    rows = [n for n in reached if runs(tasks[n]) and (n != start or own)]
    answers = {n: APPLIES[n]() for n in rows if n in APPLIES}
    idle = {n: skip for n, skip in answers.items() if isinstance(skip, Skip)}
    return [n for n in rows if n not in idle], idle, red


def leg_shares(
    leg: str, named: dict[str, int], tasks: dict[str, Task], platforms: int
) -> tuple[list[tuple[str, int]], list[str]]:
    """Split one leg into its tasks, each with its shards.

    Returns:
        Each task and its count, or `ci:<leg>` whole where the leg is one
        row on one platform or no task applies; and the defects of the
        tasks and of the counts the file names for them.

    """
    names, idle, red = leg_tasks(leg, tasks)
    for task in sorted(set(named) & set(idle)):
        red.append(
            f"{FILE}: [{leg}] {task}: {idle[task].why}, so it has no row to shard"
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
    shares = [(t, named.get(t, 1)) for t in names]
    if not shares or platforms * sum(n for _, n in shares) == 1:
        shares = [(f"ci:{leg}", 1)]
    return shares, red


def unlocked(platforms: list[str], belt: Path) -> list[str]:
    """Name each platform the belt's lock does not cover (#2932).

    Returns:
        One line per such platform, with the tools its lock lacks there.

    """
    if not platforms:
        return []
    lock = belt.with_name("mise.lock")
    missing = lock_platforms.lacking(*lock_platforms.installed(belt, lock), platforms)
    return [
        f"{FILE}: platforms: {name}: the belt's {lock.name} has no entry there for"
        f" {', '.join(f'{tool}@{version}' for tool, version in missing[name])}"
        for name in platforms
        if name in missing
    ]


def plan(
    costs: Costs, files: list[str], root: Path, belt: Path = BELT
) -> list[dict[str, object]]:
    """Lay out the gate's matrix: one row per runner.

    Returns:
        The rows, lint first, then test, then properties.

    Raises:
        ExceptionGroup: a refusal for each defect in the task graph, and
            each platform the belt's lock does not cover; the repository's
            file is read_counts' refusal.

    """
    counts = read_counts(files, root, costs)
    tasks = task_table(files, root, belt)
    red = unlocked(counts.platforms, belt)
    home = costs.platforms[0]
    shares = {"lint": [("ci:lint", counts.lint or costs.lint_shards)]}
    platforms = {
        "lint": [home],
        "test": counts.platforms or costs.platforms,
        "properties": [home],
    }
    for leg in STARTS:
        named = counts.tasks.get(leg, {})
        shares[leg], defects = leg_shares(leg, named, tasks, len(platforms[leg]))
        red += defects
    rows: list[dict[str, object]] = [
        {
            "leg": leg,
            "task": task,
            "shard": k,
            "of": of,
            "platform": platform,
            "image": costs.images[platform],
        }
        for leg in LEGS
        for platform in platforms[leg]
        for task, of in shares[leg]
        for k in range(1, of + 1)
    ]
    for row in rows:
        row["label"] = label(row, home)
    if len(rows) > MATRIX_LIMIT:
        red.append(
            f"the plan is {len(rows)} rows, and GitHub runs at most"
            f" {MATRIX_LIMIT} in one matrix"
        )
    if red:
        raise ExceptionGroup(
            "the plan holds defects", [findings.RefusedError(line) for line in red]
        )
    return rows


def label(row: dict[str, object], home: str) -> str:
    """Name a row for its job: its task where split, else its leg; its shard.

    A task named as its leg is (the canon's one `test`) is said once,
    and so is a task whose name begins with its leg's and a colon
    (#2407): `test:unit` already says its leg. A row on any platform
    but `home`, the canon's own, says which (#2932).

    Returns:
        `lint 2/4`, `test`, `test 3/8`, `test:unit`, `test:unit 3/4`,
        `test:unit 3/4 on linux-arm64`.

    """
    leg, task, at, of = row["leg"], row["task"], row["shard"], row["of"]
    if task in {leg, f"ci:{leg}"}:
        name = str(leg)
    elif str(task).startswith(f"{leg}:"):
        name = str(task)
    else:
        name = f"{leg} {task}"
    share = f" {at}/{of}" if of != 1 else ""
    where = f" on {row['platform']}" if row["platform"] != home else ""
    return f"{name}{share}{where}"


def plan_languages(
    leg: str, costs: Costs, files: list[str], root: Path
) -> dict[str, int]:
    """Lay out one per-language workflow's counts.

    Returns:
        Each language's count: the repository's where it names one.

    """
    counts = read_counts(files, root, costs)
    return costs.languages[leg] | counts.languages.get(leg, {})


def lint_tasks() -> list[str]:
    """List the tasks `ci:lint`'s `lint:*` collects, as mise lists them.

    Returns:
        The task names, sorted.

    """
    every = mise_tasks.tasks()
    return sorted(n for n in every if fnmatch.fnmatchcase(n, LINTS))


def hands(of: int) -> list[list[str]]:
    """Deal this tree's lints over `of` shards, by their stored times.

    Returns:
        Each shard's lints.

    """
    return shard.deal(lint_tasks(), of, shard.times(shard_times.LINTS))


def held(leg: str, every: dict[str, Task]) -> list[str]:
    """Hold the plan's closure of a split leg to mise's own.

    Returns:
        One line per difference; empty when mise agrees with the plan.

    """
    live, _, _ = leg_tasks(leg, every)
    planned, _, _ = leg_tasks(leg, task_table(tracked(), Path.cwd()))
    if live == planned:
        return []
    line = (
        f"the plan read the {leg} leg's tasks as {', '.join(planned) or 'none'}, and"
        f" mise reads them as {', '.join(live) or 'none'}: a task defined where"
        " the plan cannot read it (a file task, an untracked config) cannot be split"
    )
    return [line]


def run_args(tasks: list[list[str]], *flags: str) -> list[str]:
    """Spell tasks as one `mise run`, side by side, with `mise run`'s flags.

    Returns:
        The argument vector.

    """
    args = ["mise", "run", *flags]
    for at, words in enumerate(tasks):
        args += [*([":::"] if at else []), *words]
    return args


def run_tasks(
    tasks: list[list[str]], env: dict[str, str], report: Path | None = None
) -> int:
    """Run tasks side by side, as one `mise run`.

    `report` is where mise writes each task's status and duration.

    Returns:
        mise's exit status.

    """
    sys.stdout.flush()
    flags = [] if report is None else ["--report-file", str(report)]
    return subprocess.run(run_args(tasks, *flags), env=os.environ | env).returncode


def run_row(leg: str, task: str, at: int, of: int) -> int:
    """Run one row of a split test or properties leg.

    The first row holds the plan's closure to mise's before anything
    runs; a split test leg's first row also runs `build` (where the
    tree has one) and `test:pgrx`.

    Returns:
        mise's exit status.

    Raises:
        ExceptionGroup: a refusal for each way the plan and mise disagree.

    """
    others: list[list[str]] = []
    if at == 1 and task == first_task(leg):
        every = mise_tasks.tasks()
        red = held(leg, every)
        if red:
            raise ExceptionGroup(
                "the plan and mise disagree",
                [findings.RefusedError(line) for line in red],
            )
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
    answer = decoded.as_object(decoded.load_json(done.stdout), "mise env --json")
    given = {k: v for k, v in answer.items() if isinstance(v, str)}
    with coverage_run.overriding(given):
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
        hand = hands(of)[at - 1]
        print(f"gate_shard: lint {at}/{of}: {len(hand)} lints: {' '.join(hand)}")
        where = os.environ.get(shard.REPORTS)
        report = shard_times.lint_report(where, at, of) if where else None
        return run_tasks([[n] for n in hand], {}, report) if hand else 0
    return run_row(leg, task, at, of)


def language_lines(leg: str) -> list[str]:
    """Lay out one per-language workflow's outputs.

    Every leg names a shard from 1, as belt/shard.py reads it (#2199).
    A pull request's mutation takes the runners its change needs (#3059),
    never more than the ceiling (#2996).

    Returns:
        `<language>-shards` and `<language>-of` for each language.

    """
    costs = load()
    counts = plan_languages(leg, costs, tracked(), Path.cwd())
    if leg == "mutants" and os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        base = queue_head.base()
        counts = {
            name: min(RUNNERS[name](base, n), costs.ceiling)
            for name, n in counts.items()
        }
    said: list[str] = []
    for name, n in counts.items():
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


def print_plan(leg: str | None) -> int:
    """Print a plan for GITHUB_OUTPUT: a per-language leg's, else the matrix.

    Returns:
        0.

    """
    said = language_lines(leg) if leg else matrix_lines()
    for line in said:
        print(line)
    return 0


def untimed(directory: Path) -> list[str]:
    """Name every shard that ran units and left its runner no time report.

    Returns:
        One line per such shard: its task, shard and runner.

    """
    red: list[str] = []
    for path in sorted(directory.rglob(f"*{shard.RAN}")):
        doc = decoded.as_object(decoded.load_json(path.read_bytes()), str(path))
        runner = decoded.as_str(doc.get("runner"), f"{path}: runner")
        ran = decoded.as_array(doc.get("ran"), f"{path}: ran")
        if runner not in shard_times.FORMATS or not ran:
            continue
        suffix = shard_times.FORMATS[runner][0]
        if not path.with_name(path.name.removesuffix(shard.RAN) + suffix).is_file():
            task = decoded.as_str(doc.get("task"), f"{path}: task")
            k = decoded.as_int(doc.get("shard"), f"{path}: shard")
            n = decoded.as_int(doc.get("of"), f"{path}: of")
            red.append(
                f"{task}: shard {k} of {n} ran {runner} and left no time"
                f" report ({suffix}) beside its report"
            )
    return red


def union(directory: str) -> int:
    """Hold every row's shard reports to the plan's tasks, and to their times.

    Each platform's rows report under `<directory>/<platform>`, and are
    held on their own (#2932): every platform runs the whole test leg.

    Returns:
        0 when every sharded task's union is its whole population on
        every platform, and every shard that ran units left its time
        report.

    Raises:
        ExceptionGroup: a refusal for each shard that left no time
            report and each union that is not whole, naming its platform.

    """
    planned: dict[str, dict[str, int]] = {}
    for row in plan(load(), tracked(), Path.cwd()):
        if row["leg"] != "lint":
            counts = planned.setdefault(str(row["platform"]), {})
            counts[str(row["task"])] = int(str(row["of"]))
    red: list[str] = []
    for platform, counts in planned.items():
        reports = Path(directory) / platform
        red += [f"{platform}: {line}" for line in untimed(reports)]
        shares = [f"{task}={n}" for task, n in sorted(counts.items())]
        try:
            shard.main(["union", str(reports), *shares])
        except ExceptionGroup as group:
            red += [f"{platform}: {refusal}" for refusal in group.exceptions]
    if red:
        raise ExceptionGroup(
            "the shards' reports", [findings.RefusedError(line) for line in red]
        )
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed; each mode sets its own."""

    mode: str
    language: str | None
    leg: str
    task: str
    reports: str
    at: int
    of: int


def main(argv: list[str]) -> int:
    """Plan, run a row, check the union, or print the deal.

    Returns:
        The exit status: mise's for `run`, 2 for a malformed command line.

    Raises:
        findings.RefusedError: `run` or `deal` with no mise on PATH.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-shard", description="Plan the gate's runners, and run one"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    languages: list[str] = [*LANGUAGES]
    modes.add_parser("plan", help="print the plan for GITHUB_OUTPUT").add_argument(
        "language",
        nargs="?",
        choices=languages,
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
        return print_plan(args.language)
    if args.mode == "union":
        return union(args.reports)
    if args.mode == "run" and not args.task:
        parser.error("the task is empty")
    if args.mode == "run" and args.at > args.of:
        parser.error(f"shard {args.at} is past {args.of}")
    if shutil.which("mise") is None:
        raise findings.RefusedError("mise is not on PATH")
    if args.mode == "run":
        return run(args.leg, args.task, args.at, args.of)
    dealt = hands(args.of)
    for k, hand in enumerate(dealt, 1):
        print(f"lint {k}/{args.of}: {' '.join(hand)}")
    return 0
