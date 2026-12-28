"""Rows for `belt limited`, a program under its limits (#3211, #3173).

Each row calls `main` in this process, which is never forked: `os.fork` is
replaced by one side of it. On the child's side `os.execve`,
`resource.setrlimit` and `signal.signal` are recorders, so a row reads what
was set and what was handed on, in order; on the parent's, `os.wait4` answers
how the program ended. A row about nextest's order has a real child, started
where the fork would be, and a clock of its own. A row is on a platform with
no cgroups unless it asks for `scope`, which is Linux with a directory in the
place of the kernel's: what was written to each of its files is what the
kernel would have been told. What the kernel does at each limit is read from
the real command, in tests/repo/test_limited.py.
"""

import errno
import hashlib
import os
import resource
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, limited, limits, locked

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

PROGRAM = ["/deps/unit", "--exact", "tests::a"]
CHILD = 4321
# What the child does first: each signal Python ignores is a default again.
DEFAULTS = [(signal.SIGPIPE, signal.SIG_DFL), (signal.SIGXFSZ, signal.SIG_DFL)]
# A capped group's `memory.events` as the kernel writes it (`ubuntu-26.04`),
# where it killed this many of the group's processes.
EVENTS = "low 0\nhigh 0\nmax 37\noom 1\noom_kill {}\noom_group_kill 0\n"


class ExecdError(Exception):
    """The program the command would have become."""


@pytest.fixture
def _no_cgroups(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hold a row off the machine's own cgroups, whatever it runs on.

    By the paths too, and not by the platform alone: a row whose code asked
    for a cap all the same would set one on the process that runs the tests.
    """
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(limited, "CGROUPS", tmp_path / "cgroup")
    monkeypatch.setattr(limited, "OWN", tmp_path / "own")


pytestmark = pytest.mark.usefixtures("_no_cgroups")


@pytest.fixture
def scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_cgroups: None) -> Path:
    """Be on Linux, in the `tool` group of a delegated scope.

    Returns:
        The scope's directory.

    """
    monkeypatch.setattr(sys, "platform", "linux")
    made = tmp_path / "cgroup" / "user.slice" / "run-1.scope"
    (made / "tool").mkdir(parents=True)
    limited.OWN.write_text("0::/user.slice/run-1.scope/tool\n")
    return made


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Be the child: record each limit set and the program handed on, in order.

    Returns:
        What was recorded.

    """
    calls: list[object] = []

    def execd(path: str, argv: list[str], _env: object) -> None:
        calls.append((path, argv))
        raise ExecdError

    def held(what: int, figures: tuple[int, int]) -> None:
        calls.append((what, figures))

    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(os, "execve", execd)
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
def lasts(monkeypatch: pytest.MonkeyPatch) -> Callable[[float, int], None]:
    """Be the parent of a real child nextest started for a test.

    Returns:
        The teller: the seconds the clock says it took, and its status.

    """
    monkeypatch.setenv("NEXTEST_BINARY_ID", "alpha::codec")
    monkeypatch.setenv("NEXTEST_TEST_NAME", "tests::a_slow")

    def tell(seconds: float, status: int = 0) -> None:
        readings = iter([1000.0, 1000.0 + seconds])
        clock = SimpleNamespace(monotonic=lambda: next(readings))
        argv = ["sh", "-c", f"exit {status}"]
        monkeypatch.setattr(limited, "time", clock)
        monkeypatch.setattr(
            os, "fork", lambda: os.posix_spawn("/bin/sh", argv, os.environ)
        )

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


def held(folder: Path) -> list[str]:
    """Spell a cap of 4096 bytes, its file in a directory.

    Returns:
        The command's two options.

    """
    return ["--data", "4096", "--capped", str(folder / "capped")]


def learnt(folder: Path) -> int:
    """Run the command with the directory of limits named.

    Returns:
        Its status.

    """
    return limited.main([*held(folder), "--limits", str(folder), *PROGRAM])


def ordered(folder: Path) -> tuple[int, str]:
    """Run the command with nextest's order named too.

    Returns:
        Its status, and what the order then holds after its first line.

    """
    order = folder / "order.toml"
    order.write_text("# first\n")
    options = [*held(folder), "--limits", str(folder), "--order", str(order)]
    status = limited.main([*options, *PROGRAM])
    return status, order.read_text().removeprefix("# first\n")


def block(priority: int) -> str:
    """Write out the place of the test `lasts` names.

    Returns:
        nextest's override, as TOML.

    """
    return (
        "[[profile.default.overrides]]\n"
        "filter = 'binary_id(=alpha::codec) & test(=tests::a_slow)'\n"
        f"priority = {priority}\n"
    )


def files(folder: Path) -> dict[str, str]:
    """Read all a directory of limits holds.

    Returns:
        Each file's text by its name.

    """
    return {path.name: path.read_text() for path in folder.iterdir()}


def test_the_cap_is_set_on_a_group_of_the_programs_own(
    seen: list[object], scope: Path, folder: Path
) -> None:
    """Beside the wrapper's group, by its process; its arguments as typed.

    No limit on reservation is set: that refuses a program for what it never
    uses, and tells nobody (#3211).
    """
    with pytest.raises(ExecdError):
        limited.main([*held(folder), *PROGRAM])
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]
    assert files(scope / f"p{os.getpid()}") == {
        "memory.max": "4096",
        "memory.swap.max": "0",
        "cgroup.procs": str(os.getpid()),
    }


