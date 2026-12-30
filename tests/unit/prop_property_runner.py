"""belt.testing.property_runner, as properties (#1696, #2177).

The example rows over the runner and its stand-in pytest are
`test_property_runner.py`'s; these are the properties.

- Judgment (J): a run holds only where the collection and every file's
  own process did, and the audit's seed is the one given or a fresh one,
  said, or refused before anything runs (#3663, #3774). A search holds
  only where it ran its budget, added to its database and recorded no
  failure, whatever an earlier search left there (#3808).
- Refusal (R): any argument list that names no profile and a file is
  a usage error, exit 2, never a traceback.
- Invariance (V): for any n, the shards 1/n to n/n partition the files:
  every file in exactly one, whatever order the files were listed in
  (#1631); a named shard runs on one worker.
- Invariance (V): the one report a shard keeps gives each file the time
  its own process reported, whatever the file is named (#3780).
"""

from __future__ import annotations

import contextlib
import dataclasses
import html
import io
import json
import os
import re
import sys
import tempfile
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    decoded,
    findings,
    launcher,
    property_seed,
    session,
    shard,
    shard_times,
    tree,
)
from belt.testing import property_runner
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


def recorder(
    seen: list[tuple[list[Path], dict[str, str]]],
) -> Callable[[str, list[Path], dict[str, str]], int]:
    """Stand in for the run itself, recording what each call was handed.

    Returns:
        The stand-in: it appends its files and environment to `seen`.

    """

    def record(profile: str, files: list[Path], environ: dict[str, str]) -> int:
        del profile
        seen.append((files, environ))
        return 0

    return record


def nothing_run(profile: str, files: list[Path], environ: dict[str, str]) -> int:
    """Stand in for the run itself, running nothing.

    Returns:
        0, as a run that held.

    """
    del profile, files, environ
    return 0


def sharded(spec: str) -> bool:
    """Tell whether a value names a shard, or tries to.

    Returns:
        False for empty and 1/1, which leave the run unsharded.

    """
    return spec not in {"", "1/1"}


# The command line every run takes, each part drawn there or left out.
@given(
    profile=st.sampled_from(sorted(property_runner.LABELS)),
    files=st.integers(1, 6),
    seed=st.none() | st.integers(0, 2**64),
    report=st.none() | st.just(Path("reports/x.pytest.xml")),
)
def test_every_run_takes_the_belt_config_and_its_plugin(
    *,
    profile: str,
    files: int,
    seed: int | None,
    report: Path | None,
) -> None:
    """The belt's own arguments, then a seed and a report where named."""
    names = [Path(f"prop_{i}.py") for i in range(files)]
    argv = property_runner.arguments(profile, names, seed=seed, report=report)
    assert argv[:6] == [
        "-c",
        str(tree.MISE / "pytest.toml"),
        "--rootdir",
        str(Path.cwd()),
        "-o",
        f"pythonpath={tree.ROOT}",
    ]
    assert argv[6:8] == ["-p", property_runner.PLUGIN]
    want = [f"--hypothesis-profile={profile}", "-q"]
    if seed is not None:
        want += [f"--hypothesis-seed={seed}", "--durations=10"]
    if report is not None:
        want += ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    assert argv[8:] == [*want, *(str(name) for name in names)]


class Plugin(types.ModuleType):
    """The plugin as the runner reads it after a collection: its refusals."""

    def __init__(self, refused: list[str]) -> None:
        """Hold what the collection refused."""
        super().__init__(property_runner.PLUGIN)
        self.REFUSED = refused


# More digits than Python reads as a number.
LONG = "1" * 4301
LINE = st.from_regex(r"[a-z]{1,4}\.py: [a-z]{1,8}", fullmatch=True)


