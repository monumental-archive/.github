"""Plan the gate's rows from the repository's own split, and run one (#2160).

ci.yml's gate job is a matrix of rows, one runner each. The canon
supplies the means to split and shard a leg; the repository decides how
its own work is split and sharded (#2160, decided with the owner):

    belt gate-shard plan                         the gate's matrix, to GITHUB_OUTPUT
    belt gate-shard plan mutants|deep-tests      one count per language, likewise;
                                                 on a pull request, mutants' as the
                                                 change needs (#3059)
    belt gate-shard belt-lints <k> <n>           run lint shard k's lints that start
                                                 only tools the belt pins
    belt gate-shard run <leg> <task> <k> <n> <first>
                                                 run this row, or the rest of it
    belt gate-shard build <task> <first>         build and pack what a platform's
                                                 packed tasks run, by this one
    belt gate-shard union <dir>                  every shard's share is its whole task
    belt gate-shard deal <n>                     print every lint shard's lints
    belt gate-shard deal <n> <k>                 name lint shard k's build caches, to
                                                 GITHUB_OUTPUT

SPLITTING IS THE REPOSITORY'S TASKS. The plan reads the task graph from
the repository's tracked `mise.toml` and `mise-tasks/`, and the belt's
own `mise/tasks` beside this file (belt/mise_config.py), before any tool
but Python is installed. Every task in `test`'s dependency closure that has a run gets
a row of its own, and so does `test`'s own run if it has one. A
repository that wants its slow suite on a runner of its own makes that
suite a task of its own. The properties leg is the closure of
`ci:properties`, split the same way, and a belt task there gets a row
only where its command's own first step finds something to run (APPLIES,
#2885), asked before any tool is installed, as belt/audit_legs.py asks
each scheduled job's. A leg of one row, or of none, is today's
`ci:<leg>`.

A row runs `mise run <task>`, its own depends included: a dependency
that is also a row of its own runs twice, and that is accepted (ruled
on #2160). `test`'s own run-line row runs the run line alone
(`--skip-deps`), because its depends are the other rows. A leg planned
as one row runs `ci:<leg>`, exactly as a laptop runs it, but for the lint
leg, below; the first row of a split test leg also runs `build` (where the
tree has one) and `test:pgrx`.

A LINT ROW MAKES TWO STARTS (#3550). mise applies the config a pull request
writes before a task's first line runs, so a lint that starts only tools the
belt pins is started first, by `belt-lints`, in a job whose environment holds
every mise to the config belt/gate_config.py wrote. Then `run`, which ci.yml
starts through `belt own-config`, starts the rest of the hand under the
repository's own: the belt's lints that run the repository's toolchain, as
their files say (mise_config.TOOLCHAIN), and the repository's own lints. The
other legs run the repository's code, so `run` is all of theirs.

Nothing of the repository's runs before the first of the two, and asking mise
for its tasks would: mise renders a config's templates to list them, and one
can run a command (measured on mise 2026.12.20). So the lints are dealt from
the tracked files, as the plan reads the other legs, and `run` holds that
reading to mise's own (`held`), before it starts one. lint:toolbelt-lock
(LAST) asks that mise too, about the lock it judges, so it ends the first.

SHARD COUNTS ARE THE REPOSITORY'S ACTIONS VARIABLE, `GATE_SHARDS`
(VARIABLE, #3245), TOML text:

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
                                      Python's and TypeScript's

A count decides how many runners a task gets and nothing the gate
proves, so it changes with no commit, as GATE_MUTANTS does: a
repository's value replaces the organisation's whole, and a change holds
from the next run that starts. Anything the variable does not name gets
the canon's default from mise/gate-shards.toml: one job per task, and its
lint and per-language counts. A run handed no variable, or an empty one,
plans on those defaults: empty text is TOML that names nothing. A count
is an exact integer from 1 to the canon's ceiling; anything else, an
unknown key or a task that does not exist is red by name. Every run reads
the one variable, whatever its tree, so a task's count is added after the
task has merged and taken out before the task is removed or renamed. The
plan reads no task's command (#3094): a count is planned as written, and
a command no runner takes a share of is refused where it is run
(belt/shard_runner.py).

A RUN READS ITS COUNTS ONCE (#3245), in its plan step, which the workflow
hands them in ORG_GATE_SHARDS (COUNTS), never as an input. No later job
plans again, so none can disagree with the plan when the variable changes
between a run's jobs or before a re-run of the failed ones: a row carries
what `run` needs to know of the plan, and `union` is handed the planned
rows, the plan job's `rows` output, in ORG_GATE_ROWS (ROWS).

Every row of a shard gets ORG_SHARD=k/n, the one variable every adapter
reads (belt/shard.py), and reports what it ran; `union` holds the
reports to each task's whole population, and holds every shard that ran
units to the time report its runner writes beside its report
(belt/shard_times.py's FORMATS): a shard dealt nothing runs `true` and
owes none.
`plan mutants|deep-tests` names each language's shards 1..n too, the
names the legs read through belt/shard.py (#2199).

A PULL REQUEST'S MUTATION IS PLANNED FROM ITS CHANGE (#3059). On that
event `plan mutants` asks each leg the gate judges (RUNNERS) how many
runners the change needs, given its count and the change's base
(belt/queue_head.py's `base`): none where the change touches none of its
language, so no runner starts to judge nothing, and never more than the
count. Rust's, Go's and Python's answers are each the most its listing job
may start, which names the shards itself (#3175, #3176, #3829). On every
other event the counts are the repository's, as repo-mutants.yml takes
them.

A ROW NAMES ITS BUILD CACHES (#3158): its `slot`, the leg, its task where
the leg is split and its shard where it has several. `plan` and `plan
mutants` print the first test row's as `test-slot`, so the jobs that
mutate Go restore the entry the test leg saves, in either workflow.

A PLATFORM'S PACKED TEST TASKS ARE BUILT ONCE (#3384, #4014). A test
task is packed where its own file carries the line
`# gate: platform-build` (belt/mise_config.py's PLATFORM_BUILD), and, in
a tree that tracks a crate, where it is on several shards. A platform with a
packed task has one row more, which builds the tests and packs them
(belt/shard.py's ARCHIVE), and each row of a packed task, one on one
runner included, runs its share of that build and compiles nothing. The
plan still reads no command: the build row runs the first packed task,
whose command, its cargo options and the values set on it, says what is
built; every other command is held to name the same build, and a task
that runs no nextest is refused where its build is asked for
(belt/shard_runner.py's `hold_build` and `packable`). A leg that is one
row in all shares its build with none, and stays `ci:test`, marked or
not.

No row of a matrix can wait for another, so each row names its `job`
(JOBS): `legs` are the `gate` job's, and `builds` and `shards` the two of
test-platform.yml, which ci.yml calls once for each platform with a packed
task, so that no platform waits for another's build. `plan` prints `legs`
as a matrix, `platforms` as the matrix of calls, each with its own two
matrices as text, and `rows`, every row the union is held to: all but the
builds, which run no test. The build row stands before its first packed
task, so it is the first of its leg where that task is, and its `slot`,
which every packed row names, is the leg's one test build.

The plan can fail a gate, never pass one: the first row of a split leg,
which the plan marks (`first`), re-reads the closure from mise itself and
reds when it differs from the one the plan read.

THE TEST LEG RUNS ON EVERY PLATFORM THE REPOSITORY NAMES (#2932), in one
tracked file at its root, `shards.toml`, which holds nothing else
(belt/gate_table.py reads it):

    platforms = ["linux-x64", "linux-arm64"]

What the gate proves is reviewed and in history, so this is no variable,
and a count there is an unknown key, red by name (#3245). A repository
with no file gets the canon's platform. The leg is one row per platform,
per task and per shard of one, each platform running the whole leg. The
lints and the properties read the source, the same on every platform, and
keep one, the canon's own, the first of its default list; clippy reads
what the compiler builds, and runs on each platform the repository names
(#3361): in a tree that tracks a crate the lint leg has one row more for
each platform but the canon's own, whose `ci:lint` runs clippy already,
and that row runs `lint-platform:rust` (CLIPPY). A
test leg on two platforms is a split leg, so its floor is judged once, by
the coverage job, over what the rows of Linux x64 measured: each row is
told its platform, and every other platform's runs the suite plain
(belt/coverage_run.py's `measures`, #3952). A row on a platform other than the
canon's own says so in its label. Each platform's rows report under a
directory of its own name, and `union` holds each platform's shards to
the population that platform reported.

THE CANON ALONE NAMES IMAGES (#2940). A repository names a platform,
mise's own lock platform name. mise/gate-shards.toml maps each one to
the hosted image that serves it, the one place a label is written, and
Renovate moves it there (belt/gate_table.py reads it, for the release
legs too, #3381); a row carries both, `runs-on`
reads the image, and everything a person reads names the platform. A
platform that table does not hold, or the tree's lock does not cover, is
red by name. A tool the belt's config keeps to some platforms (`os`, as
stele's: Linux and macOS) owes the lock nothing on another, and a task that
runs it there fails on a missing program (#3303).

THE LINT DEAL is belt/shard.py's `deal`, longest first by the times the
default branch kept (#2664): each lint shard's one `mise run` writes its
`--report-file` into the row's reports directory, the default branch's
push keeps every lint's duration (`belt shard-times merge`), the plan job
hands the newest to its run as an artifact (#3970), and every lint shard
reads that from ORG_SHARD_TIMES, so every shard computes the same deal. A
lint with no time costs the mean of the known ones; with none known the
deal is a count deal.

A LINT THAT BUILDS STAYS WHERE ITS BUILD IS KEPT (#3465). A lint of the
`rust` or the `go` environment (BUILDERS), which its task names in
`mise_env`, leaves a build the shard keeps in that language's cache. So
those lints are dealt first, by name, one to a shard in turn, and the
rest by time over what is left: a time moves none of them. `deal <n> <k>`
prints shard k's slot for each language, ending in the digest of the
lints it was dealt that build in it, and that language's cache key
carries it, so a shard whose building lints change misses, and never
restores another lint's build. A third slot, `tools`, ends in the digest
of all of them, and names the shard's tool cache: what those lints
install is built too. No time moves a digest, so the step that names the
caches runs before the row takes the times.

stdlib only.
"""

