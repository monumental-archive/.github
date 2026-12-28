"""One shard's name, what it ran, and the union of every shard (#2160).

A gate row that runs one share of a task names it in one variable,
ORG_SHARD=k/n (1 <= k <= n), whatever runs the task: the belt's test
runner, the property runners, or a runner `measured` hands the share to
in that runner's own terms (vitest's sequencer, a profile of
nextest's, a share of pytest's files or of `go test`'s packages).
Unset, or 1/1, a runner runs everything, exactly as a laptop's `mise
run ci` does.

    k, n = shard.read() or (1, 1)

ONE NAME, ONE READER (#2199). Every variable that names a shard names it
so, and this module is the only code that reads one: `parse` takes the
variable's name (ORG_SHARD by default), so a refusal names the variable
that was read, and `read` reads ORG_SHARD. A bash caller asks
`belt shard name <VARIABLE>`, which prints `k n` (`1 1` when the
variable is unset or empty), or refuses with exit 2 when it is
malformed. A tool that counts shards some
other way (cargo-mutants from 0) is handed its own terms at the one
place the caller gives it the shard.

EACH SHARD SAYS WHAT IT RAN. A runner that takes a share calls
`report(runner, scope, population, ran)`: the whole population it chose
from (files, packages, tests, shares of a run) and the items it kept.
Where ORG_SHARD_REPORTS names a directory, the report is one JSON file
there, `<stem>.ran.json`, its stem named for the row's task
(ORG_SHARD_TASK), the shard, the runner and its process, so two runners
in one row, or one runner called twice, never overwrite each other.
Unset, nothing is written: a laptop has no union to check. A runner that
deals by time records each unit's beside it, `<stem>.<format>`
(`recording`), in the runner's own report (belt/shard_times.py reads
each; #2664).

A TEST ROW TIMES ITS RUST TESTS, SHARDED OR NOT (#3466). Where
ORG_TEST_TIMES names a directory, `measured` has each test of a nextest
run started through `belt limited`, which writes the CPU and the clock
time it took to `<stem>.times.jsonl` there (`timing`). The gate names one
on the default branch's push alone, whose times are the ones kept, so no
pull request pays for the measuring.

EACH SHARD DEALS BY MEASURED TIME (#2664). `deal(units, n, times)` is
the one deal: longest first, each unit to the least-loaded shard, the
lowest shard number on a tie. A unit with no time costs the mean of the
known ones; with none known every unit costs 1, a count deal. Units the
caller names `seated` are dealt before the rest, by name, one to a shard
in turn, so no time moves one (#3465): the lints that build, each where
its build is kept (belt/gate_shard.py). A
runner deals its own population through `dealt`, which refuses an empty
one: a listing that names no unit is not a suite with nothing in it
(#3074). The TypeScript property runner alone deals no units: each of
its shards runs every file at a share of the runs (#3057).
ORG_SHARD_TIMES names the file the default branch's last push kept,
`{task: {unit: seconds}}` (`times`); every row of a run reads the same
file, so every shard computes the same deal.

THE UNION IS THE POPULATION. `belt shard union <dir> <task>=<n> …` reads
every report the rows kept and is red, by name, unless for every task
planned with n shards, every runner and scope it reported:

- every shard 1..n reported, each with the same population;
- every item of the population ran on exactly one shard: none dropped,
  none repeated, none that is not in the population.

A task planned with n > 1 that reported nothing at all is red too: its
command ran no runner that takes a share, so every shard ran all of it.
This is the rule the lint deal already keeps by construction.

stdlib only.
"""

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings

if TYPE_CHECKING:
    from collections.abc import Collection

VARIABLE = "ORG_SHARD"
REPORTS = "ORG_SHARD_REPORTS"
TASK = "ORG_SHARD_TASK"
TIMES = "ORG_SHARD_TIMES"
TEST_TIMES = "ORG_TEST_TIMES"
# A shard's report of what it ran: `<stem>.ran.json`.
RAN = ".ran.json"
# A row's own times of its Rust tests, a line for each: `<stem>.times.jsonl`.
TIMED = ".times.jsonl"
FORM = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")


