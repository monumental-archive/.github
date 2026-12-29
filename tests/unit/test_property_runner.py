"""`belt property-runner`, in this process, over a stand-in pytest (#1332).

The task rows in test_python_properties.py start the runner as a child
of the task body, which nothing in their process measures; these rows
call `run` and `main` themselves. The plugin the runner loads has its
own rows, in test_property_profiles.py.
"""

from __future__ import annotations

import functools
import json
import os
import random
import sys
import time
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, pytest_run, session, shard
from belt.testing import property_runner
from belt.tree import ROOT
from tests.support import sessions

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

GATE_LABEL = property_runner.LABELS["gate"]
AUDIT_LABEL = property_runner.LABELS["audit"]
# More digits than Python reads as a number.
LONG = "1" * 4301


@pytest.fixture
def handed() -> list[str]:
    """Name what every run's pytest is handed before its own words.

    Returns:
        The configuration and root, the import path and the plugin.

    """
    return [
        *pytest_run.arguments(),
        *("-o", f"pythonpath={ROOT}"),
        *("-p", property_runner.PLUGIN),
    ]


# The plugin as the runner reads it, after a collection: a stand-in,
# since importing the real one here is a module pytest could not
# rewrite when a row's own pytest loads it.


class StandIn(types.ModuleType):
    """The plugin module as the runner reads it: its refusals."""

    def __init__(self) -> None:
        """Name the module as the plugin, refusing nothing."""
        super().__init__(property_runner.PLUGIN)
        self.REFUSED: list[str] = []


STAND_IN = StandIn()


class Pytest:
    """A stand-in for `pytest.main`: each call recorded, each answer told."""

    def __init__(self, *answers: tuple[int, list[str]]) -> None:
        """Answer the calls in turn: a status, and what the plugin refused."""
        self.answers = list(answers)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> int:
        """Record one call and give its answer.

        Returns:
            The status told for this call.

        """
        self.calls.append(argv)
        status, refused = self.answers.pop(0)
        STAND_IN.REFUSED = refused
        return status


@pytest.fixture
def labelled(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Ready `run` with a stand-in pytest, restoring what a run sets.

    Returns:
        A function that names the task `profile` runs under.

    """
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    monkeypatch.setitem(sys.modules, property_runner.PLUGIN, STAND_IN)
    STAND_IN.REFUSED = []
    for name in (property_runner.STORAGE, "PYTHONDONTWRITEBYTECODE"):
        monkeypatch.delenv(name, raising=False)

    def label(profile: str) -> None:
        monkeypatch.setenv("MISE_TASK_NAME", property_runner.LABELS[profile])

    return label


class Search:
    """A stand-in for the guided pass's search: each call, and one answer."""

    def __init__(self) -> None:
        """Answer as a search its budget ended, which reached the tests."""
        self.answer: int | None = None
        self.reached = True
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, argv: list[str], seconds: int) -> int | None:
        """Record one call.

        Returns:
            The answer told.

        """
        self.calls.append((argv, seconds))
        if self.reached:
            (Path(os.environ[property_runner.STORAGE]) / "examples").mkdir()
        return self.answer


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> Search:
    """Put a stand-in under the audit's guided pass, its budget 9 seconds.

    Returns:
        The stand-in.

    """
    stand_in = Search()
    monkeypatch.setattr(property_runner, "searched", stand_in)
    monkeypatch.setenv("FUZZ_SECONDS", "9")
    return stand_in


# What a guided pass that found nothing prints, over one file.
GUIDED = (
    f"{AUDIT_LABEL}: guided pass, 9s over 1 file(s)\n"
    f"{AUDIT_LABEL}: replaying what the guided pass saved\n"
    f"{AUDIT_LABEL}: guided pass ran its 9s, no failing input saved\n"
)


