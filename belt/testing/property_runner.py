"""Run a repository's Hypothesis properties under the belt's profile.

The runner of `test:python-properties` (the gate) and, in the deep tests,
of `audit:python-properties` and `audit:python-fuzz`, started by
`belt python-properties` on the pytest environment's interpreter (#1332,
#2177, #2191). The profiles are the belt's
(belt/testing/property_profiles.py), so no repository sets its own bounds:

- `gate`: `derandomize=True`, so each test's seed is derived from the
  test itself; a bounded `max_examples`, no example database, no
  deadline.
- `audit`: a random seed, printed before anything runs and taken from
  ORG_PROPERTY_SEED when set; a larger `max_examples`; no example
  database, no deadline.
- `fuzz`: the search by coverage, below, which needs the database.

EVERY FILE RUNS IN A PROCESS OF ITS OWN (#3780) in the gate and the audit.
Hypothesis draws some inputs from the literals of every local module its
process has loaded, so files that shared one would change each other's
inputs. What a test draws is a function of its seed, its own file and the
code that file loads, and of nothing else in the run: two runs of one tree
execute the same examples, however its files are dealt, and an audit's
failure reproduces from its seed. Each process's output is printed whole,
in the order of the files, and a file whose process fails is named once
every file has run.

THE SEARCH BY COVERAGE IS A MODE OF ITS OWN, `fuzz` (#3671, #3808).
HypoFuzz, which is part of Hypothesis, runs the files on every core and
steers by the branches each input reached (`hypothesis fuzz`). One session
holds every file, since it moves its time to the tests still finding new
behaviour among those it holds. It has no end of its own, so it is ended at
FUZZ_SECONDS, five hours where the repository names no other
(belt/fuzz_search.py's `budget`, the one the Rust and Go searches read).

It starts from what the last search left, and adds to it: the example
database, `examples` in the directory HYPOTHESIS_STORAGE_DIRECTORY names,
Hypothesis's own variable, which repo-deep-tests.yml restores before the
search and keeps after it. With the variable unset it starts from nothing,
in a scratch directory. It tries the covering inputs and the failing ones
the database holds first.

It reports nothing: it records each failing input, and each test it could
not run, in that database. The verdict is that record, and no input is
tried a second time (#3806): Hypothesis's own run looks a test that is not
parametrized up under another key than the fuzzer's, and finds nothing. A
process of its own collects the tests as the search did and reads what the
database holds for each (`recorded` in belt/testing/property_profiles.py).
A failure the fuzzer tried again and has marked fixed is none, so a kept
one is red until the code holds. A fuzzer that ended before its budget
searched less than it was asked to, and is red where the record names no
failure; so is one that spent its budget before it reached a test, which
added no entry to the database, and whose record is then not read: it would
be an earlier search's. What the fuzzer and the tests under it print is kept
in a file beside the database, and printed above those two findings alone
(#3725): a property may write to stderr for every input tried.

No profile has a deadline or the `too_slow` health check: both
measure wall time, and wall time on a shared runner is not a property of
the code. A determinism that depends on the machine's load is not one.

The files run under pytest, which collects Hypothesis tests natively,
with the profiles' module as a plugin
(`-p belt.testing.property_profiles`), so every process registers
the same profiles before any file is imported; Hypothesis's own
pytest options load the profile and, in the audit, the seed.

Before anything runs, the files are collected once, in this process
and with no workers, and the plugin refuses, by name, a file that holds
no Hypothesis test (a property file with no property is a check that
looks like success), a test that restates any of the profile's four
bounds (`max_examples`, `derandomize`, `database`, `deadline`) with its
own `@settings`: the belt owns them, and a test whose seed would hold a
memory address (#3780). The refusals are read here, not raised in the
hook: one collection names every file's, before any process starts.
The audit also prints each file's ten slowest tests, so its bound is
measured from its own log (#1631).

Every run takes the arguments every belt pytest run carries
(belt/pytest_run.py, #2401): the belt's delivered configuration with
`-c` (`mise/pytest.toml`, #2177) and its root the working directory.
The runner alone adds the tree the belt package sits in to each
process's path (pytest's `pythonpath`), for its own plugin, which
pytest imports by name (`-p belt.testing.property_profiles`): a
property file itself imports Hypothesis's `given`, never the belt's
(#2706).

ORG_SHARD=k/n (1 <= k <= n, the one variable every belt adapter reads,
belt/shard.py, #2160) takes one shard of the files (#1631): shard k's
hand of the belt's one deal (`shard.dealt`, #2664), longest first by
the times the default branch's last push kept, a count deal where it
kept none. Unset, or 1/1, is every file, as given. A value that is not
k/n is refused by name; a shard that holds no file says so and exits 0.
A shard reports the files it chose from and the ones it kept, and the
gate holds the union of every shard's to the whole list. Where the row
records (ORG_SHARD_REPORTS), each process writes pytest's xunit1 JUnit
report, and what each says its file took is kept as one report beside
the shard's (`shard.recording`), for the next deal
(belt/shard_times.py). The audit runs n legs with one seed and no
stored times: its seed is random, so an earlier time says nothing.

Unsharded, as many processes run at once as there are workers (#1741):
ORG_TEST_WORKERS sets their count, at most eight by default, and 1 runs
the files in turn. A named shard has one worker: the shards already
spread the files over runners. No test runs in this process (#2621): the
launcher judges it by the findings it wrote, and a test may write one as
the thing it tests.

Usage:
  belt property-runner gate|audit|fuzz FILE...

Exits 0 when every property held, 1 when one failed or a file could not
be run, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import html
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    fuzz_search,
    property_seed,
    pytest_run,
    session,
    shard,
    shard_times,
    workflow_command,
)
from belt.no_repository import NO_REPOSITORY
from belt.skipped import skipped
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

EXIT_USAGE = 2
# The default worker count's ceiling, and the variable that sets it.
MAX_WORKERS = 8
WORKERS = "ORG_TEST_WORKERS"
LABELS = {
    "gate": "test:python-properties",
    "audit": "audit:python-properties",
    "fuzz": "audit:python-fuzz",
}
# Every seed the audit draws is below this.
SEED_BOUND = 2**64
# Where Hypothesis keeps what it writes, read by each process it runs in.
STORAGE = "HYPOTHESIS_STORAGE_DIRECTORY"
# The pytest plugin every run loads: the profiles and the refusals.
PLUGIN = "belt.testing.property_profiles"
# The runner a shard's report and its recorded times name
# (belt/shard_times.py's FORMATS).
REPORTED = "python-properties"
# pytest over its arguments, with the belt's tree, its first argument, on the
# path: pytest imports a `-p` plugin before it reads `pythonpath`. Not
# PYTHONPATH, which every process a repository's test starts would inherit.
STARTS = (
    "import sys; sys.path.insert(0, sys.argv.pop(1));"
    " import pytest; sys.exit(pytest.main())"
)
# The plugin's reader of a search's record, over its own arguments.
READS = f"import sys; from {PLUGIN} import record; record(*sys.argv[1:])"
# What is said of each kind of thing that record holds.
SAID = {
    "input": (
        "the search found an input that fails it — commit it as an @example row with"
        " its fix:"
    ),
    "choices": (
        "the search found an input that fails it, and ended before it saved its"
        " account, only the choices that make it — the next search tries it again:"
    ),
    "unrun": "the search could not run it:",
}


def refused() -> list[str]:
    """Read what the last collection's plugin refused.

    The plugin is read from the modules pytest imported, never imported
    here: one imported before pytest starts is a module pytest's
    assertion rewriting missed, which `filterwarnings = error` reds.

    Returns:
        The plugin's refusals, one line each; none when no collection
        loaded it.

    """
    plugin = sys.modules.get(PLUGIN)
    lines: object = getattr(plugin, "REFUSED", None)
    return [str(line) for line in lines] if isinstance(lines, list) else []


def workers(environ: dict[str, str]) -> int:
    """Count the workers the files are spread over.

    Returns:
        ORG_TEST_WORKERS when it is a positive number, else the cores,
        at most eight.

    """
    named = shard.number(environ.get(WORKERS))
    return named or min(os.cpu_count() or 1, MAX_WORKERS)


def arguments(
    profile: str,
    files: list[Path],
    *,
    seed: int | None,
    report: Path | None,
) -> list[str]:
    """Build the pytest command line one run takes.

    A run that records names its JUnit report, xunit1, as the pytest
    adapter does.

    Returns:
        The arguments: every belt run's, this plugin, the profile, the
        seed, the report, then the files.

    """
    args = [
        *pytest_run.arguments(),
        *("-o", f"pythonpath={ROOT}"),
        *("-p", PLUGIN),
        f"--hypothesis-profile={profile}",
        "-q",
    ]
    if seed is not None:
        args += [f"--hypothesis-seed={seed}", "--durations=10"]
    if report is not None:
        args += ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    return [*args, *(str(f) for f in files)]


def fuzzer(files: list[Path]) -> list[str]:
    """Build the command the search by coverage runs.

    Returns:
        This environment's `hypothesis fuzz` over the files, on every core,
        serving no dashboard, its pytest given what every run's is.

    """
    return [
        str(Path(sys.executable).with_name("hypothesis")),
        *("fuzz", "--no-dashboard"),
        *("-n", str(os.cpu_count() or 1)),
        "--",
        *arguments("fuzz", files, seed=None, report=None),
    ]


def environment() -> dict[str, str]:
    """Give what the search runs in, and the reading of its record.

    HypoFuzz sets up a test's fixtures and runs none of pytest's hooks, so
    a repository's hook that clears the job's environment does not run: the
    belt's own variables, the findings record among them, are taken out
    here. The tree goes on the path because pytest imports a `-p` plugin
    before it reads `pythonpath`.

    Returns:
        This process's environment, so changed.

    """
    env = {n: v for n, v in os.environ.items() if not n.startswith("ORG_")}
    return env | {"PYTHONPATH": str(ROOT)}


def searched(argv: list[str], seconds: int, output: Path) -> int | None:
    """Run the fuzzer until its budget is spent, and end all it started.

    All that it and the tests under it print goes to `output`.

    Returns:
        None when the budget ended it, its exit status when it ended
        before.

    """
    end = time.monotonic() + seconds
    with session.started(argv, environment(), None, None, output) as tool:
        while tool.running() and time.monotonic() < end:
            time.sleep(session.TICK)
        return tool.process.returncode


def found(files: list[Path], record: Path) -> int:
    """Write what the search recorded against each test as its finding.

    The plugin writes the facts to `record` as JSON, from a process of its
    own: it collects the tests, and no test file is imported into this one.
    `-P` keeps the working directory off the path, as the fuzzer's own
    command has it.

    Returns:
        How many findings were written.

    Raises:
        findings.RefusedError: the record could not be read.

    """
    args = arguments("fuzz", files, seed=None, report=None)
    done = subprocess.run(
        [sys.executable, "-P", "-c", READS, str(record), *args],
        env=environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"the search's record could not be read (exit {done.returncode}):",
            decoded.lines(decoded.shown_text(done.stdout)),
        )
    facts = decoded.as_array(decoded.json_file(record), "the record")
    for each in facts:
        parts = decoded.as_array(each, "a fact")
        test, kind, told = (decoded.as_str(part, "a fact's part") for part in parts)
        findings.finding(test, SAID[kind], decoded.lines(told))
    return len(facts)


def entries(database: Path) -> set[Path]:
    """List what an example database holds: a directory a key, a file an entry.

    Returns:
        Each entry's file; none where there is no database.

    """
    return set(database.glob("*/*"))


def guided(label: str, files: list[Path]) -> int:
    """Search the files by coverage, then read what the search recorded.

    What the search printed is shown where it searched less than it was
    asked to and its record does not say why, above the finding.

    Returns:
        0 when the search reached the tests, ran its budget and recorded
        no failure, 1 otherwise.

    """
    seconds = fuzz_search.budget()
    workflow_command.say(f"{label}: {seconds}s over {len(files)} file(s)")
    storage = Path(os.environ[STORAGE])
    storage.mkdir(parents=True, exist_ok=True)
    output = storage / "fuzzer.log"
    before = entries(storage / "examples")
    ended = searched(fuzzer(files), seconds, output)
    # Each worker adds who it is, new in every run, as it starts on its tests.
    reached = not entries(storage / "examples") <= before
    if reached and found(files, storage / "recorded.json"):
        return 1
    if ended is not None:
        short = (
            f"ended before its {seconds}s (exit {ended}),"
            " and no failing input it saved says why"
        )
    elif not reached:
        short = f"reached no test in its {seconds}s"
    else:
        workflow_command.say(f"{label}: ran its {seconds}s, no failing input saved")
        return 0
    workflow_command.say_lines(decoded.shown_text(output.read_bytes()))
    findings.finding("", f"the search {short}; its output is above")
    return 1


def alone(argv: list[str]) -> tuple[int, str]:
    """Run pytest in a process of its own, started as this one was.

    It reads none of Python's own variables, so it is told what the run's
    environment says: to write no bytecode.

    Returns:
        Its exit status, a signal's number negated where one ended it,
        and all it printed.

    """
    done = subprocess.run(
        [sys.executable, "-I", "-B", "-c", STARTS, str(ROOT), *argv],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return done.returncode, decoded.shown_text(done.stdout)


def join(reports: list[Path], out: Path) -> None:
    """Keep the time each process's JUnit report gives its file, as one report.

    A process that died wrote none, and its file keeps its earlier time.
    """
    times: shard_times.Times = {}
    for report in reports:
        if report.is_file():
            times |= shard_times.pytest_report(report)
    cases = [
        f'<testcase file="{html.escape(file)}" time="{seconds}"/>'
        for file, seconds in times.items()
    ]
    out.write_text(f"<testsuites>{''.join(cases)}</testsuites>")


def each(profile: str, files: list[Path], *, seed: int | None, count: int) -> bool:
    """Run every file in a process of its own, `count` of them at once.

    Returns:
        True when every file's process exited 0; each that did not is a
        finding, by name, once all have run.

    """
    recorded = shard.recording(REPORTED, ".pytest.xml")
    red: list[tuple[Path, int]] = []
    with (
        tempfile.TemporaryDirectory(prefix="org-properties-") as scratch,
        ThreadPoolExecutor(count) as pool,
    ):
        reports = [Path(scratch) / f"{i}.xml" for i in range(len(files))]
        commands = [
            arguments(
                profile,
                [file],
                seed=seed,
                report=report if recorded else None,
            )
            for file, report in zip(files, reports, strict=True)
        ]
        runs = pool.map(alone, commands)
        for file, (status, said) in zip(files, runs, strict=True):
            workflow_command.say_lines(said)
            if status != 0:
                red.append((file, status))
        if recorded:
            join(reports, recorded)
    for file, status in red:
        findings.finding(str(file), f"pytest exited {status}; its output is above")
    return not red


def run(
    profile: str,
    files: list[Path],
    environ: dict[str, str],
    pytest_main: Callable[[list[str]], int] = pytest.main,
) -> int:
    """Run the files under the profile, or search them under `fuzz`.

    Returns:
        0 when every property held, 1 otherwise. A malformed seed is a
        refusal.

    Raises:
        findings.RefusedError: pytest could not collect the files.

    """
    label = LABELS[profile]
    seed = None
    if profile == "audit":
        seed = property_seed.read(environ, SEED_BOUND)
        workflow_command.say(
            f"{label}: seed {seed} (reproduce: ORG_PROPERTY_SEED={seed})"
        )
    # Hypothesis's pytest plugin writes a patch of every failing example
    # under its storage directory, `.hypothesis` in the working tree by
    # default: outside it, so the run leaves the tree as it found it. Only
    # the search starts from what an earlier run left, where one is named.
    if profile != "fuzz" or not os.environ.get(STORAGE):
        os.environ[STORAGE] = tempfile.mkdtemp(prefix="org-hypothesis-")
    # And no bytecode beside the files: pytest's rewritten modules are
    # cached in `__pycache__` unless Python writes none, here and in
    # each process a test or the search starts.
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    # Nor a repository in git's variables (#3943): a test's file is imported
    # here to be collected, and run in the processes that inherit this.
    os.environ.update(NO_REPOSITORY)
    collected = pytest_main([
        *arguments(profile, files, seed=None, report=None),
        "--collect-only",
        "-q",
    ])
    said = refused()
    for line in said:
        findings.finding("", line)
    if said:
        return 1
    if collected != 0:
        raise findings.RefusedError(
            f"pytest could not collect the files (exit {collected})"
        )
    if profile == "fuzz":
        return guided(label, files)
    held = each(profile, files, seed=seed, count=workers(environ))
    if held:
        workflow_command.say(f"{label}: {len(files)} file(s) held")
    elif seed is not None:
        findings.finding(
            "",
            f"seed {seed} — commit each falsifying example above"
            " as an @example row with its fix",
        )
    return int(not held)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str
    files: list[str]


def main(argv: list[str]) -> int:
    """Read the profile name and the files, and run this shard's.

    Returns:
        The run's exit status.

    Raises:
        findings.RefusedError: ORG_SHARD names no shard, a usage
            error's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt property-runner", description="Run the property files"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode, label in LABELS.items():
        modes.add_parser(mode, help=f"as {label}").add_argument(
            "files", nargs="+", metavar="FILE"
        )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    label = LABELS[args.mode]
    files = [Path(a) for a in args.files]
    try:
        named = shard.parse(os.environ.get(shard.VARIABLE, ""))
    except findings.RefusedError as bad:
        raise findings.RefusedError(str(bad), bad.detail, status=EXIT_USAGE) from bad
    chosen = files
    environ = dict(os.environ)
    if named is not None and named != (1, 1):
        k, n = named
        # A unit is named one way: as the shard reports it and pytest's
        # JUnit report records it, so a stored time finds its file.
        every = sorted(str(f) for f in files)
        mine = shard.dealt(every, k, n)
        shard.report(REPORTED, label, every, mine)
        if not mine:
            return skipped(f"shard {k}/{n} holds none of the {len(files)} file(s)")
        workflow_command.say(
            f"{label}: shard {k}/{n}, {len(mine)} of {len(files)} file(s)"
        )
        chosen = [Path(f) for f in mine]
        # A named shard is one runner's share: it runs on one worker.
        # Unsharded (or 1/1), the run fans out over the machine's workers.
        environ[WORKERS] = "1"
    return run(args.mode, chosen, environ)