def test_no_cap_is_set_where_there_are_no_cgroups(
    seen: list[object], folder: Path
) -> None:
    """The program alone, and nothing asked of a kernel that has none."""
    with pytest.raises(ExecdError):
        limited.main([*held(folder), *PROGRAM])
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]


@pytest.mark.parametrize("name", ["memory.max", "memory.swap.max", "cgroup.procs"])
def test_a_cap_the_kernel_refuses_is_refused_by_its_file(
    seen: list[object],
    scope: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """The kernel's reason and the file's name, and the program never starts."""
    write = Path.write_text

    def refusing(path: Path, text: str) -> int:
        if path.name == name:
            raise OSError(errno.EOPNOTSUPP, "Operation not supported")
        return write(path, text)

    monkeypatch.setattr(Path, "write_text", refusing)
    with pytest.raises(
        findings.RefusedError,
        match=r"^the memory cap cannot be set: Operation not supported$",
    ) as refused:
        limited.main([*held(folder), *PROGRAM])
    assert refused.value.subject == str(scope / f"p{os.getpid()}" / name)
    assert seen == []


def test_a_group_that_cannot_be_made_is_refused_by_its_name(
    seen: list[object], scope: Path, folder: Path
) -> None:
    """Where the scope is not this user's, or is not one."""
    group = scope / f"p{os.getpid()}"
    group.touch()
    with pytest.raises(
        findings.RefusedError, match=r"^the memory cap cannot be set: File exists$"
    ) as refused:
        limited.main([*held(folder), *PROGRAM])
    assert (refused.value.subject, seen) == (str(group), [])


def test_a_group_that_cannot_be_read_is_refused_by_the_kernels_file(
    scope: Path, folder: Path, tmp_path: Path
) -> None:
    """The file that says which group this process is in."""
    assert scope.is_dir()
    own = tmp_path / "own"
    own.unlink()
    with pytest.raises(
        findings.RefusedError,
        match=r"^the memory cap cannot be set: No such file or directory$",
    ) as refused:
        limited.main([*held(folder), *PROGRAM])
    assert refused.value.subject == str(own)


@pytest.mark.parametrize(
    "options", [[], ["--data", "4096"]], ids=["the tool", "under a cap"]
)
def test_a_scopes_first_process_readies_it(
    seen: list[object],
    scope: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    """It leaves the scope for `tool`, then hands memory down to its groups.

    A tool with no cap is this process; one with a cap has a group beside
    `tool`, by the file that says where this process has moved to.
    """
    (scope / "tool").rmdir()
    own = limited.OWN
    own.write_text("0::/user.slice/run-1.scope\n")
    write = Path.write_text
    order: list[str] = []

    def moving(path: Path, text: str) -> int:
        order.append(str(path.relative_to(scope)))
        if path == scope / "tool" / "cgroup.procs":
            write(own, "0::/user.slice/run-1.scope/tool\n")
        return write(path, text)

    monkeypatch.setattr(Path, "write_text", moving)
    capped = ["--capped", str(folder / "capped")] if options else []
    with pytest.raises(ExecdError):
        limited.main(["--scope", *options, *capped, *PROGRAM])
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]
    assert order[:2] == ["tool/cgroup.procs", "cgroup.subtree_control"]
    assert files(scope / "tool") == {"cgroup.procs": str(os.getpid())}
    assert (scope / "cgroup.subtree_control").read_text() == "+memory"
    assert (scope / f"p{os.getpid()}").is_dir() == bool(options)


def test_a_scope_that_hands_nothing_down_is_refused(scope: Path) -> None:
    """One systemd did not delegate: the file that refused is named."""
    (scope / "tool").rmdir()
    limited.OWN.write_text("0::/user.slice/run-1.scope\n")
    handed = scope / "cgroup.subtree_control"
    handed.mkdir()
    with pytest.raises(
        findings.RefusedError, match=r"^the memory cap cannot be set: Is a directory$"
    ) as refused:
        limited.main(["--scope", *PROGRAM])
    assert refused.value.subject == str(handed)


def test_a_program_with_no_record_is_under_the_cap_too(
    seen: list[object], scope: Path, folder: Path
) -> None:
    """The unmutated run is a program's first, and the cap holds it."""
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]
    assert (scope / f"p{os.getpid()}" / "memory.max").read_text() == "4096"


