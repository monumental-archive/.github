"""`belt property-runner`, in this process, over a stand-in pytest (#1332).

The task rows in test_python_properties.py start the runner as a child
of the task body, which nothing in their process measures; these rows
call `run` and `main` themselves. The rows that need what a search leaves
behind run the real fuzzer over planted files (#3806), and read its record
with the plugin's own reader. The plugin's collection has its own rows, in
test_property_profiles.py.
"""

from __future__ import annotations

import functools
import importlib
import json
import math
import os
import random
import subprocess
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

from belt import decoded, findings, launcher, pytest_run, session, shard, shard_times
from belt.testing import property_runner
from belt.tree import ROOT
from tests.support import sessions

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from tests.support import shared as support

GATE_LABEL = property_runner.LABELS["gate"]
AUDIT_LABEL = property_runner.LABELS["audit"]
FUZZ_LABEL = property_runner.LABELS["fuzz"]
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


class Alone:
    """A stand-in for a file's own pytest process: each call, and its answer."""

    def __init__(self) -> None:
        """Answer every file as one that held and printed nothing."""
        self.answers: dict[str, tuple[int, str]] = {}
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> tuple[int, str]:
        """Record one call, and write the report it names, if any.

        Returns:
            The status and output told for its file.

        """
        self.calls.append(argv)
        *_, file = argv
        status, said = self.answers.get(file, (0, ""))
        if status == 0 and "--junitxml" in argv:
            report = Path(argv[argv.index("--junitxml") + 1])
            report.write_text(
                f'<testsuites><testsuite><testcase file="{file}" time="2.5"/>'
                "</testsuite></testsuites>"
            )
        return status, said


@pytest.fixture
def alone(monkeypatch: pytest.MonkeyPatch) -> Alone:
    """Put a stand-in under each file's process.

    Returns:
        The stand-in.

    """
    stand_in = Alone()
    monkeypatch.setattr(property_runner, "alone", stand_in)
    return stand_in


class Search:
    """A stand-in for a search its budget ended, which reached the tests."""

    def __init__(self, reading: Reading) -> None:
        """Hold no call yet, and the reading after it."""
        self.reading = reading
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, argv: list[str], seconds: int, output: Path) -> None:
        """Record one call, and save what a search that ran saves."""
        self.calls.append((argv, seconds))
        entry = output.parent / "examples/key/entry"
        entry.parent.mkdir(parents=True)
        entry.touch()


class Reading:
    """A stand-in for the reading of a search's record: how many it finds."""

    def __init__(self) -> None:
        """Find nothing, in no call yet."""
        self.red = 0
        self.calls: list[tuple[list[Path], Path]] = []

    def __call__(self, files: list[Path], record: Path) -> int:
        """Record one call, and write each finding it is told to.

        Returns:
            How many it wrote.

        """
        self.calls.append((files, record))
        for _ in range(self.red):
            findings.finding("prop_x.py::test_x", "found")
        return self.red


@pytest.fixture
def reading(monkeypatch: pytest.MonkeyPatch) -> Reading:
    """Put a stand-in under the reading of the search's record.

    Returns:
        The stand-in.

    """
    stand_in = Reading()
    monkeypatch.setattr(property_runner, "found", stand_in)
    return stand_in


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch, reading: Reading) -> Search:
    """Put a stand-in under the search and what follows it, its budget 9 s.

    Returns:
        The stand-in.

    """
    stand_in = Search(reading)
    monkeypatch.setattr(property_runner, "searched", stand_in)
    monkeypatch.setenv("FUZZ_SECONDS", "9")
    return stand_in


# What every search prints over one file, and one that found nothing.
SEARCHED = f"{FUZZ_LABEL}: 9s over 1 file(s)\n"
HELD = f"{SEARCHED}{FUZZ_LABEL}: ran its 9s, no failing input saved\n"


# The runner over a stand-in pytest: collect, then run.
def test_a_held_run_collects_then_runs(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    handed: list[str],
    alone: Alone,
) -> None:
    """Collected with no refusal, run, held: exit 0 and the count."""
    stub = Pytest((0, []))
    labelled("gate")
    status = property_runner.run(
        "gate", [Path("a/prop_x.py")], {"ORG_TEST_WORKERS": "1"}, pytest_main=stub
    )
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{GATE_LABEL}: 1 file(s) held\n", "")
    gate = [*handed, "--hypothesis-profile=gate", "-q"]
    assert stub.calls == [[*gate, "a/prop_x.py", "--collect-only", "-q"]]
    assert alone.calls == [[*gate, "a/prop_x.py"]]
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