class Fuzzer:
    """HypoFuzz as the runner starts it: it ends by itself, or never."""

    def __init__(self, at: int | None, status: int, *, saves: bool) -> None:
        """Hold the second it ends at, if any, its status then, and if it saves."""
        self.at = at
        self.status = status
        self.saves = saves
        self.now = 0
        self.argv: list[str] = []
        self.env: dict[str, str] = {}

    @property
    def process(self) -> Fuzzer:
        """Stand in for the process a session holds."""
        return self

    @property
    def returncode(self) -> int | None:
        """Read its status, None while it runs."""
        return None if self.running() else self.status

    def running(self) -> bool:
        """Say whether it still runs.

        Returns:
            True until its second comes.

        """
        return self.at is None or self.now < self.at

    def clock(self) -> float:
        """Read the row's own clock.

        Returns:
            The seconds waited.

        """
        return float(self.now)

    def wait(self, seconds: float) -> None:
        """Let a second pass, however short the wait asked for."""
        del seconds
        self.now += 1

    @contextlib.contextmanager
    def started(
        self,
        argv: list[str],
        env: dict[str, str],
        cwd: None,
        cap: None,
        output: Path,
    ) -> Generator[Fuzzer]:
        """Stand in for the session a tool is started in, writing its output.

        Yields:
            The fuzzer, running.

        """
        del cwd, cap
        self.argv, self.env = argv, env
        output.write_bytes(b"drawn \xff\n")
        if self.saves:
            entry = Path(env[property_runner.STORAGE], "examples/key/new")
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.touch()
        yield self


@dataclasses.dataclass(frozen=True)
class Said:
    """What each part of a run answers."""

    refused: list[str]
    # The statuses of the collection and of the reading of the search's record.
    collected: int
    read: int
    # What that record holds: the test, the kind of thing, and its words.
    recorded: list[tuple[str, str, str]]
    # How each file's own process ends, and what it prints.
    ran: list[tuple[int, bytes]]
    # Whether the row keeps the files' times, and how many run at once.
    timed: bool
    workers: int
    # When the fuzzer ends by itself, if it does, how, and what it saved.
    fuzzed: int | None
    ends: int
    saved: bool
    # Whether the search is given a database an earlier one left.
    kept: bool


TEST = st.from_regex(r"prop_[a-z]{1,3}\.py::test_[a-z]{1,3}", fullmatch=True)
STATUS = st.sampled_from([0, 0, 0, 1, 5])
SECONDS = 3
PROCESS = st.tuples(STATUS | st.just(-9), st.sampled_from([b"", b"said\n", b"\xff\n"]))
SAID = st.builds(
    Said,
    refused=st.just(list[str]()) | st.lists(LINE, max_size=2),
    collected=STATUS,
    read=STATUS,
    recorded=st.lists(
        st.tuples(
            TEST,
            st.sampled_from([*property_runner.SAID]),
            st.sampled_from(["", "a\n", "a\nb"]),
        ),
        max_size=2,
    ),
    ran=st.lists(PROCESS, min_size=1, max_size=3),
    timed=st.booleans(),
    workers=st.integers(1, 3),
    fuzzed=st.none() | st.integers(0, 2 * SECONDS),
    ends=st.sampled_from([0, 7]),
    saved=st.sampled_from([True, True, False]),
    kept=st.booleans(),
)
HELD = Said(
    refused=[],
    collected=0,
    read=0,
    recorded=[],
    ran=[(0, b"")],
    timed=False,
    workers=1,
    fuzzed=None,
    ends=0,
    saved=True,
    kept=False,
)
FOUND = ("prop_x.py::test_x", "input", "n=1")


@dataclasses.dataclass(frozen=True)
class Did:
    """What a run did: how it ended, and each thing it started."""

    done: Ended
    # The command lines pytest was given in this process, and each file's own.
    here: list[list[str]]
    alone: dict[str, list[str]]
    # What the search's record was read with, once it was.
    reads: list[list[str]]
    # How many of those ran at once, for each pool made.
    pools: list[int]
    fuzzer: Fuzzer
    # The time kept for each file, where a report was.
    times: dict[str, float] | None


