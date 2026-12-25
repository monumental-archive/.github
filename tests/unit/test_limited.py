"""Rows for `belt limited`, a program under its limits (#3211, #3173).

Each row calls `main` in this process, which is never forked: `os.fork` is
replaced by one side of it. On the child's side `os.execv`,
`resource.setrlimit` and `signal.signal` are recorders, so a row reads what
was set and what was handed on, in order; on the parent's, `os.wait4` answers
how the program ended. A row is on a platform with no cgroups unless it asks
for `scope`, which is Linux with a directory in the place of the kernel's:
what was written to each of its files is what the kernel would have been
told. What the kernel does at each limit is read from the real command, in
tests/repo/test_limited.py.
"""

import errno
import hashlib
import os
import resource
import signal
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Literal

import pytest

from belt import findings, limited
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

GOMU = ["/bin/gomu", "run", "/a.go", "--timeout", "60", "--", "-failfast"]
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
    return limited.main([*held(folder), "--limits", str(folder), *GOMU])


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
        limited.main([*held(folder), *GOMU])
    assert seen == [*DEFAULTS, (GOMU[0], GOMU)]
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
        limited.main([*held(folder), *GOMU])
    assert seen == [*DEFAULTS, (GOMU[0], GOMU)]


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
        limited.main([*held(folder), *GOMU])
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
        limited.main([*held(folder), *GOMU])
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
        limited.main([*held(folder), *GOMU])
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
        limited.main(["--scope", *options, *capped, *GOMU])
    assert seen == [*DEFAULTS, (GOMU[0], GOMU)]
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
        limited.main(["--scope", *GOMU])
    assert refused.value.subject == str(handed)


def test_a_program_with_no_record_is_under_the_cap_too(
    seen: list[object], scope: Path, folder: Path
) -> None:
    """The unmutated run is a program's first, and the cap holds it."""
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [*DEFAULTS, (GOMU[0], GOMU)]
    assert (scope / f"p{os.getpid()}" / "memory.max").read_text() == "4096"


@pytest.mark.usefixtures("scope")
def test_a_program_with_a_record_is_held_to_its_cpu_time(
    seen: list[object], folder: Path
) -> None:
    """Ten times its 1.26 s and 30 more, by its file name, under the cap."""
    limited.record(folder, GOMU[0], []).write_text("1.26\n")
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [
        *DEFAULTS,
        (resource.RLIMIT_CPU, (43, 43)),
        (GOMU[0], GOMU),
    ]