def test_each_file_that_failed_is_named_and_the_rest_run(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str], alone: Alone
) -> None:
    """Two of three failed: exit 1, each named, every output in file order."""
    labelled("gate")
    alone.answers = {
        "prop_a.py": (1, "a failed\n"),
        "prop_b.py": (0, "b held\n"),
        "prop_c.py": (-9, "c was killed\n"),
    }
    files = [Path(name) for name in alone.answers]
    status = property_runner.run("gate", files, {}, pytest_main=Pytest((0, [])))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "a failed\nb held\nc was killed\n")
    assert err == (
        f"{GATE_LABEL}: prop_a.py: pytest exited 1; its output is above\n"
        f"{GATE_LABEL}: prop_c.py: pytest exited -9; its output is above\n"
    )


def test_a_file_s_process_reports_its_status_and_all_it_printed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Pytest run as the runner is, isolated: both streams as they came.

    The belt's tree is on its path, so the plugin loads, though no variable
    says so; it reads no input, and writes no bytecode beside the file.
    """
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prop_x.py").write_text(
        "import os, sys\n\n\n"
        "def test_x():\n"
        "    os.write(1, b'\\xff one\\rout ')\n"
        "    os.write(2, b'err ')\n"
        "    assert sys.stdin.read() == ''\n"
        "    assert 'PYTHONPATH' not in os.environ\n"
        "    sys.exit(3)\n"
    )
    argv = property_runner.arguments(
        "gate", [Path("prop_x.py")], seed=None, report=None
    )
    status, said = property_runner.alone([*argv, "-s"])
    assert (status, [p.name for p in tmp_path.iterdir()]) == (1, ["prop_x.py"]), said
    assert "\\xff one\rout err " in said
    assert "SystemExit: 3" in said
    assert "Warning" not in said


def test_the_runner_prints_the_audit_seed_and_honours_a_given_one(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
    handed: list[str],
    alone: Alone,
) -> None:
    """ORG_PROPERTY_SEED reproduces a run; the seed is out before pytest starts.

    Flushed, so a run its job's timeout ends still printed its seed.
    """
    stub = Pytest((0, []))
    alone.answers = {"prop_x.py": (1, "x failed\n")}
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
    failed = f"{said}x failed\n"
    assert (out.getvalue(), out.at[:2]) == (failed, [said, failed])
    assert capfd.readouterr().err == (
        f"{AUDIT_LABEL}: prop_x.py: pytest exited 1; its output is above\n"
        f"{AUDIT_LABEL}: seed 7 — commit each falsifying example above as an"
        " @example row with its fix\n"
    )
    audit = [*handed, "--hypothesis-profile=audit", "-q"]
    assert stub.calls == [[*audit, "prop_x.py", "--collect-only", "-q"]]
    assert alone.calls == [
        [*audit, "--hypothesis-seed=7", "--durations=10", "prop_x.py"]
    ]


@pytest.mark.parametrize("profile", ["gate", "audit"])
def test_only_the_search_starts_a_fuzzer(
    profile: str, labelled: Callable[[str], None], alone: Alone, search: Search
) -> None:
    """The gate's run and the audit's are the collection and the files' own."""
    stub = Pytest((0, []))
    labelled(profile)
    assert property_runner.run(profile, [Path("prop_x.py")], {}, pytest_main=stub) == 0
    assert (search.calls, stub.answers, len(alone.calls)) == ([], [], 1)


def test_a_search_is_the_collection_the_fuzzer_and_its_record(
    labelled: Callable[[str], None], handed: list[str], alone: Alone, search: Search
) -> None:
    """Every file to the one session, and none run by itself."""
    stub = Pytest((0, []))
    labelled("fuzz")
    files = [Path("prop_x.py"), Path("prop_y.py")]
    assert property_runner.run("fuzz", files, {}, pytest_main=stub) == 0
    named = ["--hypothesis-profile=fuzz", "-q", "prop_x.py", "prop_y.py"]
    assert stub.calls == [[*handed, *named, "--collect-only", "-q"]]
    assert search.calls == [(property_runner.fuzzer(files), 9)]
    record = Path(os.environ[property_runner.STORAGE]) / "recorded.json"
    assert search.reading.calls == [(files, record)]
    assert alone.calls == []