def run_of(profile: str, environ: dict[str, str], said: Said) -> Did:
    """Run a profile over some files, each process and the fuzzer stood in.

    Returns:
        What it did.

    """
    here: list[list[str]] = []
    reads: list[list[str]] = []
    pools: list[int] = []
    fuzzer = Fuzzer(said.fuzzed, said.ends, saves=said.saved)
    ends_ = {f"prop_{i}.py": each for i, each in enumerate(said.ran)}

    def stand_in(argv: list[str]) -> int:
        here.append(argv)
        return said.collected

    def process(call: Call) -> Answer:
        if call.argv[:4] == [sys.executable, "-P", "-c", property_runner.READS]:
            reads.append(call.argv)
            Path(call.argv[4]).write_text(json.dumps(said.recorded))
            return Answer(said.read, b"said\n")
        assert call.argv[:3] == [sys.executable, "-I", "-B"]
        file = call.argv[-1]
        status, printed = ends_[file]
        if "--junitxml" in call.argv and status == 0:
            case = f'<a><testcase file="{file}" time="2.5"/></a>'
            Path(call.after("--junitxml")).write_text(case)
        return Answer(status, printed)

    def pool(count: int) -> ThreadPoolExecutor:
        pools.append(count)
        return ThreadPoolExecutor(count)

    def held() -> int:
        before = findings.written()
        named = {property_runner.WORKERS: f"{said.workers}", **environ}
        status = property_runner.run(
            profile, [Path(file) for file in ends_], named, pytest_main=stand_in
        )
        # The launcher reds a finding by itself: the status says so too.
        assert (status != 0) is (findings.written() > before)
        return status

    with tempfile.TemporaryDirectory() as scratch:
        reports = Path(scratch, "reports")
        kept_in = Path(scratch, "storage")
        if said.kept:
            (kept_in / "examples/key").mkdir(parents=True)
            (kept_in / "examples/key/old").touch()
        env = {
            "FUZZ_SECONDS": str(SECONDS),
            property_runner.STORAGE: str(kept_in) if said.kept else "",
            shard.VARIABLE: "1/2",
            shard.TASK: "t",
            shard.REPORTS: str(reports) if said.timed else "",
        }
        # What a run sets for what it starts is put back with the environment.
        with (
            answering(process, **env) as tools,
            pytest.MonkeyPatch.context() as patched,
        ):
            patched.setitem(sys.modules, property_runner.PLUGIN, Plugin(said.refused))
            patched.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
            patched.setattr(tempfile, "tempdir", scratch)
            patched.setattr(property_runner, "ThreadPoolExecutor", pool)
            patched.setattr(session, "started", fuzzer.started)
            patched.setattr(time, "monotonic", fuzzer.clock)
            patched.setattr(time, "sleep", fuzzer.wait)
            done = ended(property_runner.LABELS[profile], held)
        kept = [*reports.glob("*")]
        times = shard_times.pytest_report(*kept) if kept else None
    own = [call.argv for call in tools.calls if call.argv not in reads]
    alone = {argv[-1]: argv for argv in own}
    assert len(alone) == len(own)
    return Did(done, here, alone, reads, pools, fuzzer, times)


def ran(did: Did, said: Said, profile: str) -> list[str]:
    """Hold a run of the files, each alone, to what each did.

    Returns:
        How each line of what it refuses starts.

    """
    label = property_runner.LABELS[profile]
    assert (did.fuzzer.argv, did.reads) == ([], [])
    # Every file has run, alone, and is printed whole in the files' order.
    files = [f"prop_{i}.py" for i in range(len(said.ran))]
    assert sorted(did.alone) == files
    assert did.pools == [said.workers]
    # One worker, as a named shard has, takes them in turn.
    assert said.workers > 1 or [*did.alone] == files
    assert "".join(decoded.shown_text(out) for _, out in said.ran) in did.done.out
    assert did.times == (
        {f"prop_{i}.py": 2.5 for i, (status, _) in enumerate(said.ran) if not status}
        if said.timed
        else None
    )
    red = [
        f"{label}: prop_{i}.py: pytest exited {status}; "
        for i, (status, _) in enumerate(said.ran)
        if status
    ]
    held = f"{label}: {len(said.ran)} file(s) held\n" in did.done.out
    assert held is (not red)
    return [*red, f"{label}: seed 7 "] if red and profile == "audit" else red