import argparse
import collections
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    arguments,
    coverage_measure,
    coverage_run,
    decoded,
    findings,
    gate_table,
    inputs,
    lock_platforms,
    mise_config,
    mise_tasks,
    mutants_go,
    mutants_python,
    mutants_rust,
    mutants_typescript,
    pgrx_env,
    python_properties,
    queue_head,
    rust_lint,
    shard,
    shard_times,
    typescript_properties,
    workflow_command,
)
from belt.skipped import Skip
from belt.tracked import has, tracked

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from belt.mise_tasks import Task

# The repository's shard counts, an Actions variable (#3245), and where the
# plan's step is handed its text.
VARIABLE = "GATE_SHARDS"
COUNTS = "ORG_GATE_SHARDS"
# Where the coverage job is handed the rows the plan job laid out (#3245).
ROWS = "ORG_GATE_ROWS"
LINTS = "lint:*"
AUDITS = "audit:*"
# The one lint of the belt's own tools whose verdict is mise's on the
# repository's config (belt/toolbelt_lock.py, #3550).
LAST = "lint:toolbelt-lock"
# The environments whose lints build what the gate caches (#3460, #3465).
BUILDERS = frozenset({"go", "rust"})
# The lint leg's row on each other platform a Rust repository names (#3361).
CLIPPY = "lint-platform:rust"
LEGS = ("lint", "test", "properties")
# The jobs the rows of packed tasks are laid out for, on each platform: the
# row that builds and packs, and the shards that run it (#3384). Every other
# row is `legs`.
JOBS = ("builds", "shards")
# Where each split leg's closure starts, and whether the start's own run
# is part of the leg (`test`'s is the suite; `ci:properties`'s is an echo).
STARTS = {"test": ("test", True), "properties": ("ci:properties", False)}
# Each belt task the plan may leave out (#2160, the owner's ruling), and
# its command's first step (#2885): the plan gives the task no row where
# that returns a `Skip`, as the task would skip clean there.
APPLIES: dict[str, Callable[[], object]] = {
    "test:python-properties": python_properties.property_files,
    "test:typescript-properties": typescript_properties.population,
}
# Each leg the gate mutates on a pull request, and its answer to how many
# runners a change needs, given the change's base and the count (#3059).
RUNNERS: dict[str, Callable[[str, int], int]] = {
    "rust": mutants_rust.runners,
    "go": mutants_go.runners,
    "python": mutants_python.runners,
    "typescript": mutants_typescript.runners,
}
# mise's listing of the tools the tree has, each with where it is.
CURRENT = ["mise", "ls", "--current", "--json"]
# GitHub refuses a matrix of more than 256 jobs.
MATRIX_LIMIT = 256
# The languages each per-language count is for.
LANGUAGES = {
    "mutants": ("rust", "go", "python", "typescript"),
    "deep-tests": ("python", "typescript"),
}