def parse(raw: str, variable: str = VARIABLE) -> tuple[int, int] | None:
    """Read a shard's name, as the variable `variable` holds it.

    Returns:
        (k, n), or None for an empty name.

    Raises:
        findings.RefusedError: the name is not k/n with 1 <= k <= n.

    """
    text = raw.strip()
    if not text:
        return None
    found = FORM.fullmatch(text)
    if found is None or int(found[1]) > int(found[2]):
        raise findings.RefusedError(
            f"{variable}={raw!r} is not a shard (k/n, 1 <= k <= n)"
        )
    return int(found[1]), int(found[2])


def read() -> tuple[int, int] | None:
    """Read this process's shard from ORG_SHARD.

    Returns:
        (k, n), or None when the run is not sharded (unset, empty or 1/1);
        a malformed variable is `parse`'s refusal.

    """
    named = parse(os.environ.get(VARIABLE, ""))
    return None if named is None or named == (1, 1) else named


def numbers(n: int) -> str:
    """List the shards of n, as a workflow's matrix takes them (#2199).

    Returns:
        1 to n as a JSON list, empty where n is 0.

    """
    named: list[int] = list(range(1, n + 1))
    return json.dumps(named)


def slug(text: str) -> str:
    """Make a name safe for a file name.

    Returns:
        The text with every character outside [A-Za-z0-9._-] as `_`.

    """
    return re.sub(r"[^A-Za-z0-9._-]", "_", text) or "_"


def row_file(where: str, named: tuple[int, int], runner: str, suffix: str) -> Path:
    """Name a file one runner of a row writes.

    The stem is the row's task, the shard, the runner and this process,
    which a runner `measured` becomes keeps.

    Returns:
        `<where>/<stem><suffix>`, its directory made.

    """
    k, n = named
    task = os.environ.get(TASK, "")
    out = Path(where)
    out.mkdir(parents=True, exist_ok=True)
    return out / f"{slug(task)}.{k}-of-{n}.{slug(runner)}.{os.getpid()}{suffix}"


def timing(runner: str) -> Path | None:
    """Name the file that takes this row's times of its tests (#3466).

    Returns:
        `<ORG_TEST_TIMES>/<stem>.times.jsonl`, or None where the variable is
        unset or empty.

    """
    where = os.environ.get(TEST_TIMES)
    return row_file(where, read() or (1, 1), runner, TIMED) if where else None


def recording(runner: str, suffix: str) -> Path | None:
    """Name the file this shard's runner writes beside its report.

    Returns:
        `<ORG_SHARD_REPORTS>/<stem><suffix>`, or None where nothing is
        recorded: no directory named, or no shard.

    """
    where = os.environ.get(REPORTS)
    named = read()
    if not where or named is None:
        return None
    return row_file(where, named, runner, suffix)


def report(runner: str, scope: str, population: list[str], ran: list[str]) -> None:
    """Write what this shard ran, where ORG_SHARD_REPORTS names a directory."""
    path = recording(runner, RAN)
    named = read()
    if path is None or named is None:
        return
    k, n = named
    body = {
        "task": os.environ.get(TASK, ""),
        "runner": runner,
        "scope": scope,
        "shard": k,
        "of": n,
        "population": sorted(population),
        "ran": sorted(ran),
    }
    path.write_text(json.dumps(body))


def stored(path: Path) -> dict[str, dict[str, float]]:
    """Read the times the default branch kept, where it kept any.

    The file is read strictly: a shape other than this is refused, by
    name, as decoded.py refuses it.

    Returns:
        `{task: {unit: seconds}}`; none where the file is not there.

    """
    if not path.is_file():
        return {}
    doc = decoded.as_object(decoded.json_file(path), str(path))
    return {
        task: {
            unit: decoded.as_number(seconds, f"{path}: {task}: {unit}")
            for unit, seconds in decoded.as_object(table, f"{path}: {task}").items()
        }
        for task, table in doc.items()
    }