def searched(did: Did, said: Said) -> list[str]:
    """Hold a search to what the fuzzer did and recorded.

    Returns:
        How each line of what it refuses starts.

    """
    label = property_runner.LABELS["fuzz"]
    assert did.fuzzer.argv[1] == "fuzz"
    assert (did.alone, did.pools, did.times) == ({}, [], None)
    # What a search that added nothing recorded is an earlier one's, or none.
    assert len(did.reads) == said.saved
    if said.saved and said.read:
        return [f"{label}: the search's record could not be read", "  said"]
    if said.saved and said.recorded:
        return [
            line
            for test, kind, told in said.recorded
            for line in (
                f"{label}: {test}: {property_runner.SAID[kind]}",
                *(f"  {x}" for x in told.splitlines()),
            )
        ]
    # Its budget is spent, or it ended first with a status of its own. At the
    # budget's own second it has ended too, and says its status.
    if said.fuzzed is not None and said.fuzzed <= SECONDS:
        return [f"{label}: the search ended before its {SECONDS}s (exit {said.ends})"]
    if not said.saved:
        return [f"{label}: the search reached no test in its {SECONDS}s"]
    return []


# A whole run: what the collection says, then the files' own, or the search.
@given(st.sampled_from(sorted(property_runner.LABELS)), SAID)
@example("audit", HELD)
@example("fuzz", HELD)
@example("fuzz", dataclasses.replace(HELD, saved=False))
@example("fuzz", dataclasses.replace(HELD, saved=False, kept=True))
@example("fuzz", dataclasses.replace(HELD, fuzzed=SECONDS))
@example("fuzz", dataclasses.replace(HELD, fuzzed=0))
@example("fuzz", dataclasses.replace(HELD, fuzzed=0, recorded=[FOUND, FOUND]))
@example("fuzz", dataclasses.replace(HELD, recorded=[FOUND], read=1))
@example(
    "audit",
    dataclasses.replace(
        HELD, ran=[(1, b"a\n"), (0, b"b\n"), (-9, b"")], timed=True, workers=2
    ),
)
def test_a_run_holds_only_where_every_part_of_it_did(profile: str, said: Said) -> None:
    """0 where each part ended well; each other end is said, once."""
    label = property_runner.LABELS[profile]
    did = run_of(profile, {property_seed.VARIABLE: "7"}, said)
    done = did.done
    assert "--collect-only" in did.here[0]
    if said.refused or said.collected:
        whole = f"pytest could not collect the files (exit {said.collected})"
        lines = said.refused or [whole]
        assert (len(did.here), did.alone, did.times) == (1, {}, None)
        assert (done.status, done.err) == (1, "".join(f"{label}: {x}\n" for x in lines))
        return
    assert len(did.here) == 1
    red = searched(did, said) if profile == "fuzz" else ran(did, said, profile)
    assert done.status == (1 if red else 0)
    got = done.err.splitlines()
    assert len(got) == len(red)
    assert all(line.startswith(start) for line, start in zip(got, red, strict=True))


@given(st.none() | st.text(max_size=4) | st.integers(0, 2**64).map(str))
@example("²")
@example(LONG)
def test_the_audits_seed_is_the_one_given_or_a_fresh_one(named: str | None) -> None:
    """Printed before anything runs, and handed to the run; never the gate's.

    One no run could have drawn ends the audit before any of it (#3774).
    """
    environ = {} if named is None else {property_seed.VARIABLE: named}
    did = run_of("audit", environ, HELD)
    if named and not (re.fullmatch(r"[0-9]{1,20}", named) and int(named) < 2**64):
        assert (did.done.status, did.done.out) == (support.USAGE, "")
        assert (did.here, did.alone, did.pools) == ([], {}, [])
        return
    [words] = did.alone.values()
    [seed] = [word for word in words if word.startswith("--hypothesis-seed=")]
    number = seed.partition("=")[2]
    if named:
        assert int(number) == int(named)
    first = f"seed {number} (reproduce: {property_seed.VARIABLE}={number})\n"
    assert did.done.out.partition(": ")[2].startswith(first)
    gate = run_of("gate", environ, HELD)
    gates = [*gate.here, *gate.alone.values()]
    assert not any("seed" in word for call in gates for word in call)