def test_a_program_with_no_record_has_no_cpu_limit(
    seen: list[object], folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program's record is not its own, nor its name's elsewhere."""
    limited.record(folder, "/bin/go", []).write_text("1.26\n")
    limited.record(folder, GOMU[0], []).write_text("1.26\n")
    monkeypatch.chdir(folder)
    with pytest.raises(ExecdError):
        learnt(folder)
    assert seen == [*DEFAULTS, (GOMU[0], GOMU)]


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
    [(0, "tool\n"), (1, "tool\ngomu\n"), (12, "tool\ngomu\n")],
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
    assert limited.main([*held(folder), *GOMU]) == 3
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

    monkeypatch.setattr(limited, "time", SimpleNamespace(sleep=waited))
    ends(0, 0.5, 0.25)
    assert limited.main([*held(folder), *GOMU]) == 0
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
        limited.main([*held(folder), *GOMU])


@pytest.mark.usefixtures("scope")
def test_a_child_that_could_make_no_group_ends_the_command_alike(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """It has said why; there is no group to close, and nothing to note."""
    ends(1 << 8, 0.5, 0.25)
    assert limited.main([*held(folder), *GOMU]) == 1
    assert files(folder) == {}


def test_a_record_is_the_programs_name_and_its_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the program's file is does not count: go builds it anew each run."""
    monkeypatch.chdir(tmp_path)
    here = hashlib.sha256(os.fsencode(tmp_path.resolve())).hexdigest()
    want = tmp_path / f"cli.test.{here}.cpu"
    assert limited.record(tmp_path, "/go-build1/b001/cli.test", []) == want
    assert limited.record(tmp_path, "/go-build2/b131/cli.test", []) == want


def test_a_record_known_by_arguments_is_theirs_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each of nextest's tests is one, however its words are cut (#3217)."""
    monkeypatch.chdir(tmp_path)
    known = f"{tmp_path.resolve()}\0--exact\0tests::a b"
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    want = tmp_path / f"unit.{digest}.cpu"
    assert limited.record(tmp_path, "/deps/unit", ["--exact", "tests::a b"]) == want
    assert limited.record(tmp_path, "/deps/unit", ["--exact tests::a", "b"]) != want


@pytest.mark.parametrize(
    ("options", "known"),
    [([], []), (["--by-arguments"], GOMU[1:])],
    ids=["without", "with"],
)
def test_the_command_knows_a_program_as_it_is_told_to(
    ends: Callable[[int, float, float], None],
    folder: Path,
    options: list[str],
    known: list[str],
) -> None:
    """Its arguments are in its record's name only where they are asked for."""
    ends(0, 0.5, 0.25)
    argv = [*held(folder), "--limits", str(folder), *options, *GOMU]
    assert limited.main(argv) == 0
    assert files(folder) == {limited.record(folder, GOMU[0], known).name: "0.75\n"}


def test_arguments_tell_programs_apart_for_their_limits_only(
    folder: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """With no record to name, the option is a mistake."""
    with pytest.raises(SystemExit) as ended:
        limited.main([*held(folder), "--by-arguments", *GOMU])
    assert ended.value.code == 2
    said = "error: --by-arguments says how --limits knows a program\n"
    assert capfd.readouterr().err.endswith(said)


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
    assert limited.main([*held(folder), *GOMU]) == want


def test_a_first_clean_run_records_its_cpu_time(
    ends: Callable[[int, float, float], None], folder: Path
) -> None:
    """User and system together, and nothing else is left beside it."""
    ends(0, 0.5, 0.25)
    assert learnt(folder) == 0
    assert files(folder) == {limited.record(folder, GOMU[0], []).name: "0.75\n"}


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
    record = limited.record(folder, GOMU[0], [])
    record.write_text("1\n")
    (folder / "ended").write_text("tool\n")
    ends(status, user, 0.25)
    learnt(folder)
    assert files(folder) == {record.name: "1\n", "ended": ended}


@pytest.mark.parametrize(
    ("known_by", "learning"),
    [
        ("name", ["--limits", "/run"]),
        ("arguments", ["--limits", "/run", "--by-arguments"]),
        (None, []),
    ],
)
def test_each_test_program_is_started_under_its_limits(
    known_by: Literal["name", "arguments"] | None, learning: list[str]
) -> None:
    """The belt as every command is started; the run's directory holds both."""
    belt = [sys.executable, "-I", str(ROOT), "limited"]
    held_ = ["--data", str(2 << 30), "--capped", "/run/capped"]
    words = limited.each_program(Path("/run"), known_by)
    assert words == [*belt, *held_, *learning]


@pytest.mark.parametrize(
    ("data", "options"),
    [(None, []), (4096, ["--data", "4096", "--capped", "/run/capped"])],
    ids=["none", "a cap"],
)
def test_a_command_in_a_scope_is_systemds_then_the_belts(
    data: int | None, options: list[str]
) -> None:
    """A delegated scope of the user's, no argument rewritten on the way."""
    cap = None if data is None else limited.Cap(data, Path("/run/capped"))
    assert limited.scoped(GOMU, cap) == [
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
        *GOMU,
    ]


@pytest.mark.parametrize(("cpus", "data"), [(4, 8 << 30), (None, 2 << 30)])
def test_a_whole_session_is_capped_at_a_program_for_each_cpu(
    monkeypatch: pytest.MonkeyPatch, cpus: int | None, data: int
) -> None:
    """2 GiB each; Python answers None where it cannot count the CPUs."""
    monkeypatch.setattr(os, "process_cpu_count", lambda: cpus)
    capped = Path("/run/capped")
    assert limited.whole_session(capped) == limited.Cap(data, capped)


def test_the_runs_a_limit_ended_are_counted_and_blamed(tmp_path: Path) -> None:
    """A line each; a file that is not there is none, and nothing is said."""
    capped = tmp_path / "capped"
    assert limited.noted(capped) == 0
    capped.write_text("a.test\nb.test\n")
    assert limited.noted(capped) == 2
    assert limited.blame(0) == ""
    assert limited.blame(2) == "; the memory cap ended a process of it"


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
    "options",
    [
        [],
        ["--data", "4096"],
        ["--capped", "/run/capped"],
        ["--scope", "--data", "4096"],
        ["--scope", "--capped", "/run/capped"],
    ],
    ids=["neither", "no file", "no figure", "scope no file", "scope no figure"],
)
def test_a_cap_is_a_figure_and_a_file(
    options: list[str], capfd: pytest.CaptureFixture[str]
) -> None:
    """No cap with nowhere to say that it ended a run, and no program with none."""
    with pytest.raises(SystemExit) as ended:
        limited.main([*options, *GOMU])
    assert ended.value.code == 2
    said = "error: a cap is --data and --capped, and is required without --scope\n"
    assert capfd.readouterr().err.endswith(said)