@pytest.mark.usefixtures("scope")
def test_a_program_with_a_record_is_held_to_its_cpu_time(
    seen: list[object], folder: Path
) -> None:
    """Ten times its 1.26 s and 30 more, by its file name, under the cap."""
    limited.record(folder, PROGRAM).write_text("1.26\n")
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [
        *DEFAULTS,
        (resource.RLIMIT_CPU, (43, 43)),
        (PROGRAM[0], PROGRAM),
    ]


def test_a_program_with_no_record_has_no_cpu_limit(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program's record is not its own, nor its name's elsewhere."""
    limited.record(folder, ["/deps/other", *PROGRAM[1:]]).write_text("1.26\n")
    limited.record(folder, PROGRAM).write_text("1.26\n")
    monkeypatch.chdir(folder)
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]


@pytest.fixture
def group(scope: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Plant the group of the program that ends, as the kernel keeps it.

    Removed, it is `gone` beside the row's other files, so a row can read
    what it was told. The first removal finds a process still in it.

    Returns:
        The group's directory.

    """
    planted = scope / f"p{CHILD}"
    planted.mkdir()
    answers = [errno.EBUSY]

    def rmdir(path: Path) -> None:
        if answers:
            raise OSError(answers.pop(), "Device or resource busy")
        path.rename(tmp_path / "gone")

    monkeypatch.setattr(os, "rmdir", rmdir)
    return planted


@pytest.mark.parametrize(
    ("kills", "capped"),
    [(0, "tool\n"), (1, "tool\nunit\n"), (12, "tool\nunit\n")],
    ids=["none", "one", "twelve"],
)
def test_a_run_the_memory_cap_ended_is_named(
    ends: Callable[[int, float, float], None],
    group: Path,
    folder: Path,
    kills: int,
    capped: str,
) -> None:
    """Once, however many the kernel killed, and with the program's status."""
    (group / "memory.events").write_text(EVENTS.format(kills))
    (folder / "capped").write_text("tool\n")
    ends(3 << 8, 0.5, 0.25)
    assert limited.main([*held(folder), *PROGRAM]) == 3
    assert files(folder) == {"capped": capped}


def test_a_programs_group_is_ended_until_it_is_gone(
    ends: Callable[[int, float, float], None],
    group: Path,
    folder: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What it left behind is killed again after a moment, not only once."""
    (group / "memory.events").write_text(EVENTS.format(0))
    waits: list[float] = []

    def waited(seconds: float) -> None:
        waits.append(seconds)
        (group / "cgroup.kill").unlink()

    clock = SimpleNamespace(sleep=waited, monotonic=time.monotonic)
    monkeypatch.setattr(limited, "time", clock)
    ends(0, 0.5, 0.25)
    assert limited.main([*held(folder), *PROGRAM]) == 0
    assert waits == [limited.TICK]
    assert not group.exists()
    assert (tmp_path / "gone" / "cgroup.kill").read_text() == "1"


def test_a_group_the_kernel_keeps_for_another_reason_is_not_waited_for(
    ends: Callable[[int, float, float], None],
    group: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a busy one can become free."""
    (group / "memory.events").write_text(EVENTS.format(0))

    def rmdir(_path: Path) -> None:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(os, "rmdir", rmdir)
    ends(0, 0.5, 0.25)
    with pytest.raises(PermissionError):
        limited.main([*held(folder), *PROGRAM])


@pytest.mark.usefixtures("scope")
def test_a_child_that_could_make_no_group_ends_the_command_alike(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """It has said why; there is no group to close, and nothing to note."""
    ends(1 << 8, 0.5, 0.25)
    assert limited.main([*held(folder), *PROGRAM]) == 1
    assert files(folder) == {}


def test_a_record_is_the_programs_name_its_directory_and_its_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each of nextest's tests is one, however its words are cut (#3217).

    Where the program's file is does not count.
    """
    monkeypatch.chdir(tmp_path)
    known = f"{tmp_path.resolve()}\0--exact\0tests::a b"
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    want = tmp_path / f"unit.{digest}.cpu"
    asked = ["--exact", "tests::a b"]
    assert limited.record(tmp_path, ["/deps/unit", *asked]) == want
    assert limited.record(tmp_path, ["/elsewhere/unit", *asked]) == want
    cut = ["/deps/unit", "--exact tests::a", "b"]
    assert limited.record(tmp_path, cut) != want


@pytest.mark.parametrize(
    ("status", "want"),
    [(0, 0), (3 << 8, 3), (signal.SIGKILL, 137)],
    ids=["clean", "red", "a signal"],
)
def test_the_command_ends_as_the_program_did(
    ends: Callable[[int, float, float], None], folder: Path, status: int, want: int
) -> None:
    """Its status, and 128 with the signal's number."""
    ends(status, 0.5, 0.25)
    assert limited.main([*held(folder), *PROGRAM]) == want


def test_a_first_clean_run_records_its_cpu_time(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """User and system together, and nothing else is left beside it."""
    ends(0, 0.5, 0.25)
    assert learnt(folder) == 0
    assert files(folder) == {limited.record(folder, PROGRAM).name: "0.75\n"}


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
        (signal.SIGKILL, 39.7496, "tool\nunit\n"),
        (signal.SIGXCPU, 39.75, "tool\nunit\n"),
        (signal.SIGKILL, 41, "tool\nunit\n"),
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
    record = limited.record(folder, PROGRAM)
    record.write_text("1\n")
    (folder / "ended").write_text("tool\n")
    ends(status, user, 0.25)
    learnt(folder)
    assert files(folder) == {record.name: "1\n", "ended": ended}


@pytest.mark.parametrize(
    ("seconds", "want"),
    [(3, block(-3)), (0.6, block(-1)), (250, block(-100)), (0.4, "")],
    ids=["slow", "a second, rounded", "the last place", "quick"],
)
def test_a_first_clean_run_takes_its_place_by_the_seconds_it_took(
    lasts: Callable[[float], None], folder: Path, seconds: float, want: str
) -> None:
    """After what the file holds; a quick test keeps nextest's own place (#3249)."""
    lasts(seconds)
    assert ordered(folder) == (0, want)
    assert limited.record(folder, PROGRAM).exists()


def test_a_run_that_fails_takes_no_place(
    lasts: Callable[[float, int], None], folder: Path
) -> None:
    """It says nothing of how long the test takes."""
    lasts(3, 1)
    assert ordered(folder) == (1, "")


def test_a_run_with_a_record_takes_no_second_place(
    lasts: Callable[[float], None], folder: Path
) -> None:
    """A mutant's run: its test has its place from the unmutated one."""
    limited.record(folder, PROGRAM).write_text("1.26\n")
    lasts(3)
    assert ordered(folder) == (0, "")


def test_a_run_given_no_order_writes_none(
    lasts: Callable[[float], None], folder: Path
) -> None:
    """An extension's, whose tests nextest does not start."""
    lasts(3)
    assert learnt(folder) == 0
    assert list(files(folder)) == [limited.record(folder, PROGRAM).name]


@pytest.mark.parametrize("name", ["NEXTEST_BINARY_ID", "NEXTEST_TEST_NAME"])
def test_a_program_started_for_no_test_has_no_place(
    lasts: Callable[[float], None],
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """Nextest's own listing is one: a filter takes both names."""
    lasts(3)
    monkeypatch.delenv(name)
    assert ordered(folder) == (0, "")


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("NEXTEST_BINARY_ID", "tests::it's tests::a_slow"),
        ("NEXTEST_TEST_NAME", "alpha::codec tests::it's"),
    ],
)
def test_a_name_that_holds_a_quote_is_refused(
    lasts: Callable[[float], None],
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    unit: str,
) -> None:
    """It would end the filter early: named, and nothing is written."""
    lasts(3)
    monkeypatch.setenv(name, "tests::it's")
    with pytest.raises(
        findings.RefusedError,
        match=r"^nextest cannot be told when to start it: its name holds a quote$",
    ) as refused:
        ordered(folder)
    assert refused.value.subject == unit
    assert (folder / "order.toml").read_text() == "# first\n"


def test_two_tests_that_end_at_once_leave_two_whole_blocks(
    lasts: Callable[[float], None], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One is halfway through its block when the other comes to write.

    The lock is a file beside the order: nextest reads the order itself.
    """
    lasts(3)
    order = folder / "order.toml"
    first, rest = block(-7)[:40], block(-7)[40:]
    asked: list[Path] = []
    take = locked.exclusive

    @contextmanager
    def meeting(path: Path) -> Generator[None]:
        asked.append(path)
        with order.open("a") as other:
            other.write(first)
            other.flush()
            other.write(rest)
        with take(path):
            yield

    monkeypatch.setattr(locked, "exclusive", meeting)
    assert ordered(folder) == (0, block(-7) + block(-3))
    assert asked == [folder / "order.toml.lock"]


def test_a_program_that_is_not_there_is_refused(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's reason, the program named, a shell's status for it."""
    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(signal, "signal", lambda *_given: None)
    absent = str(tmp_path / "absent")
    with pytest.raises(
        findings.RefusedError, match=r"^No such file or directory$"
    ) as refused:
        limited.main([*held(folder), absent])
    assert (refused.value.subject, refused.value.status) == (absent, 127)


def test_a_bare_name_is_looked_up(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As `subprocess` looks one up: a leg starts `cargo` so."""
    monkeypatch.setenv("PATH", "/tools")
    with pytest.raises(ExecdError):
        limited.main([*held(folder), "cargo", "mutants"])
    assert seen == [*DEFAULTS, (b"/tools/cargo", ["cargo", "mutants"])]


@pytest.mark.parametrize(
    ("options", "said"),
    [
        ([], "nothing to hold it to: give --data, --scope or --times"),
        (
            ["--capped", "/run/capped"],
            "--capped takes what a cap ended: give one with --data",
        ),
        (
            ["--scope", "--capped", "/run/capped"],
            "--capped takes what a cap ended: give one with --data",
        ),
    ],
    ids=["nothing", "no figure", "scope no figure"],
)
def test_a_program_is_held_to_something(
    options: list[str], said: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A command that would hold it to nothing, or read a file for nothing."""
    with pytest.raises(SystemExit) as ended:
        limited.main([*options, *PROGRAM])
    assert ended.value.code == 2
    assert capfd.readouterr().err.endswith(f"error: {said}\n")


@pytest.mark.parametrize(
    ("kills", "said"),
    [
        (0, ""),
        (
            1,
            "belt limited: unit: the memory cap of 4096 bytes ended a process of it\n",
        ),
    ],
    ids=["none", "one"],
)
def test_a_cap_with_no_file_says_what_it_ended(
    ends: Callable[[int, float, float], None],
    group: Path,
    capfd: pytest.CaptureFixture[str],
    kills: int,
    said: str,
) -> None:
    """On the test's own output, where nextest shows it (#3466)."""
    (group / "memory.events").write_text(EVENTS.format(kills))
    ends(signal.SIGKILL, 0.5, 0.25)
    assert limited.main(["--data", "4096", *PROGRAM]) == 137
    assert capfd.readouterr() == ("", said)


def test_a_timed_test_is_capped_where_it_is_asked(
    seen: list[object], scope: Path, folder: Path
) -> None:
    """Main's push holds a test and times it in one run (#3466)."""
    with pytest.raises(ExecdError):
        limited.main(["--data", "4096", "--times", str(folder / "times"), *PROGRAM])
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]
    assert (scope / f"p{os.getpid()}" / "memory.max").read_text() == "4096"


def timed(folder: Path) -> tuple[int, list[object]]:
    """Run the command for the gate's own test run, which times it.

    Returns:
        Its status, and each line the file then holds after its first.

    """
    times = folder / "times"
    times.write_text("first\n")
    status = limited.main(["--times", str(times), *PROGRAM])
    _, *lines = times.read_text().splitlines()
    return status, [decoded.load_json(line.encode()) for line in lines]


@pytest.mark.usefixtures("scope", "lasts")
def test_a_timed_test_is_held_to_nothing(seen: list[object], folder: Path) -> None:
    """No cap and no CPU limit, where there are cgroups to set one on (#3466)."""
    with pytest.raises(ExecdError):
        timed(folder)
    assert seen == [*DEFAULTS, (PROGRAM[0], PROGRAM)]


def test_a_timed_test_leaves_its_cpu_and_its_clock_time(
    lasts: Callable[[float], None],
    ends: Callable[[int, float, float], None],
    folder: Path,
) -> None:
    """User and system together, named as the nextest report names it (#3466)."""
    lasts(3)
    ends(0, 0.5, 0.25)
    line = {"unit": "alpha::codec tests::a_slow", "cpu": 0.75, "wall": 3.0}
    assert timed(folder) == (0, [line])


@pytest.mark.parametrize(
    ("status", "want"), [(3 << 8, 3), (signal.SIGKILL, 137)], ids=["red", "a signal"]
)
def test_a_timed_test_that_fails_leaves_no_time(
    lasts: Callable[[float], None],
    ends: Callable[[int, float, float], None],
    folder: Path,
    status: int,
    want: int,
) -> None:
    """Its status is the program's; what a failure took says nothing."""
    lasts(3)
    ends(status, 0.5, 0.25)
    assert timed(folder) == (want, [])


def test_a_timed_listing_leaves_no_time(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """Nextest started it for no test."""
    ends(0, 0.5, 0.25)
    assert timed(folder) == (0, [])


def test_a_nextest_tests_record_is_known_by_its_unit(
    lasts: Callable[[float], None], folder: Path
) -> None:
    """The name its times are kept under, so another run's can be given (#3466)."""
    lasts(3)
    assert learnt(folder) == 0
    (left,) = files(folder)
    assert left == limits.record(folder, "alpha::codec tests::a_slow").name


def given(folder: Path) -> int:
    """Run the command with the directory's times said to be another run's.

    Returns:
        Its status.

    """
    options = [*held(folder), "--limits", str(folder), "--given"]
    return limited.main([*options, *PROGRAM])


def test_a_test_with_no_time_given_leaves_none(
    lasts: Callable[[float], None], folder: Path
) -> None:
    """What runs is a mutant, which says nothing of the test (#3466)."""
    lasts(3)
    assert given(folder) == 0
    assert files(folder) == {}


def test_a_test_with_a_time_given_is_held_to_it(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ten times its 1.26 s and 30 more, as if this run had learnt it."""
    monkeypatch.setenv("NEXTEST_BINARY_ID", "alpha")
    monkeypatch.setenv("NEXTEST_TEST_NAME", "tests::a")
    limits.record(folder, "alpha tests::a").write_text("1.26\n")
    with pytest.raises(ExecdError):
        given(folder)
    assert (resource.RLIMIT_CPU, (43, 43)) in seen