def times(task: str) -> dict[str, float]:
    """Read one task's stored times, from the file ORG_SHARD_TIMES names.

    Returns:
        Each unit's seconds; none where the variable is unset or empty,
        or names no file: the default branch has kept none yet.

    """
    where = os.environ.get(TIMES)
    return stored(Path(where)).get(task, {}) if where else {}


def deal(
    units: list[str],
    n: int,
    measured: dict[str, float],
    seated: Collection[str] = (),
) -> list[list[str]]:
    """Deal units over n shards, longest first, to the least-loaded shard.

    Those of `seated` are dealt before the rest, one to a shard in turn:
    their shards depend on their names and n alone, never on a time
    (#3465).

    A unit with no time costs the mean of the known ones; with none
    known every unit costs 1, so the deal is a count deal. Ties go by
    name, then by the lowest shard number: every shard computes the
    whole deal and keeps its own.

    Returns:
        Each shard's units, shard 1 first, each list sorted by name.

    """
    known = [measured[u] for u in units if u in measured]
    mean = (
        sum(known) / len(known)
        if known
        else 1.0  # pragma: no mutate -- every unit then costs this same amount, and any amount above 0 deals them alike
    )
    cost = {u: measured.get(u, mean) for u in units}
    hands: list[list[str]] = [[] for _ in range(n)]
    loads = [0.0] * n  # pragma: no mutate -- loads are compared only with each other
    for turn, unit in enumerate(sorted(u for u in units if u in seated)):
        hands[turn % n].append(unit)
        loads[turn % n] += cost[unit]
    rest = sorted(u for u in units if u not in seated)
    # Longest first; a stable sort keeps equal costs in name order.
    for unit in sorted(rest, key=cost.__getitem__, reverse=True):
        # `index(min(...))` takes the first of equal loads: the lowest shard.
        at = loads.index(min(loads))
        hands[at].append(unit)
        loads[at] += cost[unit]
    return [sorted(hand) for hand in hands]


type Key = tuple[str, str, str]


def dealt(units: list[str], k: int, n: int) -> list[str]:
    """Deal a row's task's units by its stored times, and keep shard k's.

    Returns:
        Shard k's units, sorted.

    Raises:
        findings.RefusedError: there is no unit to deal.

    """
    if not units:
        raise findings.RefusedError(
            f"the runner listed no unit to deal over {n} shards"
        )
    return deal(units, n, times(os.environ.get(TASK, "")))[k - 1]


def load(directory: Path) -> list[dict[str, object]]:
    """Read every report in a directory, at any depth.

    Returns:
        The reports, in file-name order.

    """
    return [
        decoded.as_object(decoded.json_file(path), str(path))
        for path in sorted(directory.rglob(f"*{RAN}"))
    ]


def union(reports: list[dict[str, object]], planned: dict[str, int]) -> list[str]:
    """Hold every planned task's shards to their population.

    Returns:
        One line per defect, empty when every union is whole.

    """
    groups: dict[Key, dict[int, list[dict[str, object]]]] = {}
    for doc in reports:
        task = decoded.as_str(doc.get("task"), "task")
        runner = decoded.as_str(doc.get("runner"), "runner")
        scope = decoded.as_str(doc.get("scope"), "scope")
        k = decoded.as_int(doc.get("shard"), "shard")
        groups.setdefault((task, runner, scope), {}).setdefault(k, []).append(doc)
    red: list[str] = []
    for task, n in sorted(planned.items()):
        if n > 1 and not any(key[0] == task for key in groups):
            red.append(
                f"{task}: planned on {n} shards, and no shard reported what it"
                " ran: its command runs no runner that takes a share"
            )
    for (task, runner, scope), shards in sorted(groups.items()):
        name = f"{task}: {runner} ({scope})" if scope else f"{task}: {runner}"
        planned_n = planned.get(task)
        if planned_n is None:
            red.append(f"{name}: reported by a task the plan did not shard")
            continue
        red += whole(name, planned_n, shards)
    return red