@dataclass(frozen=True)
class Costs:
    """mise/gate-shards.toml as decoded: the canon's defaults.

    `images` is each platform's hosted runner label (belt/gate_table.py).
    """

    platforms: list[str]
    images: dict[str, str]
    lint_shards: int
    ceiling: int
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class Counts:
    """The repository's GATE_SHARDS as decoded; empty where it names no count."""

    lint: int | None = None
    tasks: dict[str, dict[str, int]] = field(default_factory=dict)
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


def load(path: Path = gate_table.TABLE) -> Costs:
    """Read the canon's defaults.

    Returns:
        Its platforms, their images, its shard defaults and ceiling.

    Raises:
        findings.RefusedError: a field is missing, or not the type it
            must be.

    """
    doc = decoded.toml_file(path)
    shards = decoded.as_object(doc.get("shards"), "shards")
    platforms = gate_table.platforms(path)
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
    return Costs(platforms, gate_table.images(path), lint_shards, ceiling, languages)


def count(value: object, where: str, ceiling: int, red: list[str]) -> int | None:
    """Read one count of the repository's variable.

    Returns:
        The count, or None after naming why it is not one.

    """
    if isinstance(value, bool) or not isinstance(value, int):
        red.append(f"{VARIABLE}: {where} = {value!r} is not a whole number of shards")
        return None
    if not 1 <= value <= ceiling:
        red.append(
            f"{VARIABLE}: {where} = {value} is not from 1 to the canon's ceiling,"
            f" {ceiling}"
        )
        return None
    return value


def table_of(key: str, value: object, ceiling: int, red: list[str]) -> dict[str, int]:
    """Read one table of the repository's variable: a count per task or language.

    Returns:
        Each name's count; a defect is named in `red` and left out.

    """
    if not decoded.is_object(value):
        red.append(f"{VARIABLE}: [{key}] is not a table of counts")
        return {}
    out: dict[str, int] = {}
    for name, raw in value.items():
        if key in LANGUAGES and name not in LANGUAGES[key]:
            known = ", ".join(LANGUAGES[key])
            red.append(f"{VARIABLE}: [{key}] {name}: not a language ({known})")
            continue
        got = count(raw, f"[{key}] {name}", ceiling, red)
        if got is not None:
            out[name] = got
    return out


def counts_of(doc: dict[str, object], ceiling: int) -> Counts:
    """Read the repository's variable, as decoded, within the canon's ceiling.

    Returns:
        Its counts.

    Raises:
        ExceptionGroup: a refusal for each key the variable may not hold,
            and each count that is not one.

    """
    red: list[str] = []
    lint = None
    tasks: dict[str, dict[str, int]] = {}
    languages: dict[str, dict[str, int]] = {}
    for key, value in doc.items():
        if key == "lint":
            lint = count(value, "lint", ceiling, red)
        elif key in STARTS or key in LANGUAGES:
            into = tasks if key in STARTS else languages
            into[key] = table_of(key, value, ceiling, red)
        else:
            known = ", ".join(("lint", *STARTS, *LANGUAGES))
            red.append(f"{VARIABLE}: {key}: not a key the variable holds ({known})")
    if red:
        raise ExceptionGroup(
            f"{VARIABLE} holds defects", [findings.RefusedError(line) for line in red]
        )
    return Counts(lint, tasks, languages)


def read_counts(text: str, ceiling: int) -> Counts:
    """Read the text of the repository's variable.

    Returns:
        Its counts, or none where it is empty.

    Raises:
        findings.RefusedError: the variable does not decode; one that
            holds defects is counts_of's group.

    """
    try:
        doc = decoded.load_toml(text.encode())
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=VARIABLE) from err
    return counts_of(doc, ceiling)