# The runner over a stand-in pytest: collect, then run.
def test_a_held_run_collects_then_runs(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    handed: list[str],
) -> None:
    """Collected with no refusal, run, held: exit 0 and the count."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    status = property_runner.run(
        "gate", [Path("a/prop_x.py")], {"ORG_TEST_WORKERS": "1"}, pytest_main=stub
    )
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{GATE_LABEL}: 1 file(s) held\n", "")
    gate = [*handed, "--hypothesis-profile=gate", "-q"]
    assert stub.calls == [
        [*gate, "a/prop_x.py", "--collect-only", "-q"],
        [*gate, "-n", "1", "a/prop_x.py"],
    ]
    storage = Path(os.environ[property_runner.STORAGE])
    assert storage.is_dir()
    assert storage.name.startswith("org-hypothesis-")
    assert sys.dont_write_bytecode
    assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"


def test_each_refusal_is_named_and_nothing_runs(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The plugin refused two: both named, exit 1, no run after."""
    refused = ["prop_x.py: holds no Hypothesis test (no @given)", "prop_y.py::t"]
    stub = Pytest((0, refused))
    labelled("gate")
    status = property_runner.run(
        "gate", [Path("prop_x.py"), Path("prop_y.py")], {}, pytest_main=stub
    )
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == "".join(f"{GATE_LABEL}: {line}\n" for line in refused)
    assert len(stub.calls) == 1