def whole(name: str, n: int, shards: dict[int, list[dict[str, object]]]) -> list[str]:
    """Hold one runner's shards of one task to its population.

    Returns:
        One line per defect.

    """
    red: list[str] = []
    missing = [k for k in range(1, n + 1) if k not in shards]
    if missing:
        red.append(
            f"{name}: shard(s) {', '.join(map(str, missing))} of {n} reported nothing"
        )
    populations: set[tuple[str, ...]] = set()
    ran: Counter[str] = Counter()
    for docs in shards.values():
        for doc in docs:
            if decoded.as_int(doc.get("of"), "of") != n:
                red.append(f"{name}: a shard named itself of {doc.get('of')}, not {n}")
            listed = decoded.as_array(doc.get("population"), "population")
            populations.add(tuple(decoded.as_str(p, "population") for p in listed))
            ran.update(
                decoded.as_str(r, "ran")
                for r in decoded.as_array(doc.get("ran"), "ran")
            )
    if len(populations) > 1:
        red.append(
            f"{name}: the shards chose from {len(populations)} different populations"
        )
        return red
    (chosen,) = populations
    population = set(chosen)
    dropped = sorted(population - set(ran))
    repeated = sorted(item for item, count in ran.items() if count > 1)
    foreign = sorted(set(ran) - population)
    if dropped:
        red.append(f"{name}: ran on no shard: {', '.join(dropped)}")
    if repeated:
        red.append(f"{name}: ran on more than one shard: {', '.join(repeated)}")
    if foreign:
        red.append(f"{name}: ran but is not in the population: {', '.join(foreign)}")
    return red


def planned(text: str) -> tuple[str, int]:
    """Read one `<task>=<shards>` argument.

    Returns:
        The task and its count.

    Raises:
        ArgumentTypeError: it is not that shape, or the count is no
            positive whole number.

    """
    task, _, shards = text.rpartition("=")
    if not task or not shards.isdecimal() or int(shards) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not <task>=<shards>")
    return task, int(shards)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str
    directory: str
    counts: list[tuple[str, int]]
    variable: str


def name(variable: str) -> int:
    """Print the shard a variable names, `k n`, for a bash caller.

    Returns:
        0, printing `1 1` when the variable is unset or empty.

    Raises:
        findings.RefusedError: the variable is malformed, a usage error.

    """
    try:
        named = parse(os.environ.get(variable, ""), variable)
    except findings.RefusedError as err:
        raise findings.RefusedError(str(err), status=2) from err
    k, n = named or (1, 1)
    print(f"{k} {n}")
    return 0


def main(argv: list[str]) -> int:
    """Check the union of every shard's report, or read a shard's name.

    Returns:
        0 when every planned task's shards are its whole population, or
        the name is read; 2 for a malformed command line.

    Raises:
        ExceptionGroup: a refusal per defect of the union, each status 1.

    """
    parser = argparse.ArgumentParser(
        prog="belt shard",
        description="Read a shard; hold every shard's share to its population",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    union_ = modes.add_parser("union", help="hold the shards' reports")
    union_.add_argument("directory", metavar="REPORTS_DIR")
    union_.add_argument("counts", nargs="*", type=planned, metavar="TASK=SHARDS")
    name_ = modes.add_parser("name", help="print the shard a variable names, `k n`")
    name_.add_argument("variable", metavar="VARIABLE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "name":
        return name(args.variable)
    directory, counts = args.directory, dict(args.counts)
    red = union(load(Path(directory)), counts)
    if red:
        raise ExceptionGroup(
            "a shard's share is not its population",
            [findings.RefusedError(line) for line in red],
        )
    sharded = sorted(t for t, n in counts.items() if n > 1)
    named = ", ".join(sharded) or "none sharded"
    print(f"shard: every shard's share is its whole population: {named}")
    return 0
