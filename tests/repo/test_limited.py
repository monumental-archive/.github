"""`belt limited` started for real, as a mutation leg starts it (#3211, #3173).

The rows in process are tests/unit/test_limited.py's. On Linux each row's
session is a scope of the user's own systemd manager, so the cap is the
kernel's. The rows on it are Linux's alone: no other platform the canon's
tests run on has cgroups.
"""

import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from belt import limited, session
from belt.tree import ROOT
from tests.repo import support as repo_support
from tests.support import sessions

CAP = 256 << 20
# Takes 16 MiB at a time and never lets go. It stops at eight times the cap,
# so a cap that does not hold is this row's failure and never the machine's.
RUNAWAY = f"""
held = [bytearray(b"1" * (16 << 20)) for _ in range({8 * CAP // (16 << 20)})]
"""
# Threads that reserve five times the cap for their stacks and use almost
# none, all alive at once: what an honest suite did under a limit on
# reservation (#3211). Refused a thread, it ends and waits for no other.
RESERVES = f"""
import threading
threading.stack_size(8 << 20)
count = {5 * CAP // (8 << 20)}
met = threading.Barrier(count)
threads = [threading.Thread(target=met.wait, daemon=True) for _ in range(count)]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
print(f"{{count}} threads")
"""
# Leaves a process in a session of its own, where only the cap's group finds
# it, and says its id once it is there.
LEAVES = """
import subprocess
left = subprocess.Popen(
    ["sleep", "600"], start_new_session=True, stdout=subprocess.DEVNULL
)
print(left.pid)
"""
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="only Linux has cgroups, and so a memory cap"
)
# The command with a floor of 1 s, so a limit is reached in a second.
QUICK = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
from belt import limited
limited.FLOOR = 1
sys.exit(limited.main(sys.argv[1:]))
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Make a mutation run's directory of limits.

    Returns:
        The directory.

    """
    made = tmp_path / "limits"
    made.mkdir()
    return made


def run(
    command: list[str], cwd: Path, cap: limited.Cap | None = None
) -> tuple[int, str]:
    """Start a command in a session, with no cap of its own unless given one.

    Returns:
        Its status, and what its session wrote.

    """
    env = repo_support.environment(**sessions.reachable())
    return session.in_session(command, env, cwd, cap)


def under(folder: Path, *options: str) -> list[str]:
    """Spell the belt that caps a test program, its file in a directory.

    Returns:
        The command, the program left to follow.

    """
    cap = limited.Cap(CAP, folder / "capped")
    return limited.belt(*limited.held(cap), *options)


def shell(body: str, limits: Path) -> list[str]:
    """Spell a shell started under both limits, as a tool starts its tests.

    Returns:
        The command.

    """
    return [*under(limits, "--limits", str(limits)), "/bin/sh", "-c", body]


def test_the_program_is_in_the_session_the_leg_ends(tmp_path: Path) -> None:
    """A child of the leader, in its group, its arguments as typed."""
    body = 'echo $PPID; ps -o pgid= -p $$; echo "$1"'
    argv = [*under(tmp_path), "/bin/sh", "-c", body, "sh", "--"]
    status, said = run(argv, tmp_path)
    leader, group, argument = said.split()
    assert (status, group, argument) == (0, leader, "--")


def test_a_tools_words_reach_it_as_given(tmp_path: Path) -> None:
    """Through the scope and the belt: nothing in an argument is rewritten."""
    words = ["a${HOME}b", "$HOME", "${NOT_SET}", "$$", "--", "--data"]
    argv = ["/bin/sh", "-c", 'printf "%s\\n" "$@"', "sh", *words]
    assert run(argv, tmp_path) == (0, "".join(f"{word}\n" for word in words))


def test_a_tool_is_the_legs_child_where_and_with_what_it_is_given(
    tmp_path: Path,
) -> None:
    """The process the leg started, looked up by name, leading its session."""
    argv = ["sh", "-c", 'echo "$PPID $(ps -o pgid= -p $$) $$"; pwd -P']
    status, said = run(argv, tmp_path)
    who, where = said.splitlines()
    parent, group, own = map(int, who.split())
    assert (status, parent, group) == (0, os.getpid(), own)
    assert where == str(tmp_path.resolve())


def test_a_clean_run_leaves_a_record_of_its_cpu_time(folder: Path) -> None:
    """The first run that exits 0, in seconds."""
    assert run(shell("exit 0", folder), folder) == (0, "")
    (record,) = folder.iterdir()
    assert re.fullmatch(r"sh\.[0-9a-f]{64}\.cpu", record.name)
    assert 0 < float(record.read_text()) < 5


def test_one_name_in_two_directories_is_two_programs(
    folder: Path, tmp_path: Path
) -> None:
    """Two packages' test binaries of one name each keep their own record."""
    assert run(shell("exit 0", folder), tmp_path) == (0, "")
    assert run(shell("exit 0", folder), folder) == (0, "")
    assert len(list(folder.iterdir())) == 2


