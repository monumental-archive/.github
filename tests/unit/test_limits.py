"""Rows for belt/limits.py: the commands a mutation run spells, and its counts."""

import os
import sys
from pathlib import Path

import pytest

from belt import limits
from belt.tree import ROOT

PROGRAM = ["/deps/unit", "--exact", "tests::a"]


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
