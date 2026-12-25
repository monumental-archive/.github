"""Rows for `belt limited`, a program under a memory ceiling (#3164).

Each row calls `main` in this process with `os.execv` and
`resource.setrlimit` replaced by recorders, so a row reads what was set
and what was handed on, in order. What the kernel does at the ceiling is
read from the real command in a child, in tests/repo/test_limited.py.
"""

import os
import resource
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, limited
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

GOMU = ["/bin/gomu", "run", "/a.go", "--timeout", "60", "--", "-failfast"]


class ExecdError(Exception):
    """The program the command would have become."""


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record each limit set and the program handed on, in order.

    Returns:
        What was recorded.

    """
    calls: list[object] = []

    def execd(path: str, argv: list[str]) -> None:
        calls.append((path, argv))
        raise ExecdError

    def held(what: int, figures: tuple[int, int]) -> None:
        calls.append((what, figures))

    monkeypatch.setattr(os, "execv", execd)
    monkeypatch.setattr(resource, "setrlimit", held)
    return calls


@pytest.mark.parametrize(
    ("platform", "held"),
    [
        ("linux", [(resource.RLIMIT_DATA, (4096, 4096))]),
        ("darwin", []),
    ],
)
def test_the_ceiling_is_set_and_then_the_program_runs(
    seen: list[object],
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    held: list[object],
) -> None:
    """Its arguments as typed, `--` included; no ceiling where none is enforced."""
    monkeypatch.setattr(sys, "platform", platform)
    with pytest.raises(ExecdError):
        limited.main(["--data", "4096", *GOMU])
    assert seen == [*held, (GOMU[0], GOMU)]


def test_a_command_under_a_ceiling_is_the_belts_own() -> None:
    """The belt started as every command is, the figure, then the command."""
    assert limited.under(4096, GOMU) == [
        sys.executable,
        "-I",
        str(ROOT),
        "limited",
        "--data",
        "4096",
        *GOMU,
    ]


def test_a_program_that_is_not_there_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's reason, the program named, a shell's status for it."""
    monkeypatch.setattr(sys, "platform", "darwin")
    absent = str(tmp_path / "absent")
    with pytest.raises(
        findings.RefusedError, match=r"^No such file or directory$"
    ) as refused:
        limited.main(["--data", "4096", absent])
    assert (refused.value.subject, refused.value.status) == (absent, 127)


def test_a_ceiling_must_be_given(capfd: pytest.CaptureFixture[str]) -> None:
    """No figure is a usage error, never a program with no limit."""
    with pytest.raises(SystemExit) as ended:
        limited.main(GOMU)
    assert ended.value.code == 2
    assert "the following arguments are required: --data" in capfd.readouterr().err