def test_a_collection_that_failed_is_red_by_its_status(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Pytest could not collect (an import error): exit 1, its status named."""
    stub = Pytest((2, []))
    labelled("gate")
    status = launcher.ended(
        lambda: property_runner.run("gate", [Path("prop_x.py")], {}, pytest_main=stub)
    )
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == f"{GATE_LABEL}: pytest could not collect the files (exit 2)\n"


def test_a_failed_gate_run_is_red(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """A property failed: exit 1, pytest's status named."""
    labelled("gate")
    status = property_runner.run(
        "gate", [Path("prop_x.py")], {}, pytest_main=Pytest((0, []), (1, []))
    )
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == f"{GATE_LABEL}: pytest exited 1; failures above\n"


def test_the_runner_prints_the_audit_seed_and_honours_a_given_one(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
    handed: list[str],
    search: Search,
) -> None:
    """ORG_PROPERTY_SEED reproduces a run; the seed is out before pytest starts.

    Flushed, so a run its job's timeout ends still printed its seed. The
    guided pass runs after a red one too, and the run stays red.
    """
    stub = Pytest((0, []), (1, []), (0, []))
    labelled("audit")
    out = flushed()
    status = property_runner.run(
        "audit",
        [Path("prop_x.py")],
        {"ORG_PROPERTY_SEED": "7", "ORG_TEST_WORKERS": "1"},
        pytest_main=stub,
    )
    said = f"{AUDIT_LABEL}: seed 7 (reproduce: ORG_PROPERTY_SEED=7)\n"
    assert status == 1
    assert (out.getvalue(), out.at) == (said + GUIDED, [said])
    assert capfd.readouterr().err == (
        f"{AUDIT_LABEL}: seed 7 — commit each falsifying example above as an"
        " @example row with its fix\n"
    )
    audit = [*handed, "--hypothesis-profile=audit", "-q"]
    assert stub.calls == [
        [*audit, "prop_x.py", "--collect-only", "-q"],
        [*audit, "--hypothesis-seed=7", "--durations=10", "-n", "1", "prop_x.py"],
        [*handed, "--hypothesis-profile=replay", "-q", "-n", "1", "prop_x.py"],
    ]
    assert search.calls == [(property_runner.fuzzer([Path("prop_x.py")]), 9)]


def test_a_failing_input_the_guided_pass_saved_is_red(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    search: Search,
) -> None:
    """The random run held and the replay failed: exit 1, what to do named.

    Said once, whether or not the search ran its budget: HypoFuzz ends when
    every test has a failing input.
    """
    search.answer = 1
    labelled("audit")
    status = property_runner.run(
        "audit",
        [Path("prop_x.py")],
        {"ORG_PROPERTY_SEED": "7"},
        pytest_main=Pytest((0, []), (0, []), (1, [])),
    )
    assert status == 1
    assert capfd.readouterr().err == (
        f"{AUDIT_LABEL}: the guided pass's replay exited 1 — commit each"
        " falsifying example above as an @example row with its fix\n"
    )


@pytest.mark.parametrize("ended", [0, 1])
def test_a_search_that_ended_early_is_red_though_nothing_replays(
    ended: int,
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    search: Search,
) -> None:
    """The fuzzer stopped by itself, whatever its status, and saved nothing."""
    search.answer = ended
    labelled("audit")
    status = property_runner.run(
        "audit",
        [Path("prop_x.py")],
        {"ORG_PROPERTY_SEED": "7"},
        pytest_main=Pytest((0, []), (0, []), (0, [])),
    )
    assert status == 1
    assert capfd.readouterr().err == (
        f"{AUDIT_LABEL}: the guided pass ended before its 9s (exit {ended}),"
        " and no failing input it saved says why; its output is above\n"
    )


def test_a_search_that_reached_no_test_is_red(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    search: Search,
) -> None:
    """Its budget went on starting: nothing was searched, so nothing held."""
    search.reached = False
    labelled("audit")
    status = property_runner.run(
        "audit",
        [Path("prop_x.py")],
        {"ORG_PROPERTY_SEED": "7"},
        pytest_main=Pytest((0, []), (0, []), (0, [])),
    )
    assert status == 1
    assert capfd.readouterr().err == (
        f"{AUDIT_LABEL}: the guided pass reached no test in its 9s;"
        " its output is above\n"
    )


def test_the_gate_starts_no_guided_pass(
    labelled: Callable[[str], None], search: Search
) -> None:
    """The gate's run is the collection and the run, and no search."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    assert property_runner.run("gate", [Path("prop_x.py")], {}, pytest_main=stub) == 0
    assert (search.calls, stub.answers) == ([], [])


# The search itself: the command, and how it is ended.
@pytest.mark.parametrize(("cores", "count"), [(6, "6"), (None, "1")])
def test_the_fuzzer_runs_the_files_on_every_core(
    cores: int | None, count: str, handed: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The environment's own `hypothesis fuzz`, no dashboard, pytest's words."""
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    monkeypatch.setattr(sys, "executable", "/env/bin/python")
    files = [Path("prop_a.py"), Path("b/prop_b.py")]
    assert property_runner.fuzzer(files) == [
        *("/env/bin/hypothesis", "fuzz", "--no-dashboard", "-n", count, "--"),
        *handed,
        *("--hypothesis-profile=fuzz", "-q", "prop_a.py", "b/prop_b.py"),
    ]


NEVER_ENDS = """
printf '%s\\n' "${PYTHONPATH}" "${HYPOTHESIS_STORAGE_DIRECTORY}" \
  "${ORG_FINDINGS-unset}" > "${TREE_PIDS}.env"
sleep 600 & note "$!"
mkdir "${HYPOTHESIS_STORAGE_DIRECTORY}/examples"
exec sleep 600
"""


@pytest.fixture
def tool(session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch) -> sessions.Tree:
    """Plant a stand-in fuzzer's tree in this process's own environment.

    Returns:
        The tree, its tools started bare.

    """
    sessions.bare(monkeypatch)
    for name, value in session_tree.env.items():
        monkeypatch.setenv(name, value)
    return session_tree


def test_a_fuzzer_that_never_ends_is_ended_and_what_it_saved_replayed(
    tool: sessions.Tree,
    labelled: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """At its budget nothing it started is left, and the replay runs.

    It was given the tree on its path and this run's storage directory, and
    none of the belt's own variables. What this process had printed is out
    before the fuzzer writes. The clock reaches the budget once the tool has
    written all it writes, so no machine is too slow for the row.
    """

    def clock() -> float:
        storage = Path(os.environ[property_runner.STORAGE])
        return 9.0 if (storage / "examples").is_dir() else 0.0

    waiting = types.SimpleNamespace(monotonic=clock, sleep=time.sleep)
    monkeypatch.setattr(property_runner, "time", waiting)
    monkeypatch.setattr(property_runner, "fuzzer", lambda _: [tool.tool(NEVER_ENDS)])
    monkeypatch.setenv("FUZZ_SECONDS", "9")
    monkeypatch.setenv("ORG_FINDINGS", str(tool.folder / "findings"))
    stub = Pytest((0, []), (0, []), (0, []))
    labelled("audit")
    out = flushed()
    status = property_runner.run("audit", [Path("prop_x.py")], {}, pytest_main=stub)
    assert (status, tool.left(), stub.answers) == (0, [], [])
    assert any(
        seen.endswith(f"{AUDIT_LABEL}: guided pass, 9s over 1 file(s)\n")
        for seen in out.at
    )
    assert Path(f"{tool.pids}.env").read_text().splitlines() == [
        str(ROOT),
        os.environ[property_runner.STORAGE],
        "unset",
    ]


def test_a_fuzzer_that_ends_by_itself_gives_its_status(tool: sessions.Tree) -> None:
    """Well inside its budget: the search returns at once, with the status."""
    assert property_runner.searched([tool.tool("exit 3\n")], 600) == 3


def test_the_search_stops_when_its_budget_is_spent(
    tool: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At the budget's last second and not a look after it."""
    clock = iter([100.0, 101.0, 105.0])
    slept: list[float] = []
    with monkeypatch.context() as patched:
        patched.setattr(
            property_runner,
            "time",
            types.SimpleNamespace(monotonic=lambda: next(clock), sleep=slept.append),
        )
        ended = property_runner.searched([tool.tool("exec sleep 600\n")], 5)
    assert (ended, slept) == (None, [session.TICK])


def test_more_workers_than_one_spread_the_files(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Two workers asked for, two files: `-n 2` on the run, none to collect."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    files = [Path("prop_a.py"), Path("prop_b.py")]
    status = property_runner.run(
        "gate", files, {property_runner.WORKERS: "2"}, pytest_main=stub
    )
    assert (status, capfd.readouterr().out) == (0, f"{GATE_LABEL}: 2 file(s) held\n")
    collect, run_ = stub.calls
    assert "-n" not in collect
    assert run_[run_.index("-n") + 1] == "2"


def test_one_worker_is_a_worker_process(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """One worker asked for: `-n 1` on the run, none to collect (#2621).

    A test run in the runner's own process counts its findings against
    the run, so one worker is one worker process, never this one.
    """
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    files = [Path("prop_a.py"), Path("prop_b.py")]
    status = property_runner.run(
        "gate", files, {property_runner.WORKERS: "1"}, pytest_main=stub
    )
    assert (status, capfd.readouterr().out) == (0, f"{GATE_LABEL}: 2 file(s) held\n")
    collect, run_ = stub.calls
    assert "-n" not in collect
    assert run_[run_.index("-n") + 1] == "1"


def test_a_shard_runs_on_one_worker(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ORG_SHARD=1/2 with workers to spare: `-n 1` on its run, none to collect."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    monkeypatch.setattr(
        property_runner,
        "run",
        functools.partial(property_runner.run, pytest_main=stub),
    )
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    monkeypatch.setenv(shard.REPORTS, "")
    monkeypatch.setenv(property_runner.WORKERS, "8")
    assert property_runner.main(["gate", "prop_a.py", "prop_b.py", "prop_c.py"]) == 0
    assert capfd.readouterr().out == (
        f"{GATE_LABEL}: shard 1/2, 2 of 3 file(s)\n{GATE_LABEL}: 2 file(s) held\n"
    )
    collect, run_ = stub.calls
    assert "-n" not in collect
    assert run_[run_.index("-n") + 1] == "1"
    assert "--junitxml" not in run_
    assert run_[-2:] == ["prop_a.py", "prop_c.py"]


def test_a_recording_shard_s_run_writes_its_junit_report(
    labelled: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handed: list[str],
) -> None:
    """ORG_SHARD_REPORTS named: the run, not the collection, writes xunit1."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    monkeypatch.setattr(
        property_runner,
        "run",
        functools.partial(property_runner.run, pytest_main=stub),
    )
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    monkeypatch.setenv(shard.REPORTS, str(tmp_path))
    monkeypatch.setenv(shard.TASK, GATE_LABEL)
    assert property_runner.main(["gate", "prop_a.py", "prop_b.py"]) == 0
    junit = shard.recording(property_runner.REPORTED, ".pytest.xml")
    gate = [*handed, "--hypothesis-profile=gate", "-q"]
    recorded = ["--junitxml", str(junit), "-o", "junit_family=xunit1"]
    assert stub.calls == [
        [*gate, "prop_a.py", "--collect-only", "-q"],
        [*gate, "-n", "1", *recorded, "prop_a.py"],
    ]


def test_a_run_never_names_no_worker() -> None:
    """A count of none is one worker: xdist reads `-n 0` as this process."""
    argv = property_runner.arguments(
        "gate", [Path("prop_x.py")], seed=None, count=0, report=None
    )
    assert argv[argv.index("-n") + 1] == "1"


@pytest.mark.parametrize(
    ("named", "cores", "count"),
    [
        ("", 16, 8),
        ("0", 4, 4),
        ("x", 16, 8),
        ("²", 3, 3),
        ("", None, 1),
        ("1", 16, 1),
        ("3", 16, 3),
        ("12", 2, 12),
        pytest.param(LONG, 16, 8, id="long"),
    ],
)
def test_workers_are_the_named_count_else_the_cores_at_most_eight(
    named: str, cores: int | None, count: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A positive ORG_TEST_WORKERS is the count; else the cores, capped.

    Unset, zero or not a number is the cores, one where they are
    unknown. `²` is a digit `int()` refuses (#2422), as it does LONG.
    """
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    environ = {property_runner.WORKERS: named} if named else {}
    assert property_runner.workers(environ) == count


def widest(bits: int) -> int:
    """Stand in for `random.getrandbits`: the largest value of `bits` bits.

    Returns:
        Every one of the bits set.

    """
    return (1 << bits) - 1


@pytest.mark.parametrize(
    "environ",
    [{}, {"ORG_PROPERTY_SEED": "²"}, {"ORG_PROPERTY_SEED": LONG}],
    ids=["none", "no digit", "long"],
)
def test_an_audit_with_no_seed_draws_64_bits_and_prints_them(
    environ: dict[str, str],
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    search: Search,
) -> None:
    """No seed, or one that is no number: 64 bits drawn, printed, handed on.

    `²` is a digit `int()` refuses (#2422), as it does LONG.
    """
    monkeypatch.setattr(random, "getrandbits", widest)
    stub = Pytest((0, []), (0, []), (0, []))
    labelled("audit")
    status = property_runner.run(
        "audit", [Path("prop_x.py")], environ, pytest_main=stub
    )
    seed = (1 << 64) - 1
    said = f"{AUDIT_LABEL}: seed {seed} (reproduce: ORG_PROPERTY_SEED={seed})\n"
    held = f"{AUDIT_LABEL}: 1 file(s) held\n"
    assert (status, capfd.readouterr().out) == (0, said + held + GUIDED)
    assert len(search.calls) == 1
    assert f"--hypothesis-seed={seed}" in stub.calls[1]


class Ran:
    """A stand-in for the run itself: what it was handed, answering 0."""

    def __init__(self) -> None:
        """Hold no call yet."""
        self.calls: list[tuple[str, list[Path], dict[str, str]]] = []

    def __call__(self, profile: str, files: list[Path], environ: dict[str, str]) -> int:
        """Record one call.

        Returns:
            0, as a run that held.

        """
        self.calls.append((profile, files, environ))
        return 0


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]) -> Ran:
    """Put a stand-in run under `main`, naming the gate's task.

    Returns:
        The stand-in, holding each call `main` made.

    """
    stand_in = Ran()
    monkeypatch.setattr(property_runner, "run", stand_in)
    monkeypatch.setenv(shard.REPORTS, "")
    as_task(GATE_LABEL)
    return stand_in


def test_no_mode_is_a_usage_error(
    ran: Ran, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mode named: exit 2, the mode asked for, nothing run."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        property_runner.main([])
    usage = "usage: belt property-runner [-h] {gate,audit} ...\n"
    asked = "belt property-runner: error: the following arguments are required: mode\n"
    assert ended.value.code == property_runner.EXIT_USAGE
    assert capfd.readouterr().err == usage + asked
    assert ran.calls == []


def test_an_unsharded_run_takes_every_file_as_given(ran: Ran) -> None:
    """No ORG_SHARD: every file, in the order given, the workers untouched."""
    assert property_runner.main(["gate", "b/prop_y.py", "a/prop_x.py"]) == 0
    ((profile, files, environ),) = ran.calls
    assert (profile, files) == ("gate", [Path("b/prop_y.py"), Path("a/prop_x.py")])
    assert property_runner.WORKERS not in environ


def test_one_of_one_is_every_file_unsharded(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """ORG_SHARD=1/1 is the whole run: no shard line, the workers untouched."""
    monkeypatch.setenv(shard.VARIABLE, "1/1")
    assert property_runner.main(["gate", "prop_x.py"]) == 0
    assert not capfd.readouterr().out
    ((_, _, environ),) = ran.calls
    assert property_runner.WORKERS not in environ


def test_a_named_shard_takes_its_dealt_share_on_one_worker(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """2/2 of three files, no times kept: the count deal's second hand."""
    monkeypatch.setenv(shard.VARIABLE, "2/2")
    argv = ["gate", "c/prop_z.py", "a/prop_x.py", "b/prop_y.py"]
    assert property_runner.main(argv) == 0
    assert capfd.readouterr().out == f"{GATE_LABEL}: shard 2/2, 1 of 3 file(s)\n"
    ((_, files, environ),) = ran.calls
    assert files == [Path("b/prop_y.py")]
    assert environ[property_runner.WORKERS] == "1"


def test_a_shard_sorts_the_files_as_text(
    ran: Ran, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`a-b/` sorts before `a/` as text, after it as a path: text decides."""
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    assert property_runner.main(["gate", "a/prop_x.py", "a-b/prop_y.py"]) == 0
    ((_, files, _),) = ran.calls
    assert files == [Path("a-b/prop_y.py")]


def test_a_shard_is_dealt_by_the_stored_times(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The first file by name took longest: shard 1 of 2 holds it alone."""
    times = tmp_path / "times.json"
    stored = {"a/prop_x.py": 10.0, "b/prop_y.py": 1.0, "c/prop_z.py": 1.0}
    times.write_text(json.dumps({GATE_LABEL: stored}))
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    monkeypatch.setenv(shard.TASK, GATE_LABEL)
    monkeypatch.setenv(shard.TIMES, str(times))
    assert property_runner.main(["gate", *stored]) == 0
    ((_, files, _),) = ran.calls
    assert files == [Path("a/prop_x.py")]


def test_a_shard_reports_what_it_chose_from_and_kept(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ORG_SHARD_REPORTS names a directory: one report, the shard's own."""
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    monkeypatch.setenv(shard.REPORTS, str(tmp_path))
    monkeypatch.setenv(shard.TASK, "test:python-properties-2")
    assert property_runner.main(["gate", "b/prop_y.py", "a/prop_x.py"]) == 0
    assert len(ran.calls) == 1
    (report,) = tmp_path.iterdir()
    assert decoded.load_json(report.read_bytes()) == {
        "task": "test:python-properties-2",
        "runner": "python-properties",
        "scope": GATE_LABEL,
        "shard": 1,
        "of": 2,
        "population": ["a/prop_x.py", "b/prop_y.py"],
        "ran": ["a/prop_x.py"],
    }


def test_a_shard_holding_no_file_says_so_and_runs_nothing(
    ran: Ran,
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """3/3 of two files holds none: exit 0, said, nothing run."""
    monkeypatch.setenv(shard.VARIABLE, "3/3")
    out = flushed()
    assert property_runner.main(["gate", "prop_a.py", "prop_b.py"]) == 0
    line = f"{GATE_LABEL}: shard 3/3 holds none of the 2 file(s), skipped\n"
    assert (out.at, out.getvalue()) == ([line], line)
    assert ran.calls == []


def test_a_shard_that_is_not_k_of_n_is_a_usage_error(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """ORG_SHARD=3/2 is refused by name, exit 2, nothing run."""
    monkeypatch.setenv(shard.VARIABLE, "3/2")
    status = launcher.ended(lambda: property_runner.main(["gate", "prop_a.py"]))
    assert status == property_runner.EXIT_USAGE
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: ORG_SHARD='3/2' is not a shard (k/n, 1 <= k <= n)\n"
    )
    assert ran.calls == []


def test_a_shard_refusals_detail_is_carried(
    ran: Ran, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader's own lines are kept when the runner says it is usage."""

    def refuse(raw: str) -> tuple[int, int] | None:
        raise findings.RefusedError(f"{raw!r} is refused", ["why", "remedy"])

    monkeypatch.setenv(shard.VARIABLE, "3/2")
    monkeypatch.setattr(shard, "parse", refuse)
    with pytest.raises(findings.RefusedError) as raised:
        property_runner.main(["gate", "prop_a.py"])
    refused = raised.value
    assert (refused.detail, refused.status) == (("why", "remedy"), 2)
    assert ran.calls == []


def test_no_plugin_loaded_is_no_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A collection that never loaded the plugin refused nothing."""
    monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
    assert property_runner.refused() == []
