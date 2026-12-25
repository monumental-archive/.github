"""Rows for `belt limited`, a program under its limits (#3164, #3173).

Each row calls `main` in this process, which is never forked: `os.fork` is
replaced by one side of it. On the child's side `os.execv`,
`resource.setrlimit` and `signal.signal` are recorders, so a row reads what
was set and what was handed on, in order; on the parent's, `os.wait4` answers
how the program ended. What the kernel does at each limit is read from the
real command, in tests/repo/test_limited.py.
"""

import hashlib
import os
import resource
import signal
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import findings, limited
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

GOMU = ["/bin/gomu", "run", "/a.go", "--timeout", "60", "--", "-failfast"]
CHILD = 4321
# What the child does first: each signal Python ignores is a default again.
DEFAULTS = [(signal.SIGPIPE, signal.SIG_DFL), (signal.SIGXFSZ, signal.SIG_DFL)]


class ExecdError(Exception):
    """The program the command would have become."""


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Be the child: record each limit set and the program handed on, in order.

    Returns:
        What was recorded.

    """
    calls: list[object] = []

    def execd(path: str, argv: list[str]) -> None:
        calls.append((path, argv))
        raise ExecdError

    def held(what: int, figures: tuple[int, int]) -> None:
        calls.append((what, figures))

    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(os, "execv", execd)
    monkeypatch.setattr(resource, "setrlimit", held)
    monkeypatch.setattr(signal, "signal", lambda *given: calls.append(given))
    return calls


@pytest.fixture
def ends(monkeypatch: pytest.MonkeyPatch) -> Callable[[int, float, float], None]:
    """Be the parent of a program that ends as the row says.

    Returns:
        The teller: the wait status, and the user and system seconds.

    """

    def tell(status: int, user: float, system: float) -> None:
        used = SimpleNamespace(ru_utime=user, ru_stime=system)

        def waited(child: int, options: int) -> tuple[int, int, SimpleNamespace]:
            assert (child, options) == (CHILD, 0)
            return child, status, used

        monkeypatch.setattr(os, "fork", lambda: CHILD)
        monkeypatch.setattr(os, "wait4", waited)

    return tell


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Make a mutation run's directory of limits.

    Returns:
        The directory.

    """
    made = tmp_path / "limits"
    made.mkdir()
    return made


def learnt(folder: Path) -> int:
    """Run the command with the directory of limits named.

    Returns:
        Its status.

    """
    return limited.main(["--data", "4096", "--limits", str(folder), *GOMU])


def files(folder: Path) -> dict[str, str]:
    """Read all a directory of limits holds.

    Returns:
        Each file's text by its name.

    """
    return {path.name: path.read_text() for path in folder.iterdir()}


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
    assert seen == [*DEFAULTS, *held, (GOMU[0], GOMU)]


def test_a_program_with_a_record_is_held_to_its_cpu_time(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ten times its 1.26 s and 30 more, by its file name, under the ceiling."""
    limited.record(folder, GOMU[0]).write_text("1.26\n")
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [
        *DEFAULTS,
        (resource.RLIMIT_DATA, (4096, 4096)),
        (resource.RLIMIT_CPU, (43, 43)),
        (GOMU[0], GOMU),
    ]


def test_a_program_with_no_record_has_no_cpu_limit(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program's record is not its own, nor its name's elsewhere."""
    limited.record(folder, "/bin/go").write_text("1.26\n")
    limited.record(folder, GOMU[0]).write_text("1.26\n")
    monkeypatch.chdir(folder)
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [*DEFAULTS, (resource.RLIMIT_DATA, (4096, 4096)), (GOMU[0], GOMU)]


def test_a_record_is_the_programs_name_and_its_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the program's file is does not count: go builds it anew each run."""
    monkeypatch.chdir(tmp_path)
    here = hashlib.sha256(os.fsencode(tmp_path.resolve())).hexdigest()
    want = tmp_path / f"cli.test.{here}.cpu"
    assert limited.record(tmp_path, "/go-build1/b001/cli.test") == want
    assert limited.record(tmp_path, "/go-build2/b131/cli.test") == want


@pytest.mark.parametrize(
    ("status", "want"),
    [(0, 0), (3 << 8, 3), (signal.SIGKILL, 137)],
    ids=["clean", "red", "a signal"],
)
def test_the_command_ends_as_the_program_did(
    ends: Callable[[int, float, float], None], status: int, want: int
) -> None:
    """Its status, and 128 with the signal's number."""
    ends(status, 0.5, 0.25)
    assert limited.main(["--data", "4096", *GOMU]) == want


def test_a_first_clean_run_records_its_cpu_time(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """User and system together, and nothing else is left beside it."""
    ends(0, 0.5, 0.25)
    assert learnt(folder) == 0
    assert files(folder) == {limited.record(folder, GOMU[0]).name: "0.75\n"}


@pytest.mark.parametrize(
    ("status", "want"), [(3 << 8, 3), (signal.SIGKILL, 137)], ids=["red", "a signal"]
)
def test_a_first_run_that_fails_records_nothing(
    ends: Callable[[int, float, float], None], folder: Path, status: int, want: int
) -> None:
    """Only a clean run says what the program takes; no limit was there to end it."""
    ends(status, 60, 0)
    assert learnt(folder) == want
    assert files(folder) == {}


@pytest.mark.parametrize(
    ("status", "user", "ended"),
    [
        (signal.SIGKILL, 39.7496, "tool\ngomu\n"),
        (signal.SIGXCPU, 39.75, "tool\ngomu\n"),
        (signal.SIGKILL, 41, "tool\ngomu\n"),
        (signal.SIGKILL, 39, "tool\n"),
        (1 << 8, 41, "tool\n"),
        (0, 41, "tool\n"),
    ],
    ids=["linux", "macos", "past it", "short of it", "red", "clean"],
)
def test_a_run_the_cpu_limit_ended_is_named(
    ends: Callable[[int, float, float], None],
    folder: Path,
    status: int,
    user: float,
    ended: str,
) -> None:
    """A signal, and the limit's 40 s used, user and system to the second."""
    record = limited.record(folder, GOMU[0])
    record.write_text("1\n")
    (folder / "ended").write_text("tool\n")
    ends(status, user, 0.25)
    learnt(folder)
    assert files(folder) == {record.name: "1\n", "ended": ended}


def test_a_command_under_a_ceiling_is_the_belts_own() -> None:
    """The belt started as every command is, the figure, then the command."""
    belt = [sys.executable, "-I", str(ROOT), "limited", "--data", "4096"]
    assert limited.under(4096, GOMU) == [*belt, *GOMU]
    assert limited.under(4096, [], Path("/run")) == [*belt, "--limits", "/run"]


def test_a_program_that_is_not_there_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's reason, the program named, a shell's status for it."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(signal, "signal", lambda *_given: None)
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
