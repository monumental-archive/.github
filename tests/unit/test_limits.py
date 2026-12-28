"""Rows for belt/limits.py: the commands a mutation run spells, and its counts."""

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, limits
from belt.tree import ROOT

if TYPE_CHECKING:
    from tests.support import standins

PROGRAM = ["/deps/unit", "--exact", "tests::a"]
# A compiler that knows its platform, and ends as the row says.
RUSTC = """#!/bin/sh
[ "$*" = "--print host-tuple" ] || exit 99
echo planted-unknown-host
exit {}
"""


def test_each_test_program_is_started_under_its_limits() -> None:
    """The belt as every command is started; the run's directory holds both."""
    belt = [sys.executable, "-I", str(ROOT), "limited"]
    held_ = ["--data", str(2 << 30), "--capped", "/run/capped"]
    capped = [*belt, *held_]
    run = Path("/run")
    assert limits.each_capped(run) == capped
    learning = [*capped, "--limits", "/run"]
    assert limits.each_program(run, None) == learning
    order = Path("/run/order.toml")
    assert limits.each_program(run, order) == [*learning, "--order", str(order)]
    assert limits.each_held(run) == [*learning, "--given"]


@pytest.mark.parametrize(
    ("data", "options"),
    [(None, []), (4096, ["--data", "4096", "--capped", "/run/capped"])],
    ids=["none", "a cap"],
)
def test_a_command_in_a_scope_is_systemds_then_the_belts(
    data: int | None, options: list[str]
) -> None:
    """A delegated scope of the user's, no argument rewritten on the way."""
    cap = None if data is None else limits.Cap(data, Path("/run/capped"))
    assert limits.scoped(PROGRAM, cap) == [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--expand-environment=no",
        "-p",
        "Delegate=yes",
        "--",
        sys.executable,
        "-I",
        str(ROOT),
        "limited",
        "--scope",
        *options,
        *PROGRAM,
    ]


@pytest.mark.parametrize(("cpus", "data"), [(4, 8 << 30), (None, 2 << 30)])
def test_a_whole_session_is_capped_at_a_program_for_each_cpu(
    monkeypatch: pytest.MonkeyPatch, cpus: int | None, data: int
) -> None:
    """2 GiB each; Python answers None where it cannot count the CPUs."""
    monkeypatch.setattr(os, "process_cpu_count", lambda: cpus)
    capped = Path("/run/capped")
    assert limits.whole_session(capped) == limits.Cap(data, capped)


def test_the_runs_a_limit_ended_are_counted_and_blamed(tmp_path: Path) -> None:
    """A line each; a file that is not there is none, and nothing is said."""
    capped = tmp_path / "capped"
    assert limits.noted(capped) == 0
    capped.write_text("a.test\nb.test\n")
    assert limits.noted(capped) == 2
    assert limits.blame(0) == ""
    assert limits.blame(2) == "; the memory cap ended a process of it"


def test_the_test_jobs_programs_are_capped_and_timed_as_it_says() -> None:
    """The mutation run's own cap, no CPU limit, and nothing it did not ask."""
    belt = [sys.executable, "-I", str(ROOT), "limited"]
    times = Path("/run/times")
    data, timed = ["--data", str(2 << 30)], ["--times", "/run/times"]
    assert limits.each_tested(None, capped=True) == [*belt, *data]
    assert limits.each_tested(times, capped=False) == [*belt, *timed]
    assert limits.each_tested(times, capped=True) == [*belt, *data, *timed]


def test_cargo_starts_each_program_by_a_command(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host's runner, as a list: a word with a space in it stays one."""
    store.plant(tmp_path / "rustc", RUSTC.format(0))
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    want = '--config=target.planted-unknown-host.runner=["/a b/python", "-I"]'
    assert limits.through(["/a b/python", "-I"]) == want


def test_a_compiler_that_names_no_host_is_refused(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By its command and its status."""
    store.plant(tmp_path / "rustc", RUSTC.format(3))
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    with pytest.raises(
        findings.RefusedError, match=r"^rustc --print host-tuple exited 3$"
    ) as refused:
        limits.host()
    assert refused.value.subject == "rust"


def test_a_run_is_given_each_tests_time_and_place(tmp_path: Path) -> None:
    """A record for each, and a place for each slow one alone (#3466).

    The slowest take nextest's last place, and one at half a second or less
    keeps nextest's own.
    """
    order = tmp_path / "order.toml"
    cpu = {"alpha::it tests::a": 0.75, "beta b": 0.01}
    wall = {"alpha::it tests::a": 2.6, "beta b": 0.5, "beta c": 250}
    limits.given(tmp_path, order, cpu, wall)
    assert limits.record(tmp_path, "alpha::it tests::a").read_text() == "0.75\n"
    assert limits.record(tmp_path, "beta b").read_text() == "0.01\n"
    assert len(list(tmp_path.glob("*.cpu"))) == 2
    assert order.read_text() == (
        "[[profile.default.overrides]]\n"
        "filter = 'binary_id(=alpha::it) & test(=tests::a)'\n"
        "priority = -3\n"
        "[[profile.default.overrides]]\n"
        "filter = 'binary_id(=beta) & test(=c)'\n"
        "priority = -100\n"
    )