def runs(task: Task) -> bool:
    """Say whether a task has a command of its own.

    Returns:
        True for a run line, a run list or a file task.

    """
    run = task.get("run")
    return bool(run) or bool(task.get("file")) or bool(task.get("run_windows"))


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
        tasks and of the counts the variable names for them.

    """
    names, idle, red = leg_tasks(leg, tasks)
    for task in sorted(set(named) & set(idle)):
        red.append(
            f"{VARIABLE}: [{leg}] {task}: {idle[task].why}, so it has no row to shard"
        )
    for task in sorted(set(named) - set(names) - set(idle)):
        known = ", ".join(names) or "none"
        red.append(f"{VARIABLE}: [{leg}] {task}: not a task of the {leg} leg ({known})")
    shares = [(t, named.get(t, 1)) for t in names]
    if not shares or platforms * sum(n for _, n in shares) == 1:
        shares = [(f"ci:{leg}", 1)]
    return shares, red


def unlocked(platforms: list[str], root: Path) -> list[str]:
    """Name each platform one of the tree's locks does not cover (#2932).

    Returns:
        One line per such platform and lock, with the tools it lacks there.

    """
    if not platforms:
        return []
    red: list[str] = []
    for config in mise_config.tree_configs(root):
        lock = root / mise_config.lock_of(config)
        # An environment that pins nothing has no lock, and
        # lint:toolbelt-lock refuses any other that has none.
        if config != mise_config.ROOT_CONFIG and not lock.is_file():
            continue
        held = lock_platforms.installed(root / config, lock)
        missing = lock_platforms.lacking(*held, platforms)
        red += [
            f"{gate_table.FILE}: platforms: {name}: {lock.name} has no entry there for"
            f" {', '.join(f'{tool}@{version}' for tool, version in missing[name])}"
            for name in platforms
            if name in missing
        ]
    return red


def plan(
    costs: Costs, text: str, files: list[str], root: Path
) -> list[dict[str, object]]:
    """Lay out the gate's matrix: one row per runner, on the variable's text.

    Each platform's first row of a leg is marked `first`: `run` has it hold
    the plan to mise, and run what a split leg runs once.

    Returns:
        The rows, lint first, then test, then properties.

    Raises:
        ExceptionGroup: a refusal for each defect in the task graph, and
            each platform the tree's lock does not cover; the repository's
            file is gate_table.read_platforms' refusal, and its variable read_counts'.

    """
    named_platforms = gate_table.read_platforms(files, root, costs.images)
    counts = read_counts(text, costs.ceiling)
    tasks = mise_config.task_table(files, root)
    red = unlocked(named_platforms, root)
    home = costs.platforms[0]
    platforms = named_platforms or costs.platforms
    shares: dict[str, list[tuple[str, int]]] = {}
    for leg, runs_on in (("test", platforms), ("properties", [home])):
        named = counts.tasks.get(leg, {})
        shares[leg], defects = leg_shares(leg, named, tasks, len(runs_on))
        red += defects
    crate = not isinstance(rust_lint.manifests(), Skip)
    packed = mise_config.platform_build_tasks(files, root)
    if crate:
        packed |= {task for task, of in shares["test"] if of > 1}
    others = [platform for platform in platforms if platform != home]
    # Each leg on each of its platforms, and its rows there, the test leg's
    # alone packed. `ci:lint` runs clippy on `home`, so it has a row of its own
    # on the others (#3361).
    laid = [
        (
            "lint",
            home,
            leg_rows([("ci:lint", counts.lint or costs.lint_shards)], set()),
        ),
        *(("lint", each, leg_rows([(CLIPPY, 1)], set())) for each in others if crate),
        *(("test", each, leg_rows(shares["test"], packed)) for each in platforms),
        ("properties", home, leg_rows(shares["properties"], set())),
    ]
    rows: list[dict[str, object]] = [
        {
            "leg": leg,
            "task": task,
            "shard": k,
            "of": of,
            "first": at == 0,
            "platform": platform,
            "image": costs.images[platform],
            "job": job,
            # The build a platform's packed rows share, by its artifact's name.
            "archive": "" if job == "legs" else f"test-build-{platform}",
        }
        for leg, platform, listed in laid
        for at, (job, task, k, of) in enumerate(listed)
    ]
    for row in rows:
        row["slot"] = slot(row)
        row["label"] = label(row, home)
    sizes = collections.Counter(matrix_of(row) for row in rows)
    red += [
        f"the plan's {name} are {n} rows, and GitHub runs at most {MATRIX_LIMIT} in"
        " one matrix"
        for name, n in sizes.items()
        if n > MATRIX_LIMIT
    ]
    if red:
        raise ExceptionGroup(
            "the plan holds defects", [findings.RefusedError(line) for line in red]
        )
    return rows


def leg_rows(
    share: list[tuple[str, int]], packed: set[str]
) -> list[tuple[str, str, int, int]]:
    """Lay out one leg on one platform: each task's shards, and their build.

    The one row that builds what the packed tasks run is the first of them,
    and stands before it (#4014).

    Returns:
        Each row's job, task, shard and the task's shards.

    """
    builder = next((task for task, _ in share if task in packed), None)
    rows: list[tuple[str, str, int, int]] = []
    for task, of in share:
        if task == builder:
            rows.append(("builds", task, 1, 1))
        job = "shards" if task in packed else "legs"
        rows += [(job, task, k, of) for k in range(1, of + 1)]
    return rows


def matrix_of(row: dict[str, object]) -> str:
    """Name the matrix a row is in: the one of `legs`, or its platform's own.

    Returns:
        `legs`, `shards on linux-x64`.

    """
    job = str(row["job"])
    return f"{job} on {row['platform']}" if job in JOBS else job


def slot(row: dict[str, object]) -> str:
    """Name a row's build caches: its leg, its task where split, its shard.

    Each row builds what its own work compiles, so each keeps its own
    (#2049, #2160). A leg of one row is its leg's name alone. A platform's
    build is its packed tasks' together, and a row that runs it compiles
    nothing and restores what the build row kept, so they name one (#3384,
    #3460, #4014). Every other name of a split leg ends in a number, so none
    is that one.

    Returns:
        `test`, `lint-2`, `test-test:unit-3`, `test-build`.

    """
    leg, task, at = row["leg"], row["task"], row["shard"]
    if row.get("job") in JOBS:
        return f"{leg}-build"
    if task != f"ci:{leg}":
        return f"{leg}-{task}-{at}"
    return f"{leg}-{at}" if row["of"] != 1 else str(leg)


def label(row: dict[str, object], home: str) -> str:
    """Name a row for its job: its task where split, else its leg; its shard.

    A task named as its leg is (the canon's one `test`) is said once,
    and so is a task whose name begins with its leg's and a colon or a
    dash (#2407): `test:unit` already says its leg. A row on any platform
    but `home`, the canon's own, says which (#2932), and the one that builds
    what a platform's packed tasks run names the leg and no task (#4014).

    Returns:
        `lint 2/4`, `test`, `test 3/8`, `test:unit`, `test:unit 3/4`,
        `test build on macos-arm64`,
        `test:unit 3/4 on linux-arm64`, `lint-platform:rust on windows-x64`.

    """
    leg, task, at, of = row["leg"], row["task"], row["shard"], row["of"]
    if row["job"] == "builds":
        name = f"{leg} build"
    elif task in {leg, f"ci:{leg}"}:
        name = str(leg)
    elif str(task).startswith((f"{leg}:", f"{leg}-")):
        name = str(task)
    else:
        name = f"{leg} {task}"
    share = f" {at}/{of}" if of != 1 else ""
    where = f" on {row['platform']}" if row["platform"] != home else ""
    return f"{name}{share}{where}"


def plan_languages(leg: str, costs: Costs, text: str) -> dict[str, int]:
    """Lay out one per-language workflow's counts, on the variable's text.

    Returns:
        Each language's count: the repository's where it names one.

    """
    counts = read_counts(text, costs.ceiling)
    return costs.languages[leg] | counts.languages.get(leg, {})


def lint_tasks() -> dict[str, Task]:
    """List the tasks `ci:lint`'s `lint:*` collects, from the tracked files.

    mise is not asked: it would run what the repository's config says.

    Returns:
        Each task, by its name, in the names' order.

    """
    table = mise_config.task_table(tracked(), Path())
    return {
        name: table[name] for name in sorted(table) if fnmatch.fnmatchcase(name, LINTS)
    }


def belt_lints() -> set[str]:
    """Name the belt's lints that start only tools the belt pins (#3550).

    Returns:
        The names.

    """
    belt = mise_config.belt_tasks().keys() - mise_config.toolchain_tasks()
    return {name for name in belt if fnmatch.fnmatchcase(name, LINTS)}


def builds(named: list[str]) -> bool:
    """Say whether a lint of these environments keeps its shard (#3465).

    Returns:
        True where one of them is one of BUILDERS.

    """
    return not BUILDERS.isdisjoint(named)


def hands(lints: dict[str, Task], of: int) -> list[list[str]]:
    """Deal lints over `of` shards, those that build seated first (#3465).

    The rest go by their stored times.

    Returns:
        Each shard's lints.

    """
    building = {
        n for n, task in lints.items() if builds(mise_config.environments(task))
    }
    return shard.deal([*lints], of, shard.times(shard_times.LINTS), building)


def cache_slots(at: int, of: int) -> dict[str, str]:
    """Name a lint shard's caches: one for each of BUILDERS, and its tools (#3465).

    Each is the shard's slot and the sha256 of the names of lints it was
    dealt, one a line: for a language those that build in it, and for the
    tools every one that builds.

    Returns:
        `<slot>-<digest>` for each language, then for `tools`: the step's
        outputs.

    """
    lints = lint_tasks()
    hand = hands(lints, of)[at - 1]
    own = slot({"leg": "lint", "task": "ci:lint", "shard": at, "of": of})
    named = {n: mise_config.environments(lints[n]) for n in hand}
    kept = {b: [n for n in hand if b in named[n]] for b in sorted(BUILDERS)}
    # The lints' names and not their environments': mise builds a `lazy`
    # tool when a task that starts it runs, so two hands of the same
    # environments leave different tools.
    kept["tools"] = [n for n in hand if builds(named[n])]
    return {
        cache: f"{own}-{hashlib.sha256('\n'.join(names).encode()).hexdigest()}"
        for cache, names in kept.items()
    }


def defined(leg: str, tasks: dict[str, Task]) -> list[str]:
    """Name the tasks a leg is planned from, of a reading of the tree's.

    The lint row's are its lints, and the audits lint:audit-scheduled reads
    in it (belt/own_audits.py, #3550).

    Returns:
        The names, in order.

    """
    if leg != "lint":
        return leg_tasks(leg, tasks)[0]
    return sorted(
        name
        for name in tasks
        if any(fnmatch.fnmatchcase(name, each) for each in (LINTS, AUDITS))
    )


def held(leg: str, every: dict[str, Task]) -> list[str]:
    """Hold the plan's reading of a leg's tasks to mise's own.

    `every` is what mise lists, each task with its `source`.

    Returns:
        One line per task only one of the two has; none when they agree.

    """
    live = defined(leg, every)
    planned = defined(leg, mise_config.task_table(tracked(), Path()))
    why = (
        "the plan reads a repository's tasks from mise.toml and mise-tasks/ alone,"
        " so define the task there"
    )
    return [
        *(
            f"mise lists {name}, from {every[name].get('source')}, and the plan of"
            f" the {leg} leg does not have it: {why}"
            for name in live
            if name not in planned
        ),
        *(
            f"the plan of the {leg} leg has {name}, and mise does not list it: {why}"
            for name in planned
            if name not in live
        ),
    ]


def agreed(leg: str) -> dict[str, Task]:
    """Ask mise for the tree's tasks, and hold the plan of a leg to them.

    Returns:
        Every task mise lists, by name.

    Raises:
        ExceptionGroup: a refusal for each way the plan and mise disagree.

    """
    every = mise_tasks.tasks()
    red = held(leg, every)
    if red:
        raise ExceptionGroup(
            "the plan and mise disagree", [findings.RefusedError(line) for line in red]
        )
    return every


def run_args(tasks: list[list[str]], *flags: str) -> list[str]:
    """Spell tasks as one `mise run`, side by side, with `mise run`'s flags.

    Returns:
        The argument vector.

    """
    args = ["mise", "run", *flags]
    for at, words in enumerate(tasks):
        args += [*([":::"] if at else []), *words]
    return args


def conda_programs(env: Mapping[str, str]) -> list[str]:
    """Find the directories the tree's conda tools have their programs in (#3400).

    mise starts a conda tool on Windows through a launcher of its own, a
    `.cmd`, which neither a POSIX shell nor a program that starts another
    by name can find: what they find is mise's shim, about ten times slower
    to start than the tool. conda puts a package's programs in
    `Library/bin` there, and on no other platform, so nothing here asks
    which one this is.

    This steps past what the launcher does first: it sets CONDA_PREFIX and
    runs the package's activation scripts. A program started from
    `Library/bin` has neither, and finds its libraries beside it. The
    directory holds the programs of the tool's dependencies too (`zstd`,
    `cjpeg`), and those are found ahead of the runner's own of the name.

    mise is asked in `env`, the environment the tasks start in, and of
    every environment the tree has: a task's own header names the ones it
    runs in (#3460). That task has yet to install its tools, so a tool that
    is not there counts, its layout unknown, and a PATH passes over a
    directory that never comes.

    Returns:
        Each that is there or may come, in mise's order.

    Raises:
        findings.RefusedError: mise could not list the tree's tools.

    """
    named = map(mise_config.environment_of, mise_config.tree_configs())
    listing = pgrx_env.captured(
        CURRENT, {**env, "MISE_ENV": ",".join(filter(None, named))}
    )
    try:
        tools = decoded.as_object(decoded.load_json(listing), "the listing")
        paths = [
            decoded.as_object(install, name).get("install_path")
            for name, installs in tools.items()
            if name.startswith("conda:")
            for install in decoded.as_array(installs, name)
        ]
        homes = [decoded.as_path(path, "install_path") for path in paths]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`{' '.join(CURRENT)}` printed no listing of tools: {err}"
        ) from err
    return [
        str(programs)
        for home in homes
        if (programs := home / "Library" / "bin").is_dir() or not home.is_dir()
    ]


def started_in(env: dict[str, str]) -> dict[str, str]:
    """Give the environment a row's `mise run` starts in.

    mise puts the tools' own directories ahead of this PATH, and its shims
    are in it.

    Returns:
        This process's, with `env`, the conda programs ahead of its PATH.

    """
    given = os.environ | env
    path = os.pathsep.join([*conda_programs(given), given["PATH"]])
    return given | {"PATH": path}


def run_tasks(
    tasks: list[list[str]], env: dict[str, str], report: Path | None = None
) -> int:
    """Run tasks side by side, as one `mise run`.

    `report` is where mise writes each task's status and duration.

    Returns:
        mise's exit status.

    """
    flags = [] if report is None else ["--report-file", str(report)]
    return subprocess.run(run_args(tasks, *flags), env=started_in(env)).returncode


def run_belt_lints(at: int, of: int) -> int:
    """Run the lints of a shard's hand that start only tools the belt pins.

    LAST is started when the others have ended: the mise it asks reads the
    repository's config, and can run a command it names.

    Returns:
        mise's exit status, of the first run that is red.

    """
    belt = belt_lints()
    hand = [n for n in hands(lint_tasks(), of)[at - 1] if n in belt]
    status = run_hand("belt", [n for n in hand if n != LAST], at, of)
    if status or LAST not in hand:
        return status
    return run_hand("last", [LAST], at, of)


def run_lints(at: int, of: int) -> int:
    """Run the rest of a shard's hand, where mise reads the repository's config.

    Returns:
        mise's exit status.

    """
    agreed("lint")
    belt = belt_lints()
    rest = [n for n in hands(lint_tasks(), of)[at - 1] if n not in belt]
    return run_hand("own", rest, at, of)


def run_hand(whose: str, names: list[str], at: int, of: int) -> int:
    """Run some lints of a shard as one `mise run`, and keep their times.

    Each run of a shard's writes one report, in the directory `whose` names,
    and `shard-times merge` reads every one.

    Returns:
        mise's exit status; 0 where there is none to run.

    """
    workflow_command.say(
        f"gate_shard: lint {at}/{of}, {whose}: {len(names)}: {' '.join(names)}"
    )
    if not names:
        return 0
    where = os.environ.get(shard.REPORTS)
    report = shard_times.lint_report(f"{where}/{whose}", at, of) if where else None
    return run_tasks([[name] for name in names], {}, report)


def run_row(leg: str, task: str, named: str, *, first: bool) -> int:
    """Run one row of a split test or properties leg.

    `named` is the shard the row is, k/n, and empty for the row that builds
    what a platform's packed tasks run, which is none (#4014).

    The first row holds the plan's closure to mise's before anything
    runs; a split test leg's first row also runs `build` (where the
    tree has one) and `test:pgrx`.

    Returns:
        mise's exit status.

    """
    others: list[list[str]] = []
    if first:
        every = agreed(leg)
        if leg == "test":
            others = [["build"], ["test:pgrx"]] if "build" in every else [["test:pgrx"]]
    start, _ = STARTS[leg]
    env = {shard.VARIABLE: named, shard.TASK: task}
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
    handed = started_in(env)
    procs = [subprocess.Popen(run_args(g), env=handed) for g in groups]
    codes = [p.wait() for p in procs]
    return next((c for c in codes if c), 0)


def variables(answer: object) -> dict[str, str]:
    """Read the environment `mise env --json` gives, a variable a key.

    Returns:
        Each that is text, by its name.

    Raises:
        UndecodableError: it is no object, or has a variable no
            environment can hold: a name that is empty or has a `=`, or a
            NUL in the name or the value.

    """
    named = decoded.as_object(answer, "the answer")
    given = {name: value for name, value in named.items() if isinstance(value, str)}
    for name, value in given.items():
        if not name or "=" in name or "\0" in f"{name}{value}":
            raise decoded.UndecodableError(
                f"{name!r} is no variable an environment can hold"
            )
    return given


def rust_export(task: str) -> int:
    """Keep this row's Rust measurement as a report the coverage job can read.

    A row's profiles need its own instrumented binaries, so the row
    renders them here (`belt coverage-measure <task> rust-export`) into
    the run directory ORG_COVERAGE_RUN names, where it is set and
    the tree tracks a crate and has a floor; elsewhere it does nothing.
    A row of a platform that is not measured has no profile to render, and
    says so (#3952).
    The row runs in no environment of the tree's, so the measurement is
    called in this process under the one mise gives a task that names `rust`
    (`mise env --json`: the tools on PATH), put back after it. The name stays
    set, since mise is asked there which cargo is pinned (#3568).

    Returns:
        0, or the export's status.

    Raises:
        findings.RefusedError: what mise printed is no environment.

    """
    if (
        not os.environ.get("ORG_COVERAGE_RUN")
        or not has("Cargo.toml")
        or not Path(".coverage-floor").is_file()
    ):
        return 0
    if not coverage_run.measures(os.environ):
        workflow_command.say(
            f"gate_shard: {task}: {os.environ[coverage_run.PLATFORM]} measured"
            f" nothing, no report to keep: coverage is {coverage_run.MEASURED}'s"
        )
        return 0
    rust = {"MISE_ENV": "rust"}
    done = subprocess.run(
        ["mise", "env", "--json"], stdout=subprocess.PIPE, env=os.environ | rust
    )
    if done.returncode != 0:
        return done.returncode
    try:
        given = variables(decoded.load_json(done.stdout))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`mise env --json` printed no environment: {err}"
        ) from err
    with coverage_run.overriding(given | rust):
        return coverage_measure.main([task, "rust-export"])


def run(leg: str, task: str, at: int, of: int, *, first: bool) -> int:
    """Run one row: a lint shard's share, `ci:<leg>` or clippy alone, or one task's.

    A lint shard's share is what `belt-lints` leaves of it.

    Returns:
        mise's exit status.

    """
    if task == "ci:lint":
        return run_lints(at, of)
    if of == 1 and task in {f"ci:{leg}", CLIPPY}:
        return run_tasks([[task]], {})
    return run_row(leg, task, f"{at}/{of}", first=first)


def language_outputs(leg: str, text: str) -> dict[str, str]:
    """Lay out one per-language workflow's outputs, on the variable's text.

    Every leg names a shard from 1, as belt/shard.py reads it (#2199).
    A pull request's mutation takes the runners its change needs (#3059).

    Returns:
        `<language>-shards` and `<language>-of` for each language, and
        mutation's `test-slot`.

    """
    counts = plan_languages(leg, load(), text)
    if leg == "mutants" and os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        base = queue_head.base()
        counts = {name: RUNNERS[name](base, n) for name, n in counts.items()}
    said: dict[str, str] = {}
    for name, n in counts.items():
        said |= {f"{name}-shards": f"{shard.numbers(n)}", f"{name}-of": f"{n}"}
    if leg == "mutants":
        said["test-slot"] = test_slot(plan(load(), text, tracked(), Path()))
    return said


def test_slot(rows: list[dict[str, object]]) -> str:
    """Name the test leg's first build caches (#3158).

    Go's mutation jobs restore the entry that row saves.

    Returns:
        The first test row's slot.

    """
    return f"{next(r['slot'] for r in rows if r['leg'] == 'test')}"


def matrix(rows: list[dict[str, object]]) -> str:
    """Write rows as the matrix a workflow's job includes.

    Returns:
        The matrix, as compact JSON.

    """
    included = {"include": rows}
    return json.dumps(included, separators=(",", ":"))


def platform_calls(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Lay out the calls of test-platform.yml: one a platform (#3384).

    A called workflow takes text, so each call carries its two matrices as
    the text they are read from.

    Returns:
        Each platform with a packed task, in the plan's order, with its
        `builds` and its `shards`.

    """
    packed: dict[str, dict[str, list[dict[str, object]]]] = {}
    for row in rows:
        if row["job"] in JOBS:
            mine = packed.setdefault(str(row["platform"]), {job: [] for job in JOBS})
            mine[str(row["job"])].append(row)
    return [
        {"platform": platform, **{job: matrix(mine) for job, mine in jobs.items()}}
        for platform, jobs in packed.items()
    ]


def matrix_outputs(text: str) -> dict[str, str]:
    """Lay out the gate's matrix outputs, on the variable's text.

    Returns:
        `legs`, the gate job's matrix; `platforms`, the matrix of calls
        for the packed tasks; `packed`, whether there is one; `rows`, every
        row but the builds', which run no test and owe the union nothing;
        `split`, whether the test or the properties leg is split;
        `test-split`, whether the test leg is; and `test-slot`.

    """
    rows = plan(load(), text, tracked(), Path())
    split = {
        str(r["leg"])
        for r in rows
        if r["leg"] in STARTS and r["task"] != f"ci:{r['leg']}"
    }
    calls = platform_calls(rows)
    return {
        "legs": matrix([r for r in rows if r["job"] not in JOBS]),
        "platforms": matrix(calls),
        "packed": json.dumps(bool(calls)),
        "rows": matrix([r for r in rows if r["job"] != "builds"]),
        "split": json.dumps(bool(split)),
        "test-split": json.dumps("test" in split),
        "test-slot": test_slot(rows),
    }


def write_plan(leg: str | None) -> int:
    """Write a plan to GITHUB_OUTPUT: a per-language leg's, else the matrix.

    Returns:
        0.

    """
    text = os.environ.get(COUNTS, "")
    file = Path(inputs.required("GITHUB_OUTPUT"))
    outputs = language_outputs(leg, text) if leg else matrix_outputs(text)
    workflow_command.assign(file, outputs)
    return 0


def deal(of: int, at: int | None) -> int:
    """Print every lint shard's lints, or write one's cache slots.

    Returns:
        0.

    """
    if at is None:
        for k, hand in enumerate(hands(lint_tasks(), of), 1):
            workflow_command.say(f"lint {k}/{of}: {' '.join(hand)}")
    else:
        file = Path(inputs.required("GITHUB_OUTPUT"))
        workflow_command.assign(file, cache_slots(at, of))
    return 0


def planned_row(entry: object) -> tuple[str, str, str, int]:
    """Read what the union needs of one row of the plan's.

    Returns:
        Its leg, its platform, its task and the task's shards.

    Raises:
        UndecodableError: one of them is missing, or is not of its kind.

    """
    row = decoded.as_object(entry, "a row")
    leg = decoded.as_str(row.get("leg"), "a row's leg")
    platform = decoded.as_str(row.get("platform"), "a row's platform")
    task = decoded.as_str(row.get("task"), "a row's task")
    of = decoded.as_int(row.get("of"), "a row's of")
    if of < 1:
        raise decoded.UndecodableError(f"a row's of is {of}, no count of shards")
    return leg, platform, task, of


def planned() -> dict[str, dict[str, int]]:
    """Read the rows the plan job laid out, as the coverage job is handed them.

    Returns:
        Each platform's tasks that run units, each with its shards.

    Raises:
        findings.RefusedError: nothing was handed, or no `rows` output of
            `plan`'s.

    """
    handed = os.environ.get(ROWS)
    if not handed:
        raise findings.RefusedError(f"{ROWS} is not set: the plan job's rows output")
    try:
        document = decoded.load_json(handed.encode())
        listed = decoded.as_object(document, "the matrix").get("include")
        rows = [planned_row(entry) for entry in decoded.as_array(listed, "include")]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=ROWS) from err
    shards: dict[str, dict[str, int]] = {}
    for leg, platform, task, of in rows:
        if leg != "lint":
            shards.setdefault(platform, {})[task] = of
    return shards


def untimed(directory: Path) -> list[str]:
    """Name every shard that ran units and left its runner no time report.

    Returns:
        One line per such shard: its task, shard and runner.

    """
    red: list[str] = []
    for path in sorted(directory.rglob(f"*{shard.RAN}")):
        doc = decoded.as_object(decoded.json_file(path), str(path))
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
    """Hold every row's shard reports to the planned rows, and to their times.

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
    red: list[str] = []
    for platform, counts in planned().items():
        reports = Path(directory) / platform
        red += [f"{platform}: {line}" for line in untimed(reports)]
        try:
            shard.hold(reports, counts)
        except ExceptionGroup as group:
            red += [f"{platform}: {refusal}" for refusal in group.exceptions]
    if red:
        raise ExceptionGroup(
            "the shards' reports", [findings.RefusedError(line) for line in red]
        )
    return 0


def installed() -> None:
    """Hold that mise is there to start.

    Raises:
        findings.RefusedError: it is not on PATH.

    """
    if shutil.which("mise") is None:
        raise findings.RefusedError("mise is not on PATH")


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed; each mode sets its own."""

    mode: str
    language: str | None
    leg: str
    task: str
    reports: str
    named: int | None
    at: int
    of: int
    first: str


def main(argv: list[str]) -> int:
    """Plan, run a row, check the union, or print the deal.

    Returns:
        The exit status: mise's for `run` and `build`, 2 for a malformed
        command line. One that starts mise with none on PATH is
        `installed`'s refusal.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-shard", description="Plan the gate's runners, and run one"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    languages: list[str] = [*LANGUAGES]
    modes.add_parser("plan", help="write the plan to GITHUB_OUTPUT").add_argument(
        "language",
        nargs="?",
        choices=languages,
        metavar="LEG",
    )
    modes.add_parser("union", help="hold every shard's share").add_argument(
        "reports", metavar="REPORTS_DIR"
    )
    dealing = modes.add_parser("deal", help="print each lint shard's hand")
    dealing.add_argument("of", type=arguments.count, metavar="OF")
    dealing.add_argument("named", nargs="?", type=arguments.count, metavar="SHARD")
    belt = modes.add_parser("belt-lints", help="run a shard's lints of belt tools")
    belt.add_argument("at", type=arguments.count, metavar="SHARD")
    belt.add_argument("of", type=arguments.count, metavar="OF")
    running = modes.add_parser("run", help="run one row")
    running.add_argument("leg", choices=LEGS)
    running.add_argument("task")
    running.add_argument("at", type=arguments.count, metavar="SHARD")
    running.add_argument("of", type=arguments.count, metavar="OF")
    running.add_argument("first", choices=("true", "false"), metavar="FIRST")
    building = modes.add_parser("build", help="pack a platform's test build")
    building.add_argument("task")
    building.add_argument("first", choices=("true", "false"), metavar="FIRST")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "plan":
        return write_plan(args.language)
    if args.mode == "union":
        return union(args.reports)
    if args.mode in {"run", "build"} and not args.task:
        parser.error("the task is empty")
    if args.mode == "build":
        installed()
        return run_row("test", args.task, "", first=args.first == "true")
    asked = args.named if args.mode == "deal" else args.at
    if asked is not None and asked > args.of:
        parser.error(f"shard {asked} is past {args.of}")
    # The lint leg's rows: a shard of the lints, and clippy alone.
    lint = args.mode == "run" and args.leg == "lint" and args.task != "ci:lint"
    if lint and (args.task, args.of) != (CLIPPY, 1):
        parser.error(f"{args.task} of {args.of} is no row of the lint leg")
    installed()
    if args.mode == "belt-lints":
        return run_belt_lints(args.at, args.of)
    if args.mode == "run":
        first = args.first == "true"
        return run(args.leg, args.task, args.at, args.of, first=first)
    return deal(args.of, args.named)
