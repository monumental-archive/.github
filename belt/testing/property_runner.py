"""Run a repository's Hypothesis properties under the belt's profile.

The runner of `test:python-properties` (the gate) and
`audit:python-properties` (the deep tests), started by
`belt python-properties` on the pytest environment's interpreter (#1332,
#2177, #2191). The profiles are the belt's
(belt/testing/property_profiles.py), so no repository sets its own bounds:

- `gate`: `derandomize=True`, so each test's examples are derived from
  the test itself and two runs execute the same examples; a bounded
  `max_examples`, no example database, no deadline.
- `audit`: a random seed, printed before anything runs and taken from
  ORG_PROPERTY_SEED when set, so a failure reproduces exactly; a larger
  `max_examples`; no example database, no deadline.
- `fuzz` and `replay`: the two halves of the audit's guided pass, below.

THE AUDIT THEN SEARCHES BY COVERAGE (#3671), whatever the random run found.
HypoFuzz, which is part of Hypothesis, runs the same files on every core
and steers by the branches each input reached (`hypothesis fuzz`). It has
no end of its own, so its session is ended at FUZZ_SECONDS
(belt/fuzz_search.py's `budget`, the one the Rust and Go searches read),
and it reports nothing: it saves each failing input in Hypothesis's example
database, in this run's scratch directory. One more pytest run, under the
`replay` profile, tries what was saved and nothing else, so its verdict is
the search's. A fuzzer that ended before its budget searched less than it
was asked to, and is red where the replay does not say why; so is one that
spent its budget before it reached a test, which saved nothing at all.

No profile has a deadline or the `too_slow` health check: both
measure wall time, and wall time on a shared runner is not a property of
the code. A determinism that depends on the machine's load is not one.

The files run under pytest, which collects Hypothesis tests natively,
with the profiles' module as a plugin
(`-p belt.testing.property_profiles`), so every xdist worker registers
the same profiles before any file is imported; Hypothesis's own
pytest options load the profile and, in the audit, the seed.

Before anything runs, the files are collected once, in this process
and with no workers, and the plugin refuses, by name, a file that holds
no Hypothesis test (a property file with no property is a check that
looks like success), and a test that restates any of the profile's four
bounds (`max_examples`, `derandomize`, `database`, `deadline`) with its
own `@settings`: the belt owns them. The refusals are read here, not
raised in the hook: under pytest-xdist the workers collect, and a
worker's error would reach the log as a crash rather than the names.
The audit also prints pytest's ten slowest tests, so its bound is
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
records (ORG_SHARD_REPORTS), the run also writes pytest's xunit1 JUnit
report beside it (`shard.recording`), each file's time for the next
deal (belt/shard_times.py). The audit runs n legs with one seed and no
stored times: its seed is random, so an earlier time says nothing.

Unsharded, the files are spread over pytest-xdist's workers (#1741):
ORG_TEST_WORKERS sets their count, at most eight by default, and 1 runs
every file in one worker process. A named shard runs on one worker:
the shards already spread the files over runners. No test runs in this
process (#2621): the launcher judges it by the findings it wrote, and a
test may write one as the thing it tests.

Usage:
  belt property-runner gate|audit FILE...

Exits 0 when every property held, 1 when one failed or a file could not
be run, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, fuzz_search, pytest_run, session, shard, workflow_command
from belt.skipped import skipped
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

EXIT_USAGE = 2
# The default worker count's ceiling, and the variable that sets it.
MAX_WORKERS = 8
WORKERS = "ORG_TEST_WORKERS"
LABELS = {"gate": "test:python-properties", "audit": "audit:python-properties"}
SEED = "ORG_PROPERTY_SEED"
# Where Hypothesis keeps what it writes, read by each process it runs in.
STORAGE = "HYPOTHESIS_STORAGE_DIRECTORY"
# The pytest plugin every run loads: the profiles and the refusals.
PLUGIN = "belt.testing.property_profiles"
# The runner a shard's report and its recorded times name
# (belt/shard_times.py's FORMATS).
REPORTED = "python-properties"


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
    named = environ.get(WORKERS)
    if named is not None and named.isdecimal() and int(named) > 0:
        return int(named)
    return min(os.cpu_count() or 1, MAX_WORKERS)


def arguments(
    profile: str,
    files: list[Path],
    *,
    seed: int | None,
    count: int | None,
    report: Path | None,
) -> list[str]:
    """Build the pytest command line one run takes.

    A collection names no count and runs in this process. A run names
    one and always goes to workers: at least one, at most a file each,
    since xdist reads `-n 0` as this process. A run that records names
    its JUnit report, xunit1, as the pytest adapter does.

    Returns:
        The arguments: every belt run's, this plugin, the profile, the
        seed, the workers, the report, then the files.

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
    if count is not None:
        args += ["-n", str(max(1, min(count, len(files))))]
    if report is not None:
        args += ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    return [*args, *(str(f) for f in files)]