@given(
    times=st.dictionaries(
        st.text(st.characters(exclude_categories=["C", "Z"]), min_size=1, max_size=8),
        st.floats(min_value=0, max_value=1e6),
        max_size=4,
    ),
    died=st.booleans(),
)
@example(times={"a&b<c>\"d'.py": 0.25}, died=True)
def test_the_joined_report_keeps_every_file_s_time(
    times: dict[str, float], *, died: bool
) -> None:
    """V: a report a file, and one that never came: each time, and no more."""
    with tempfile.TemporaryDirectory() as scratch:
        reports = [Path(scratch) / f"{i}.xml" for i in range(len(times) + died)]
        for report, (file, seconds) in zip(reports, times.items(), strict=False):
            named = html.escape(file)
            report.write_text(f'<a><testcase file="{named}" time="{seconds}"/></a>')
        joined = Path(scratch) / "joined.xml"
        property_runner.join(reports, joined)
        assert shard_times.pytest_report(joined) == times


@given(st.text(max_size=4))
@example("²")
@example(LONG)
@example("¹")
def test_workers_are_a_positive_number_or_the_cores(named: str) -> None:
    """ORG_TEST_WORKERS when positive digits, else the cores, at most eight."""
    got = property_runner.workers({property_runner.WORKERS: named})
    if named.isdecimal() and named != LONG and int(named) > 0:
        assert got == int(named)
    else:
        assert got == min(os.cpu_count() or 1, property_runner.MAX_WORKERS)


def unlabelled(word: str) -> bool:
    """Tell whether a word is not a profile's name.

    Returns:
        True when it is none.

    """
    return word not in property_runner.LABELS


# Arguments and shards, the run itself a stand-in.
@given(
    st.one_of(
        st.lists(st.text(max_size=6).filter(support.not_help), max_size=1),
        st.lists(
            st.text(max_size=6).filter(unlabelled).filter(support.not_help),
            min_size=2,
            max_size=4,
        ),
    )
)
def test_a_usage_error_is_two(argv: list[str]) -> None:
    """R: argparse's exit 2 with its usage, and nothing run."""
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stderr(err):
        patched.setattr(property_runner, "run", nothing_run)
        with pytest.raises(SystemExit) as ended:
            property_runner.main(argv)
    assert ended.value.code == support.USAGE
    assert err.getvalue().startswith("usage: belt property-runner ")


@given(
    st.lists(
        st.from_regex(r"[a-z]{1,4}/prop_[a-z]{1,6}\.py", fullmatch=True),
        unique=True,
        min_size=1,
        max_size=12,
    ),
    st.integers(1, 6),
)
def test_the_shards_partition_the_files(files: list[str], n: int) -> None:
    """V: 1/n to n/n run every file once, listed in any order, one worker each."""
    chosen: list[str] = []
    for k in range(1, n + 1):
        seen: list[tuple[list[Path], dict[str, str]]] = []
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(property_runner, "run", recorder(seen))
            patched.setenv("ORG_SHARD", f"{k}/{n}")
            patched.setenv("ORG_SHARD_REPORTS", "")
            patched.setenv("ORG_FINDINGS", "")
            status = property_runner.main(["gate", *reversed(files)])
        assert status == 0
        if seen:
            mine, environ = seen[0]
            chosen += [str(f) for f in mine]
            if n > 1:
                assert environ[property_runner.WORKERS] == "1"
    assert sorted(chosen) == sorted(files)


@given(
    st.text(
        st.characters(exclude_characters="\x00", exclude_categories=["Cs"]),
        max_size=6,
    ).filter(sharded)
)
@example(f"1/{LONG}")
def test_a_malformed_shard_is_refused_by_name(spec: str) -> None:
    """R: a value that is not k/n is exit 2, the value named; k/n is read."""
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stderr(err):
        patched.setattr(property_runner, "run", nothing_run)
        patched.setenv("ORG_SHARD", spec)
        patched.setenv("ORG_SHARD_REPORTS", "")
        patched.setenv("ORG_FINDINGS", "")
        status = launcher.ended(lambda: property_runner.main(["gate", "prop_x.py"]))
    if status == property_runner.EXIT_USAGE:
        refusal = findings.RefusedError(
            f"ORG_SHARD={spec!r} is not a shard (k/n, 1 <= k <= n)"
        )
        assert err.getvalue() == f"{refusal.said()}\n"
    else:
        assert (status, err.getvalue()) == (0, "")