@pytest.mark.parametrize(
    ("options", "records", "held"),
    [([], 1, "30\n"), (["--by-arguments"], 2, "unlimited\n")],
    ids=["by name", "by arguments"],
)
def test_one_program_with_two_lists_of_arguments(
    folder: Path, options: list[str], records: int, held: str
) -> None:
    """The regression: a test binary's listing is not its tests' limit (#3217).

    nextest starts it with one list, then with another. Known by them, each
    leaves its own record; known by its name alone, the second is held to
    the first's time, the floor here.
    """
    start = [*under(folder, "--limits", str(folder), *options), "/bin/sh", "-c"]
    assert run([*start, "exit 0"], folder) == (0, "")
    assert run([*start, "ulimit -t"], folder) == (0, held)
    assert len(list(folder.iterdir())) == records


def test_without_limits_nothing_is_recorded_or_limited(
    folder: Path, tmp_path: Path
) -> None:
    """The tool that starts the tests runs so, twice, with no CPU limit."""
    for _ in range(2):
        argv = [*under(folder), "/bin/sh", "-c", "ulimit -t"]
        assert run(argv, tmp_path) == (0, "unlimited\n")
    assert list(folder.iterdir()) == []
    assert list(tmp_path.iterdir()) == [folder]


def test_a_program_gets_the_default_sigpipe(folder: Path) -> None:
    """A writer whose reader has gone is ended, and does not complain."""
    assert run(shell("yes | head -n 1", folder), folder) == (0, "y\n")


def test_a_program_gets_the_default_sigxfsz(folder: Path) -> None:
    """A write past a file-size limit ends the writer, and is not an error."""
    body = "ulimit -f 0; exec head -c 1024 /dev/zero > file"
    assert run(shell(body, folder), folder) == (128 + signal.SIGXFSZ, "")


def test_a_red_run_exits_as_the_program_and_leaves_none(folder: Path) -> None:
    """Its own status through the command, and nothing recorded."""
    assert run(shell("exit 3", folder), folder) == (3, "")
    assert list(folder.iterdir()) == []


def test_a_program_that_loops_is_ended_and_named(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Held to a second of CPU time, whatever the clock says."""
    monkeypatch.chdir(folder)
    limited.record(folder, "/bin/sh", []).write_text("0\n")
    cap = limited.Cap(CAP, folder / "capped")
    options = [*limited.held(cap), "--limits", str(folder)]
    loop = ["/bin/sh", "-c", "while :; do :; done"]
    status, said = run([sys.executable, "-I", "-c", QUICK, *options, *loop], folder)
    # Linux kills at the limit; macOS sends the CPU limit's own signal.
    assert (status, said) == (137 if sys.platform == "linux" else 152, "")
    assert (folder / "ended").read_text() == "sh\n"
    assert not (folder / "capped").exists()


@LINUX
def test_a_program_that_reserves_more_than_its_cap_is_not_refused(
    folder: Path,
) -> None:
    """The regression: what counts is the memory in use (#3211)."""
    program = [sys.executable, "-I", "-c", RESERVES]
    assert run([*under(folder), *program], folder) == (0, "160 threads\n")
    assert list(folder.iterdir()) == []


@LINUX
def test_a_program_that_allocates_without_end_is_ended_and_named(
    folder: Path,
) -> None:
    """The kernel kills it at the cap, and the run is written down."""
    program = [sys.executable, "-I", "-c", RUNAWAY]
    assert run([*under(folder), *program], folder) == (137, "")
    assert (folder / "capped").read_text() == f"{Path(sys.executable).name}\n"


@LINUX
def test_a_session_under_a_cap_is_ended_and_named(folder: Path) -> None:
    """A tool whose tests start through no hook: the scope's first process caps it."""
    cap = limited.Cap(CAP, folder / "capped")
    program = [sys.executable, "-I", "-c", RUNAWAY]
    assert run(program, folder, cap) == (137, "")
    assert cap.capped.read_text() == f"{Path(sys.executable).name}\n"


@LINUX
def test_what_a_capped_program_left_behind_ends_with_it(folder: Path) -> None:
    """In a session of its own, so the leg's session does not hold it (#3211)."""
    program = [sys.executable, "-I", "-c", LEAVES]
    body = '"$@" > left; kill -0 "$(cat left)" 2> /dev/null || echo gone'
    argv = ["/bin/sh", "-c", body, "sh", *under(folder), *program]
    assert run(argv, folder) == (0, "gone\n")


@LINUX
def test_a_cap_outside_a_delegated_scope_is_refused(folder: Path) -> None:
    """The kernel's reason and the file, and the program never starts."""
    done = subprocess.run(
        [*under(folder), "/bin/echo", "started"],
        env=repo_support.environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    group = re.escape(str(limited.own().parent))
    said = "the memory cap cannot be set: Permission denied"
    assert re.fullmatch(rf"limited: {group}/p\d+: {said}\n", done.stderr)
    assert (done.returncode, done.stdout) == (1, "")