@pytest.mark.parametrize("profile", ["gate", "audit", "fuzz"])
@pytest.mark.parametrize("named", ["given", ""])
@pytest.mark.usefixtures("alone", "search")
def test_only_a_search_uses_the_storage_directory_it_is_given(
    named: str,
    profile: str,
    labelled: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Made where it is not there yet; empty, it is a scratch one, as for the rest."""
    given = tmp_path / "not/there/yet"
    labelled(profile)
    monkeypatch.setenv(property_runner.STORAGE, str(given) if named else "")
    stub = Pytest((0, []))
    assert property_runner.run(profile, [Path("prop_x.py")], {}, pytest_main=stub) == 0
    used = Path(os.environ[property_runner.STORAGE])
    if named and profile == "fuzz":
        assert used == given
        assert [p.name for p in given.iterdir()] == ["examples"]
    else:
        assert used.is_dir()
        assert used.name.startswith("org-hypothesis-")
        assert not given.exists()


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


# The end of a stand-in fuzzer that never ends: the budget is spent once it
# has written all it writes, so no machine is too slow for a row.
SPENT = """
: > "${TREE_PIDS}.spent"
exec sleep 600
"""
# What it was given, then a process of its own and a search that ran.
STARTS = """
printf '%s\\n' "${PYTHONPATH}" "${HYPOTHESIS_STORAGE_DIRECTORY}" \
  "${ORG_FINDINGS-unset}" > "${TREE_PIDS}.env"
sleep 600 & note "$!"
"""
REACHES = """
mkdir -p "${HYPOTHESIS_STORAGE_DIRECTORY}/examples/key"
: > "${HYPOTHESIS_STORAGE_DIRECTORY}/examples/key/entry"
"""
# What a stand-in fuzzer prints, on both streams, and how a log shows it.
PRINTS = """
printf 'drawn \\377\\n'
echo '::error::tried' >&2
"""
PRINTED = "drawn \\xff\n\\::error::tried\n"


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


@pytest.fixture
def budget(tool: sessions.Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the search 9 s, spent when the planted fuzzer says so."""

    def clock() -> float:
        return 9.0 if Path(f"{tool.pids}.spent").exists() else 0.0

    waiting = types.SimpleNamespace(monotonic=clock, sleep=time.sleep)
    monkeypatch.setattr(property_runner, "time", waiting)
    monkeypatch.setenv("FUZZ_SECONDS", "9")


@pytest.fixture
def fuzzing(
    tool: sessions.Tree,
    labelled: Callable[[str], None],
    reading: Reading,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Callable[[str, int], tuple[int, str]]:
    """Run a planted fuzzer over one file.

    Returns:
        A function that takes the fuzzer's body and how many failures it
        recorded, and gives the run's status and its log, both streams in the
        order they were written.

    """

    def fuzz(body: str, recorded: int) -> tuple[int, str]:
        reading.red = recorded
        monkeypatch.setattr(property_runner, "fuzzer", lambda _: [tool.tool(body)])
        monkeypatch.setattr(sys, "stderr", sys.stdout)
        labelled("fuzz")
        status = property_runner.run(
            "fuzz", [Path("prop_x.py")], {}, pytest_main=Pytest((0, []))
        )
        return status, capfd.readouterr().out

    return fuzz


@pytest.mark.usefixtures("budget")
def test_a_search_that_held_writes_none_of_the_fuzzers_output(
    fuzzing: Callable[[str, int], tuple[int, str]],
) -> None:
    """It is in the run's scratch storage, and the log is the belt's own lines."""
    status, log = fuzzing(f"{PRINTS}{REACHES}{SPENT}", 0)
    assert (status, log) == (0, HELD)
    kept = Path(os.environ[property_runner.STORAGE]) / "fuzzer.log"
    assert kept.read_bytes() == b"drawn \xff\n::error::tried\n"


@pytest.mark.usefixtures("budget")
@pytest.mark.parametrize("ends", [SPENT, "exit 1\n"], ids=["spent", "early"])
def test_a_recorded_failure_writes_none_of_the_fuzzers_output(
    ends: str, fuzzing: Callable[[str, int], tuple[int, str]]
) -> None:
    """It recorded one: exit 1, and the finding alone.

    Whether or not the search ran its budget: HypoFuzz ends when every test
    has a failing input.
    """
    status, log = fuzzing(f"{PRINTS}{REACHES}{ends}", 1)
    assert (status, log) == (
        1,
        f"{SEARCHED}{FUZZ_LABEL}: prop_x.py::test_x: found\n",
    )


@pytest.mark.usefixtures("budget")
@pytest.mark.parametrize("ended", [0, 1])
def test_a_search_that_ended_early_writes_the_fuzzers_output_above_its_finding(
    ended: int, fuzzing: Callable[[str, int], tuple[int, str]]
) -> None:
    """The fuzzer stopped by itself, whatever its status, and saved nothing."""
    status, log = fuzzing(f"{PRINTS}exit {ended}\n", 0)
    said = (
        f"{SEARCHED}{PRINTED}{FUZZ_LABEL}: the search ended before its 9s"
        f" (exit {ended}), and no failing input it saved says why; its output is"
        " above\n"
    )
    assert (status, log) == (1, said)


@pytest.mark.usefixtures("budget")
@pytest.mark.parametrize("held", [(), ("key/entry", "other/entry")])
def test_a_search_that_reached_no_test_writes_the_fuzzers_output_above_its_finding(
    held: tuple[str, ...],
    fuzzing: Callable[[str, int], tuple[int, str]],
    reading: Reading,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """It added no entry, to a database an earlier search left or to none.

    Its budget went on starting: nothing was searched, so nothing is read,
    and an earlier search's record is not taken for its own.
    """
    monkeypatch.setenv(property_runner.STORAGE, str(tmp_path))
    for name in held:
        entry = tmp_path / "examples" / name
        entry.parent.mkdir(parents=True)
        entry.touch()
    status, log = fuzzing(f"{PRINTS}{SPENT}", 1)
    assert reading.calls == []
    said = (
        f"{SEARCHED}{PRINTED}{FUZZ_LABEL}: the search reached no test in its 9s;"
        " its output is above\n"
    )
    assert (status, log) == (1, said)


@pytest.mark.usefixtures("budget")
def test_a_search_that_adds_to_a_kept_database_is_read(
    fuzzing: Callable[[str, int], tuple[int, str]],
    reading: Reading,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """One entry more, under a key the last search had, and one it took away."""
    monkeypatch.setenv(property_runner.STORAGE, str(tmp_path))
    kept = tmp_path / "examples/key"
    kept.mkdir(parents=True)
    (kept / "fixed").touch()
    took = 'rm "${HYPOTHESIS_STORAGE_DIRECTORY}/examples/key/fixed"\n'
    status, log = fuzzing(f"{REACHES}{took}{SPENT}", 0)
    assert (status, log, len(reading.calls)) == (0, HELD, 1)


@pytest.mark.usefixtures("budget")
def test_a_fuzzer_that_never_ends_is_ended_and_its_record_read(
    tool: sessions.Tree,
    reading: Reading,
    labelled: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """At its budget nothing it started is left, and what it recorded is read.

    It was given the tree on its path and this run's storage directory, and
    none of the belt's own variables. The search's first line is out before it.
    """
    body = f"{STARTS}{REACHES}{SPENT}"
    monkeypatch.setattr(property_runner, "fuzzer", lambda _: [tool.tool(body)])
    monkeypatch.setenv("ORG_FINDINGS", str(tool.folder / "findings"))
    stub = Pytest((0, []))
    labelled("fuzz")
    out = flushed()
    status = property_runner.run("fuzz", [Path("prop_x.py")], {}, pytest_main=stub)
    assert (status, tool.left(), len(reading.calls)) == (0, [], 1)
    assert out.at[0] == SEARCHED
    assert Path(f"{tool.pids}.env").read_text().splitlines() == [
        str(ROOT),
        os.environ[property_runner.STORAGE],
        "unset",
    ]


def test_a_fuzzer_that_ends_by_itself_gives_its_status(tool: sessions.Tree) -> None:
    """Well inside its budget: the search returns at once, with the status."""
    output = tool.folder / "output"
    assert property_runner.searched([tool.tool("exit 3\n")], 600, output) == 3


def test_the_search_stops_when_its_budget_is_spent(
    tool: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At the budget's last second and not a look after it."""
    output = tool.folder / "output"
    clock = iter([100.0, 101.0, 105.0])
    slept: list[float] = []
    with monkeypatch.context() as patched:
        patched.setattr(
            property_runner,
            "time",
            types.SimpleNamespace(monotonic=lambda: next(clock), sleep=slept.append),
        )
        ended = property_runner.searched([tool.tool("exec sleep 600\n")], 5, output)
    assert (ended, slept) == (None, [session.TICK])


# The real fuzzer, over a planted file (#3806).
PLANTED = Path("prop_planted.py")
# One failing property twice: Hypothesis's own run keys the plain one
# otherwise than the fuzzer does, and the parametrized one the same.
FAILING = """\
import pytest
from hypothesis import given, strategies as st


@given(st.integers())
def test_plain(n):
    assert n < 1000


@pytest.mark.parametrize("top", [1000])
@given(n=st.integers())
def test_parametrized(n, top):
    assert n < top
"""
# A property whose own text stays as it is while the code it tests is fixed.
CALLS = """\
from code_under_test import holds
from hypothesis import given, strategies as st


@given(st.integers())
def test_calls(n):
    assert holds(n)
"""
# A fixture that raises, in words no UTF-8 file can carry.
BROKEN = """\
import pytest
from hypothesis import given, strategies as st


@pytest.fixture
def broken():
    raise OSError("no \\udcff")


@given(n=st.integers())
def test_broken(broken, n):
    pass
"""
# A failure no second try gives: HypoFuzz keeps it as it found it, unshrunk.
ONCE = """\
from hypothesis import given, strategies as st

CALLS = []


@given(st.just(7))
def test_once(n):
    CALLS.append(n)
    assert len(CALLS) != 5
"""
FAILED = (
    "the search found an input that fails it — commit it as an @example row with"
    " its fix:"
)


def in_this_process(
    monkeypatch: pytest.MonkeyPatch, record: Callable[[list[str]], None]
) -> None:
    """Stand in for the process that reads a search's record."""

    def here(argv: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        record(argv[4:])
        return subprocess.CompletedProcess(argv, 0, b"")

    own = types.SimpleNamespace(run=here, PIPE=None, STDOUT=None)
    monkeypatch.setattr(property_runner, "subprocess", own)


class Fuzzed:
    """The real fuzzer over the working directory's planted file."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold the storage this run was given."""
        self.monkeypatch = monkeypatch
        self.storage = Path(os.environ[property_runner.STORAGE])

    def holding(self, *words: str) -> list[Path]:
        """List the database's entries that hold every one of some words.

        Returns:
            Their paths. One the fuzzer took away meanwhile is not one.

        """
        held: list[Path] = []
        for path in (self.storage / "examples").rglob("*"):
            try:
                text = path.read_bytes()
            except IsADirectoryError, FileNotFoundError:
                continue
            if all(word.encode() in text for word in words):
                held.append(path)
        return held

    def spent(self, when: Callable[[], bool]) -> None:
        """Spend the budget once the database says so, and at its end at last."""

        def clock() -> float:
            return math.inf if when() else time.monotonic()

        waiting = types.SimpleNamespace(monotonic=clock, sleep=time.sleep)
        self.monkeypatch.setattr(property_runner, "time", waiting)

    def search(self, when: Callable[[], bool]) -> list[str]:
        """Search the planted file until `when`.

        Returns:
            The arguments its record is read with.

        """
        self.spent(when)
        argv = property_runner.fuzzer([PLANTED])
        assert property_runner.searched(argv, 300, self.storage / "log") is None
        return argv[argv.index("--") + 1 :]


@pytest.fixture
def fuzzed(
    pytester: pytest.Pytester,
    labelled: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Fuzzed:
    """Ready the real fuzzer, on one core, in a directory of the row's own.

    `pytester` gives the directory, and puts back the modules a reading in
    this process imports.

    Returns:
        The fuzzer.

    """
    sessions.bare(monkeypatch)
    labelled("fuzz")
    monkeypatch.setenv(property_runner.STORAGE, str(pytester.path / "storage"))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.setenv("FUZZ_SECONDS", "300")
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    (pytester.path / "storage").mkdir()
    return Fuzzed(monkeypatch)


@pytest.fixture
def plugin(
    fuzzed: Fuzzed, monkeypatch: pytest.MonkeyPatch
) -> Generator[types.ModuleType]:
    """Import the plugin itself, for a row to read a record in this process.

    The Hypothesis it brings takes the interpreter's one tracing slot, and
    gives it up as the row ends.

    Yields:
        The module.

    """
    del fuzzed
    monkeypatch.delitem(sys.modules, property_runner.PLUGIN)
    yield importlib.import_module(property_runner.PLUGIN)
    sys.modules["hypothesis.internal.branches"].uninstall()


def test_a_real_search_that_finds_a_failure_is_red_with_its_input(
    fuzzed: Fuzzed, capfd: pytest.CaptureFixture[str]
) -> None:
    """Plain and parametrized alike: each named, with its input and its why."""
    PLANTED.write_text(FAILING)
    fuzzed.spent(
        lambda: all(
            fuzzed.holding('"failed"', name, "n=1000,")
            for name in ("test_plain(", "test_parametrized(")
        )
    )
    assert property_runner.guided(FUZZ_LABEL, [PLANTED]) == 1
    err = capfd.readouterr().err
    where = Path.cwd() / PLANTED
    assert (
        f"{FUZZ_LABEL}: prop_planted.py::test_plain: {FAILED}\n"
        "  test_plain(\n"
        "      n=1000,\n"
        "  )\n"
        f"  AssertionError at {where}:7\n"
        "  n = 1000\n"
    ) in err
    assert (
        f"{FUZZ_LABEL}: prop_planted.py::test_parametrized[1000]: {FAILED}\n"
        "  test_parametrized(\n"
        "      top=1000,\n"
        "      n=1000,\n"
        "  )\n"
        f"  AssertionError at {where}:13\n"
        "  n = 1000, top = 1000\n"
    ) in err


def test_a_failure_the_fuzzer_has_marked_fixed_is_no_finding(
    fuzzed: Fuzzed, plugin: types.ModuleType
) -> None:
    """One search records it; the next, over the fixed code, takes it back."""
    code = Path("code_under_test.py")
    PLANTED.write_text(CALLS)
    code.write_text("def holds(n):\n    return n < 1000\n")
    args = fuzzed.search(lambda: bool(fuzzed.holding('"failed"', "n=1000,")))
    assert {each.test for each in plugin.recorded(args)} == {
        "prop_planted.py::test_calls"
    }
    failures = fuzzed.holding('"failed"', "n=1000,")
    code.write_text("def holds(n):\n    return True\n")
    fuzzed.search(lambda: not all(path.exists() for path in failures))
    assert plugin.recorded(args) == []


def test_a_test_the_fuzzer_could_not_run_is_red(
    fuzzed: Fuzzed,
    plugin: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its fixture raised: named, with the traceback, every character printable."""
    PLANTED.write_text(BROKEN)
    fuzzed.spent(lambda: bool(fuzzed.holding("OSError: no ", '"nodeid"')))
    in_this_process(monkeypatch, lambda args: plugin.record(*args))
    assert property_runner.guided(FUZZ_LABEL, [PLANTED]) == 1
    first, *lines = capfd.readouterr().err.splitlines()
    assert first == (
        f"{FUZZ_LABEL}: prop_planted.py::test_broken: the search could not run it:"
    )
    assert lines[0] == "  Traceback (most recent call last):"
    assert lines[-1] == "  OSError: no \\udcff"


def test_a_failure_no_second_try_gives_is_red(
    fuzzed: Fuzzed, plugin: types.ModuleType
) -> None:
    """By its input: HypoFuzz keeps it, and does not mark it fixed."""
    PLANTED.write_text(ONCE)
    args = fuzzed.search(lambda: bool(fuzzed.holding('"phase": "failed"')))
    [once] = plugin.recorded(args)
    assert (once.test, once.kind) == ("prop_planted.py::test_once", "input")
    lines = once.told.splitlines()
    assert lines[:4] == [
        *("test_once(", "    n=7,", ")"),
        f"AssertionError at {Path.cwd() / PLANTED}:9",
    ]
    assert lines[-1] == "prop_planted.py:9: AssertionError"


def test_a_failure_saved_without_its_observation_is_tried_again(
    fuzzed: Fuzzed,
    plugin: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Red, moved to the corpus, and an ordinary failure after the next search.

    HypoFuzz saves an input's choices first and what they gave second, and
    passes over a failure that has the first alone. The next search's code
    fails for that one input, which none of its literals is, so what it
    records it has from the corpus.
    """
    code = Path("code_under_test.py")
    PLANTED.write_text(CALLS)
    code.write_text("def holds(n):\n    return n < 1000\n")
    args = fuzzed.search(lambda: bool(fuzzed.holding('"phase": "failed"')))
    for path in fuzzed.holding('"failed"', '"representation"'):
        path.unlink()
    in_this_process(monkeypatch, lambda args: plugin.record(*args))
    assert property_runner.found([PLANTED], fuzzed.storage / "recorded.json") == 1
    assert capfd.readouterr().err == (
        f"{FUZZ_LABEL}: prop_planted.py::test_calls: the search found an input that"
        " fails it, and ended before it saved its account, only the choices that"
        " make it — the next search tries it again:\n"
        "  (1000,)\n"
    )
    assert plugin.recorded(args) == []
    [target] = plugin.collect_tests(args).fuzz_targets
    assert (1000,) in target.database.corpus.fetch(target.database_key)
    code.write_text("def holds(n):\n    return n ^ 5 != 1005\n")
    fuzzed.search(lambda: bool(fuzzed.holding('"failed"', "n=1000,")))
    assert {(each.test, each.kind) for each in plugin.recorded(args)} == {
        ("prop_planted.py::test_calls", "input")
    }


@pytest.mark.parametrize(
    ("written", "why"),
    [
        ({}, "the record is not a list"),
        ([0], "a fact is not a list"),
        ([["prop_x.py::test_x", "input", 0]], "a fact's part is not a string"),
    ],
)
def test_a_record_of_another_shape_is_refused(
    written: object, why: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each part is read as what it is, by name."""

    def record(args: list[str]) -> None:
        Path(args[0]).write_text(json.dumps(written))

    in_this_process(monkeypatch, record)
    with pytest.raises(findings.RefusedError) as refused:
        property_runner.found([PLANTED], tmp_path / "recorded.json")
    assert str(refused.value) == why


@pytest.mark.parametrize(("broken", "status"), [(PLANTED.name, 2), ("conftest.py", 4)])
def test_a_record_that_cannot_be_read_is_refused_in_pytests_words(
    broken: str, status: int, fuzzed: Fuzzed
) -> None:
    """The tests no longer collect: refused, and never read as no failure.

    pytest says why on its output for a test file, and on its error stream
    for a conftest.
    """
    PLANTED.write_text(CALLS)
    Path(broken).write_text("import nowhere\n")
    with pytest.raises(findings.RefusedError) as refused:
        property_runner.found([PLANTED], fuzzed.storage / "recorded.json")
    assert str(refused.value) == (
        f"the search's record could not be read (exit {status}):"
    )
    assert "E   ModuleNotFoundError: No module named 'nowhere'" in refused.value.detail


class Pool(ThreadPoolExecutor):
    """The executor, recording the workers each was made with."""

    made: ClassVar[list[int]] = []

    def __init__(self, max_workers: int) -> None:
        """Record the count and take it."""
        self.made.append(max_workers)
        super().__init__(max_workers)


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the workers of each pool the runner makes.

    Returns:
        The counts, in the order made.

    """
    monkeypatch.setattr(Pool, "made", [])
    monkeypatch.setattr(property_runner, "ThreadPoolExecutor", Pool)
    return Pool.made


@pytest.mark.parametrize("count", [1, 2])
def test_each_file_is_a_process_and_the_workers_run_at_once(
    count: int,
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    alone: Alone,
    pools: list[int],
) -> None:
    """ORG_TEST_WORKERS of the files at once, never two in one process.

    No test runs in the runner's own process either: a finding one writes
    would count against the run (#2621).
    """
    stub = Pytest((0, []))
    labelled("gate")
    files = [Path("prop_a.py"), Path("prop_b.py")]
    status = property_runner.run(
        "gate", files, {property_runner.WORKERS: str(count)}, pytest_main=stub
    )
    assert (status, capfd.readouterr().out) == (0, f"{GATE_LABEL}: 2 file(s) held\n")
    assert pools == [count]
    assert stub.calls[0][-4:] == ["prop_a.py", "prop_b.py", "--collect-only", "-q"]
    assert sorted(argv[-1] for argv in alone.calls) == ["prop_a.py", "prop_b.py"]


@pytest.fixture
def shard_one(
    labelled: Callable[[str], None], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Path:
    """Make `main` run shard 1/2 of the gate over a stand-in collection.

    Returns:
        The directory the shard records in.

    """
    labelled("gate")
    monkeypatch.setattr(
        property_runner,
        "run",
        functools.partial(property_runner.run, pytest_main=Pytest((0, []))),
    )
    monkeypatch.setenv(shard.VARIABLE, "1/2")
    monkeypatch.setenv(shard.TASK, GATE_LABEL)
    monkeypatch.setenv(shard.REPORTS, str(tmp_path / "reports"))
    return tmp_path / "reports"


@pytest.mark.usefixtures("shard_one")
def test_a_shard_runs_on_one_worker(
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    alone: Alone,
    pools: list[int],
) -> None:
    """ORG_SHARD=1/2 with workers to spare: its two files in turn, unrecorded."""
    monkeypatch.setenv(shard.REPORTS, "")
    monkeypatch.setenv(property_runner.WORKERS, "8")
    assert property_runner.main(["gate", "prop_a.py", "prop_b.py", "prop_c.py"]) == 0
    assert capfd.readouterr().out == (
        f"{GATE_LABEL}: shard 1/2, 2 of 3 file(s)\n{GATE_LABEL}: 2 file(s) held\n"
    )
    assert pools == [1]
    assert [argv[-1] for argv in alone.calls] == ["prop_a.py", "prop_c.py"]
    assert not any("--junitxml" in argv for argv in alone.calls)


def test_the_report_a_shard_keeps_is_a_testcase_a_file_and_no_more(
    tmp_path: Path,
) -> None:
    """The whole document, its names escaped."""
    reports = [tmp_path / "0.xml", tmp_path / "1.xml"]
    for report, file in zip(reports, ("a.py", "b&amp;.py"), strict=True):
        report.write_text(
            f'<testsuites><testcase file="{file}" time="2"/></testsuites>'
        )
    property_runner.join(reports, tmp_path / "joined.xml")
    assert (tmp_path / "joined.xml").read_text() == (
        '<testsuites><testcase file="a.py" time="2.0"/>'
        '<testcase file="b&amp;.py" time="2.0"/></testsuites>'
    )


def test_a_recording_shard_times_each_file_its_processes_reported(
    shard_one: Path, alone: Alone, handed: list[str]
) -> None:
    """Each process writes xunit1 of its own, and the shard keeps them as one.

    The file whose process died wrote none: it has no time, and the others
    keep theirs.
    """
    alone.answers = {"prop_c.py": (-9, "")}
    files = [f"prop_{x}.py" for x in "abcde"]
    assert property_runner.main(["gate", *files]) == 1
    written = [argv[argv.index("--junitxml") + 1] for argv in alone.calls]
    assert len(set(written)) == len(written)
    assert alone.calls == [
        [
            *(*handed, "--hypothesis-profile=gate", "-q"),
            *("--junitxml", report, "-o", "junit_family=xunit1", file),
        ]
        for report, file in zip(written, files[::2], strict=True)
    ]
    assert shard_times.collect(shard_one) == {
        GATE_LABEL: {"prop_a.py": 2.5, "prop_e.py": 2.5}
    }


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


def greatest(bound: int) -> int:
    """Stand in for `random.randrange`: the greatest number it draws.

    Returns:
        The number before the bound.

    """
    return bound - 1


def test_an_audit_with_no_seed_draws_64_bits_and_prints_them(
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    alone: Alone,
) -> None:
    """No seed: 64 bits drawn, printed, handed on."""
    monkeypatch.setattr(random, "randrange", greatest)
    stub = Pytest((0, []))
    labelled("audit")
    status = property_runner.run("audit", [Path("prop_x.py")], {}, pytest_main=stub)
    seed = (1 << 64) - 1
    said = f"{AUDIT_LABEL}: seed {seed} (reproduce: ORG_PROPERTY_SEED={seed})\n"
    held = f"{AUDIT_LABEL}: 1 file(s) held\n"
    assert (status, capfd.readouterr().out) == (0, said + held)
    assert f"--hypothesis-seed={seed}" in alone.calls[0]


@pytest.mark.parametrize("given", ["seven", "²", LONG], ids=["word", "digit", "long"])
def test_an_audit_with_a_seed_that_is_no_number_is_refused(
    given: str, capfd: pytest.CaptureFixture[str], alone: Alone
) -> None:
    """A usage error before anything is said, collected or run (#3774)."""
    stub = Pytest()
    with pytest.raises(findings.RefusedError) as refused:
        property_runner.run(
            "audit",
            [Path("prop_x.py")],
            {"ORG_PROPERTY_SEED": given},
            pytest_main=stub,
        )
    assert refused.value.status == property_runner.EXIT_USAGE
    assert str(refused.value) == (
        "ORG_PROPERTY_SEED must be an integer from 0 to 18446744073709551615,"
        f" got '{given}'"
    )
    assert capfd.readouterr().out == ""
    assert (stub.calls, alone.calls) == ([], [])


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
    usage = "usage: belt property-runner [-h] {gate,audit,fuzz} ...\n"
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