def fuzzer(files: list[Path]) -> list[str]:
    """Build the command the guided pass runs.

    Returns:
        This environment's `hypothesis fuzz` over the files, on every core,
        serving no dashboard, its pytest given what every run's is.

    """
    return [
        str(Path(sys.executable).with_name("hypothesis")),
        *("fuzz", "--no-dashboard"),
        *("-n", str(os.cpu_count() or 1)),
        "--",
        *arguments("fuzz", files, seed=None, count=None, report=None),
    ]


def searched(argv: list[str], seconds: int) -> int | None:
    """Run the fuzzer until its budget is spent, and end all it started.

    HypoFuzz sets up a test's fixtures and runs none of pytest's hooks, so
    a repository's hook that clears the job's environment does not run: the
    belt's own variables, the findings record among them, are taken out
    here. The tree goes on the path because pytest imports a `-p` plugin
    before it reads `pythonpath`.

    Returns:
        None when the budget ended it, its exit status when it ended
        before.

    """
    env = {n: v for n, v in os.environ.items() if not n.startswith("ORG_")}
    env["PYTHONPATH"] = str(ROOT)
    # pytest ran in this process, and its last words can be held still.
    sys.stdout.flush()
    end = time.monotonic() + seconds
    with session.started(argv, env, None, None, None) as tool:
        while tool.running() and time.monotonic() < end:
            time.sleep(session.TICK)
        return tool.process.returncode


def guided(
    label: str,
    files: list[Path],
    count: int,
    pytest_main: Callable[[list[str]], int],
) -> int:
    """Search the files by coverage, then try every failing input it saved.

    Returns:
        0 when the search reached the tests, ran its budget and saved
        nothing that fails, 1 otherwise.

    """
    seconds = fuzz_search.budget()
    workflow_command.say(f"{label}: guided pass, {seconds}s over {len(files)} file(s)")
    ended = searched(fuzzer(files), seconds)
    workflow_command.say(f"{label}: replaying what the guided pass saved")
    status = pytest_main(
        arguments("replay", files, seed=None, count=count, report=None)
    )
    if status != 0:
        findings.finding(
            "",
            f"the guided pass's replay exited {int(status)} — commit each"
            " falsifying example above as an @example row with its fix",
        )
        return 1
    if ended is not None:
        findings.finding(
            "",
            f"the guided pass ended before its {seconds}s (exit {ended}),"
            " and no failing input it saved says why; its output is above",
        )
        return 1
    # HypoFuzz's first write, as each worker starts on its tests.
    if not (Path(os.environ[STORAGE]) / "examples").is_dir():
        findings.finding(
            "",
            f"the guided pass reached no test in its {seconds}s; its output is above",
        )
        return 1
    workflow_command.say(
        f"{label}: guided pass ran its {seconds}s, no failing input saved"
    )
    return 0


def run(
    profile: str,
    files: list[Path],
    environ: dict[str, str],
    pytest_main: Callable[[list[str]], int] = pytest.main,
) -> int:
    """Run the files under the profile, and the audit's guided pass after it.

    Returns:
        0 when every property held, 1 otherwise.

    Raises:
        findings.RefusedError: pytest could not collect the files.

    """
    label = LABELS[profile]
    seed = None
    if profile == "audit":
        given = environ.get(SEED)
        seed = (
            int(given)
            if given is not None and given.isdecimal()
            else random.getrandbits(64)
        )
        workflow_command.say(f"{label}: seed {seed} (reproduce: {SEED}={seed})")
    # Hypothesis's pytest plugin writes a patch of every failing example
    # under its storage directory, `.hypothesis` in the working tree by
    # default: outside it, so the run leaves the tree as it found it.
    os.environ[STORAGE] = tempfile.mkdtemp(prefix="org-hypothesis-")
    # And no bytecode beside the files: pytest's rewritten modules are
    # cached in `__pycache__` unless Python writes none, here and in
    # each worker it starts.
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    collected = pytest_main([
        *arguments(profile, files, seed=None, count=None, report=None),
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
    count = workers(environ)
    status = pytest_main(
        arguments(
            profile,
            files,
            seed=seed,
            count=count,
            report=shard.recording(REPORTED, ".pytest.xml"),
        )
    )
    if status == 0:
        workflow_command.say(f"{label}: {len(files)} file(s) held")
    elif seed is not None:
        findings.finding(
            "",
            f"seed {seed} — commit each falsifying example above"
            " as an @example row with its fix",
        )
    else:
        findings.finding("", f"pytest exited {int(status)}; failures above")
    failed = int(status != 0)
    if profile == "audit":
        return guided(label, files, count, pytest_main) or failed
    return failed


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
