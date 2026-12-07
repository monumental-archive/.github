"""`belt property-runner`, in this process, over a stand-in pytest (#1332).

The task rows in test_python_properties.py start the runner as a child
of the task body, which nothing in their process measures; these rows
call `run` and `main` themselves. The plugin the runner loads has its
own rows, in test_property_profiles.py.
"""

from __future__ import annotations

import os
import re
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import shard
from belt.testing import property_runner
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable


# The runner in this process, over a stand-in pytest: the rows above
# start the task body, whose runner is a child they do not measure.
GATE_LABEL = property_runner.LABELS["gate"]
AUDIT_LABEL = property_runner.LABELS["audit"]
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


@fixture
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


# The runner over a stand-in pytest: collect, then run.
def test_a_held_run_collects_then_runs(
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Collected with no refusal, run, held: exit 0 and the count."""
    stub = Pytest((0, []), (0, []))
    labelled("gate")
    status = property_runner.run(
        "gate", [Path("a/prop_x.py")], {"ORG_TEST_WORKERS": "1"}, pytest_main=stub
    )
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{GATE_LABEL}: 1 file(s) held\n", "")
    collect, run = stub.calls
    assert collect[-3:] == ["a/prop_x.py", "--collect-only", "-q"]
    assert run[-1] == "a/prop_x.py"
    assert "--collect-only" not in run
    assert os.environ[property_runner.STORAGE]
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
    status = property_runner.run("gate", [Path("prop_x.py")], {}, pytest_main=stub)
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
    labelled: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """ORG_PROPERTY_SEED reproduces a run; the seed comes first."""
    stub = Pytest((0, []), (1, []))
    labelled("audit")
    status = property_runner.run(
        "audit",
        [Path("prop_x.py")],
        {"ORG_PROPERTY_SEED": "7", "ORG_TEST_WORKERS": "1"},
        pytest_main=stub,
    )
    out, err = capfd.readouterr()
    assert status == 1
    assert out == f"{AUDIT_LABEL}: seed 7 (reproduce: ORG_PROPERTY_SEED=7)\n"
    assert err == (
        f"{AUDIT_LABEL}: seed 7 — commit each falsifying example above as an"
        " @example row with its fix\n"
    )
    assert "--hypothesis-seed=7" not in stub.calls[0]
    assert [
        word for word in stub.calls[1] if word.startswith("--d") or "seed" in word
    ] == ["--hypothesis-seed=7", "--durations=10"]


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


@pytest.mark.parametrize("named", ["", "0", "x", "²"])
def test_workers_default_to_the_cores_at_most_eight(named: str) -> None:
    """ORG_TEST_WORKERS unset, zero or not a number: the cores, capped.

    `²` is a digit `int()` refuses (#2422).
    """
    cores = min(os.cpu_count() or 1, property_runner.MAX_WORKERS)
    assert property_runner.workers({property_runner.WORKERS: named}) == cores


@pytest.mark.parametrize("environ", [{}, {"ORG_PROPERTY_SEED": "²"}])
def test_an_audit_with_no_seed_chooses_and_prints_one(
    environ: dict[str, str],
    labelled: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No seed, or one that is no number: one is drawn, printed, handed on.

    `²` is a digit `int()` refuses (#2422).
    """
    stub = Pytest((0, []), (0, []))
    labelled("audit")
    status = property_runner.run(
        "audit", [Path("prop_x.py")], environ, pytest_main=stub
    )
    out = capfd.readouterr().out
    assert status == 0
    seed = re.fullmatch(
        rf"{AUDIT_LABEL}: seed (\d+) \(reproduce: ORG_PROPERTY_SEED=\1\)\n"
        rf"{AUDIT_LABEL}: 1 file\(s\) held\n",
        out,
    )
    assert seed is not None
    assert f"--hypothesis-seed={seed.group(1)}" in stub.calls[1]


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


@fixture
def ran(monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]) -> Ran:
    """Put a stand-in run under `main`, naming the gate's task.

    Returns:
        The stand-in, holding each call `main` made.

    """
    stand_in = Ran()
    monkeypatch.setattr(property_runner, "run", stand_in)
    monkeypatch.setenv("ORG_SHARD_REPORTS", "")
    as_task(GATE_LABEL)
    return stand_in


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


def test_a_named_shard_runs_its_share_in_one_process(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """2/2 of three files is the second sorted one, on one worker."""
    monkeypatch.setenv(shard.VARIABLE, "2/2")
    argv = ["gate", "c/prop_z.py", "a/prop_x.py", "b/prop_y.py"]
    assert property_runner.main(argv) == 0
    assert capfd.readouterr().out == f"{GATE_LABEL}: shard 2/2, 1 of 3 file(s)\n"
    ((_, files, environ),) = ran.calls
    assert files == [Path("b/prop_y.py")]
    assert environ[property_runner.WORKERS] == "1"


def test_a_shard_holding_no_file_says_so_and_runs_nothing(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """3/3 of two files holds none: exit 0, said, nothing run."""
    monkeypatch.setenv(shard.VARIABLE, "3/3")
    assert property_runner.main(["gate", "prop_a.py", "prop_b.py"]) == 0
    held = "holds none of the 2 file(s), skipped"
    assert capfd.readouterr().out == f"{GATE_LABEL}: shard 3/3 {held}\n"
    assert ran.calls == []


def test_a_shard_that_is_not_k_of_n_is_a_usage_error(
    ran: Ran, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """ORG_SHARD=3/2 is refused by name, exit 2, nothing run."""
    monkeypatch.setenv(shard.VARIABLE, "3/2")
    assert property_runner.main(["gate", "prop_a.py"]) == property_runner.EXIT_USAGE
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: ORG_SHARD='3/2' is not a shard (k/n, 1 <= k <= n)\n"
    )
    assert ran.calls == []


def test_no_plugin_loaded_is_no_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A collection that never loaded the plugin refused nothing."""
    monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
    assert property_runner.refused() == []
