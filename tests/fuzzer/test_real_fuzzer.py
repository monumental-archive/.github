"""What the belt reads of a search by the real fuzzer (#3806, #3926).

Each row starts `hypothesis fuzz` over a planted file and ends it once its
database says what the row waits for, so when it ends is the fuzzer's own
timing. The canon's `audit:real-fuzzer` runs them every night, and the gate
never: it holds the same readings over a database a row writes, in
tests/unit/test_property_runner.py.
"""

from __future__ import annotations

import math
import os
import time
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt.testing import property_runner
from tests.support import sessions
from tests.support import shared as support
from tests.support.fuzzed import FAILED, FAILING, PLANTED, in_this_process

if TYPE_CHECKING:
    from collections.abc import Callable

FUZZ_LABEL = property_runner.LABELS["fuzz"]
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
# The suites' own conftest, and a session fixture that keeps what it sees.
STATE = """\
import os

import pytest

pytest_plugins = ("tests.conftest",)


@pytest.fixture(scope="session")
def fixture_saw():
    return dict(os.environ)
"""
# A property that keeps what it and the fixture see, and writes a finding.
SEES = """\
import json
import os
from pathlib import Path

from belt import findings
from hypothesis import given, strategies as st


@given(n=st.integers())
def test_sees(fixture_saw, n):
    findings.finding("", "tried")
    saw = {"fixture": fixture_saw, "test": dict(os.environ)}
    Path("writing").write_text(json.dumps(saw))
    Path("writing").replace("saw.json")
"""


class Fuzzed:
    """The real fuzzer over the working directory's planted file."""

    def __init__(self, storage: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold the storage the search keeps its database in."""
        self.monkeypatch = monkeypatch
        self.storage = storage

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
def fuzzed(storage: Path, monkeypatch: pytest.MonkeyPatch) -> Fuzzed:
    """Ready the real fuzzer, on one core, in a directory of the row's own.

    Returns:
        The fuzzer.

    """
    sessions.bare(monkeypatch)
    monkeypatch.setenv("FUZZ_SECONDS", "300")
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    return Fuzzed(storage, monkeypatch)


def test_a_property_and_its_fixtures_see_nothing_of_the_job(
    fuzzed: Fuzzed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nor does a finding it writes reach the job's record (#3881).

    The shims directory is a run's own, and the fuzzer's collection, which is
    a run, has taken its away by the time a test is given its fixtures.
    """
    Path("conftest.py").write_text(STATE)
    PLANTED.write_text(SEES)
    monkeypatch.delenv("MISE_SHIMS_DIR")
    want = support.environment()
    temp = Path.cwd() / "runner-temp"
    temp.mkdir()
    monkeypatch.delenv("ORG_FINDINGS")
    for name, value in {
        "JOB": "leaked",
        "GIT_DIR": "/leaked",
        "GITHUB_JOB": "leaked",
        "RUNNER_TEMP": str(temp),
    }.items():
        monkeypatch.setenv(name, value)
    saw = Path("saw.json")
    fuzzed.search(saw.exists)
    assert decoded.json_file(saw) == {"fixture": want, "test": want}
    assert list(temp.iterdir()) == []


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
    fuzzed.search(lambda: not any(path.exists() for path in failures))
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
