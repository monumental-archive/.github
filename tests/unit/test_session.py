"""Rows for a tool started as a session's leader, and its end (#3143, #3173).

The tool is a shell that leaves real processes behind
(tests/support/sessions.py). Told to stop, the leg is this process: the
shell signals its parent, and `outer_stops` holds what a stop would do
outside a session. A row starts its tool bare, as on a platform with no
cgroups, unless it asks what Linux is given: the scope's first process is the
belt, and rows that start it are tests/repo/test_limited.py's. What the
helpers themselves answer is held here too (#4022).
"""

import os
import signal
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import findings, limits, session
from tests.support import machine, sessions
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    from collections.abc import Callable

HOLDS_THE_OUTPUT = """
(sleep 20; echo late) & note "$!"
echo started
"""
CLOSES_ON_TERM = """
(trap 'echo closed; exit' TERM
  sleep 600 & note "$!"; echo > "${TREE_READY}"; wait) & note "$!"
read -r < "${TREE_READY}"
echo started
"""
IGNORES_TERM = """
(trap '' TERM; trap 'echo hung up' HUP
  sleep 600 & note "$!"; echo > "${TREE_READY}"; wait; wait) & note "$!"
read -r < "${TREE_READY}"
echo started
"""
MOVES_TO_ITS_OWN_GROUP = """
set -m
(trap '' TERM; echo > "${TREE_READY}"; exec sleep 600) & note "$!"
read -r < "${TREE_READY}"
echo started
"""
STOPS_THE_LEG = """
sleep 600 & note "$!"
kill "-${TREE_STOP}" "${PPID}"
exec sleep 600
"""
STOPS_THE_LEG_AS_IT_ENDS = """
(trap 'kill "-${TREE_STOP}" "${PPID}"; exit' TERM
  sleep 600 & note "$!"; echo > "${TREE_READY}"; wait) & note "$!"
read -r < "${TREE_READY}"
"""


@pytest.fixture
def _bare(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each tool as where there are no cgroups."""
    monkeypatch.setattr(limits, "enforced", lambda: False)


pytestmark = pytest.mark.usefixtures("_bare")


def test_an_ended_process_is_not_there_before_it_is_reaped(
    alive: subprocess.Popen[bytes],
) -> None:
    """One that runs is there; one nobody has waited for, and one gone, are not."""
    assert sessions.there(alive.pid)
    with subprocess.Popen(["true"]) as child:
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        assert not sessions.there(child.pid)
    assert not sessions.there(child.pid)


@pytest.fixture
def manager(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], None]:
    """Stand in a Linux whose systemd-run is the row's.

    Returns:
        A function that takes the shell systemd-run runs.

    """
    monkeypatch.setattr(limits, "enforced", lambda: True)
    monkeypatch.setenv("PATH", str(session_tree.folder), prepend=os.pathsep)

    def planted(body: str) -> None:
        session_tree.store.plant(
            session_tree.folder / "systemd-run", f"#!/bin/sh\n{body}"
        )

    return planted


def test_a_user_manager_that_answers_is_reachable(
    manager: Callable[[str], None],
) -> None:
    """It is asked for a scope, where it is said to be."""
    where = f"/run/user/{os.getuid()}"
    manager(f'[ "${{XDG_RUNTIME_DIR}} $*" = "{where} --user --scope --quiet true" ]\n')
    assert sessions.reachable() == {"XDG_RUNTIME_DIR": where}


def test_a_machine_with_no_user_manager_is_red_by_name(
    manager: Callable[[str], None],
) -> None:
    """In systemd's own words, before any tool is started (#4022)."""
    manager("echo 'Failed to connect to bus: No medium found' >&2\nexit 1\n")
    with pytest.raises(machine.LackingError) as raised:
        sessions.reachable()
    assert str(raised.value) == (
        "no systemd user manager answers, and this row starts a tool in a scope"
        " of it: Failed to connect to bus: No medium found"
    )


def test_no_user_manager_is_asked_where_there_are_no_cgroups(
    manager: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool starts bare there, so none is needed."""
    manager("exit 1\n")
    monkeypatch.setattr(limits, "enforced", lambda: False)
    assert sessions.reachable() == {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}


def ran(tree: sessions.Tree, body: str) -> tuple[int, str]:
    """Run the shell in a session with no cap.

    Returns:
        Its status and what the session wrote.

    """
    return session.in_session([tree.tool(body)], tree.env, tree.folder, None)


def test_nothing_a_tool_started_outlives_it(session_tree: sessions.Tree) -> None:
    """It returned: the two sleeps it left are ended, and its status kept."""
    done = ran(session_tree, f"{sessions.TWO_SLEEPS}exit 3\n")
    assert done == (3, "started\n")
    assert session_tree.left() == []


@pytest.fixture(params=[None, 4096], ids=["none", "a cap"])
def cap(request: pytest.FixtureRequest) -> limits.Cap | None:
    """State no cap, and one.

    Returns:
        What the row's caller states.

    """
    data: int | None = request.param
    return None if data is None else limits.Cap(data, Path("/run/capped"))


def test_a_tool_starts_itself_where_there_are_no_cgroups(
    session_tree: sessions.Tree, cap: limits.Cap | None
) -> None:
    """Whatever cap the caller states: nothing would hold it."""
    tool = session_tree.tool('echo "$PPID $0 $*"\n')
    done = session.in_session([tool, "run"], session_tree.env, session_tree.folder, cap)
    assert done == (0, f"{os.getpid()} {tool} run\n")


def test_a_tool_starts_in_a_scope_on_linux(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    cap: limits.Cap | None,
) -> None:
    """systemd-run is the leg's child, given the whole command (#3211)."""
    monkeypatch.setattr(limits, "enforced", lambda: True)
    stub = session_tree.store.plant(
        session_tree.folder / "systemd-run",
        '#!/bin/sh\nprintf \'%s\\n\' "$PPID" "$@"\n',
    )
    session_tree.env["PATH"] = f"{stub.parent}{os.pathsep}{session_tree.env['PATH']}"
    status, said = session.in_session(
        ["/a/tool", "run"], session_tree.env, session_tree.folder, cap
    )
    _, *want = limits.scoped(["/a/tool", "run"], cap)
    assert (status, said.splitlines()) == (0, [str(os.getpid()), *want])


def test_the_tool_runs_where_and_with_what_it_is_given(
    session_tree: sessions.Tree,
) -> None:
    """The caller's directory and environment, and both streams kept."""
    session_tree.env["GIVEN"] = "this"
    said = ran(session_tree, 'echo "${GIVEN}"; pwd -P >&2\n')
    assert said == (0, f"this\n{session_tree.folder.resolve()}\n")


def test_the_output_is_read_as_the_tool_runs(session_tree: sessions.Tree) -> None:
    """The context gives the tool while it runs, and ends it with its block."""
    output = session_tree.folder / "output"
    argv = [session_tree.tool(f"{sessions.TWO_SLEEPS}exec sleep 600\n")]
    with session.started(
        argv, session_tree.env, session_tree.folder, None, output
    ) as tool:
        with output.open() as reading:
            said = ""
            while not said:
                said = reading.read()
                time.sleep(session.TICK)
        assert said == "started\n"
        assert tool.running()
        assert len(session_tree.left()) == 3
    assert not tool.running()
    assert tool.process.returncode == -signal.SIGTERM
    assert session_tree.left() == []


def test_a_tools_output_is_the_legs_own(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tool goes on only once its first line is in the log (#3175).

    It is written after what the leg said before, by a tool that runs where
    the leg does.
    """
    where = f"{session_tree.folder.resolve()}\n"
    said: list[str] = []
    ready = Path(session_tree.env["TREE_READY"])

    def looked(seconds: float) -> None:
        time.sleep(seconds)
        said.append(capfd.readouterr().out)
        if where in said[-1]:
            ready.write_text("go on\n")

    monkeypatch.setattr(session, "time", SimpleNamespace(sleep=looked))
    monkeypatch.chdir(session_tree.folder)
    print("before")
    body = 'pwd -P\nread -r < "${TREE_READY}"\necho ended >&2\nexit 3\n'
    assert session.echoed([session_tree.tool(body)], session_tree.env) == 3
    said.append(capfd.readouterr().out)
    assert "".join(said) == f"before\n{where}ended\n"


@pytest.mark.usefixtures("outer_stops")
def test_a_stopped_leg_has_said_what_its_tool_wrote(
    session_tree: sessions.Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A leg that is cut off shows how far it came, and leaves nothing (#3175)."""
    session_tree.env["TREE_STOP"] = "TERM"
    argv = [session_tree.tool(f"echo started\n{STOPS_THE_LEG}")]
    with pytest.raises(SystemExit):
        session.echoed(argv, session_tree.env)
    assert capfd.readouterr().out == "started\n"
    assert session_tree.left() == []


def test_a_block_that_fails_ends_the_session(session_tree: sessions.Tree) -> None:
    """The caller's own error is what is raised, and nothing is left."""
    output = session_tree.folder / "output"
    argv = [session_tree.tool(f"{sessions.TWO_SLEEPS}exec sleep 600\n")]
    with (
        pytest.raises(LookupError, match=r"^the caller's$"),
        session.started(argv, session_tree.env, session_tree.folder, None, output),
    ):
        raise LookupError("the caller's")
    assert session_tree.left() == []


def test_a_child_holding_the_output_is_ended_not_waited_for(
    session_tree: sessions.Tree,
) -> None:
    """The tool's return is what ends the run, never its output's end."""
    assert ran(session_tree, HOLDS_THE_OUTPUT) == (0, "started\n")
    assert session_tree.left() == []


def test_a_child_is_given_the_grace_to_close(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The terminate signal comes first, and what a child says then is read."""
    # As long as a loaded machine needs: the child's end ends the wait.
    monkeypatch.setattr(session, "GRACE", 1200)
    assert ran(session_tree, CLOSES_ON_TERM) == (0, "started\nclosed\n")
    assert session_tree.left() == []


def test_a_child_that_ignores_the_terminate_signal_is_killed(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the grace a kill ends it, and no other signal was sent."""
    monkeypatch.setattr(session, "GRACE", 10)
    assert ran(session_tree, IGNORES_TERM) == (0, "started\n")
    assert session_tree.left() == []


@pytest.mark.parametrize(
    ("stop", "status"),
    [pytest.param("TERM", 143, id="terminate"), pytest.param("INT", 130, id="int")],
)
@pytest.mark.parametrize(
    "body",
    [
        pytest.param(STOPS_THE_LEG, id="while the tool runs"),
        pytest.param(STOPS_THE_LEG_AS_IT_ENDS, id="while its session is ended"),
    ],
)
def test_a_stopped_leg_ends_the_session_before_it_exits(
    session_tree: sessions.Tree,
    outer_stops: Callable[[int, object], None],
    body: str,
    stop: str,
    status: int,
) -> None:
    """Told to stop, the leg leaves nothing, and exits as the signal does.

    What a stop did before the session it does again after it.
    """
    session_tree.env["TREE_STOP"] = stop
    with pytest.raises(SystemExit) as ended:
        ran(session_tree, body)
    assert ended.value.code == status
    assert session_tree.left() == []
    assert [signal.getsignal(number) for number in session.STOPS] == [
        outer_stops,
        outer_stops,
    ]


def test_a_member_in_a_group_of_its_own_is_ended(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session is what is ended, and it can hold many groups (#3194)."""
    monkeypatch.setattr(session, "GRACE", 10)
    assert ran(session_tree, MOVES_TO_ITS_OWN_GROUP) == (0, "started\n")
    assert session_tree.left() == []


def test_a_session_with_no_member_left_is_done_at_once(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool has exited and is not reaped: no member, no wait, its status."""
    monkeypatch.setattr(session, "time", None)
    with subprocess.Popen(
        [session_tree.tool("exit 3\n")], env=session_tree.env, start_new_session=True
    ) as tool:
        os.waitid(os.P_PID, tool.pid, os.WEXITED | os.WNOWAIT)
        assert session.members(tool.pid) == []
        session.end(tool, "tool")
        assert tool.returncode == 3


@pytest.mark.parametrize("why", [ProcessLookupError, PermissionError])
def test_a_process_that_cannot_be_asked_is_no_member(
    monkeypatch: pytest.MonkeyPatch, why: type[OSError]
) -> None:
    """One gone since the listing, and one whose session is not the leg's to ask."""
    ours = os.getsid(0)
    asked = os.getsid

    def refused(pid: int) -> int:
        if pid == os.getpid():
            raise why
        return asked(pid)

    assert os.getpid() in session.members(ours)
    monkeypatch.setattr(os, "getsid", refused)
    assert os.getpid() not in session.members(ours)


@pytest.mark.parametrize("why", [ProcessLookupError, PermissionError])
def test_a_member_whose_signal_is_refused_is_passed_over(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    why: type[OSError],
) -> None:
    """The next is signalled, and one started as another was killed is killed too."""
    listings = iter([[5, 6], [5, 6], [5, 6], [7], []])
    sent: list[tuple[int, int]] = []

    def kill(pid: int, number: int) -> None:
        sent.append((pid, number))
        if pid == 5:
            raise why

    monkeypatch.setattr(session, "GRACE", 2)
    monkeypatch.setattr(session, "members", lambda _leader: next(listings))
    with subprocess.Popen(
        [session_tree.tool("exit 0\n")], env=session_tree.env
    ) as tool:
        monkeypatch.setattr(os, "kill", kill)
        session.end(tool, "tool")
    assert sent == [
        (5, signal.SIGTERM),
        (6, signal.SIGTERM),
        (5, signal.SIGKILL),
        (6, signal.SIGKILL),
        (7, signal.SIGKILL),
    ]
    assert capfd.readouterr().err == ""


@pytest.fixture
def unended(
    alive: subprocess.Popen[bytes],
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """Stand in a session two of whose members no signal ends; a third has gone.

    Returns:
        How a finding names the two: one `sleep` twice over.

    """
    as_task("audit:mutants")
    monkeypatch.setattr(session, "GRACE", 1)
    listed = [alive.pid, dead_pid(), alive.pid]
    monkeypatch.setattr(session, "members", lambda _leader: listed)
    monkeypatch.setattr(session, "signalled", lambda _pids, _number: None)
    return f"{alive.pid} sleep 600, {alive.pid} sleep 600"


def test_what_cannot_be_ended_is_a_finding_and_the_status_stands(
    session_tree: sessions.Tree, unended: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """One finding for the session; nothing is raised, and the run's status kept."""
    before = findings.written()
    assert ran(session_tree, "echo judged\nexit 3\n") == (3, "judged\n")
    assert findings.written() == before + 1
    said = f"audit:mutants: left running after tool: {unended}\n"
    assert capfd.readouterr().err == said


@pytest.mark.usefixtures("outer_stops", "unended")
def test_a_stopped_leg_that_leaves_something_still_exits_for_its_stop(
    session_tree: sessions.Tree,
) -> None:
    """The finding takes the place of no status: 128 and the signal's number."""
    before = findings.written()
    session_tree.env["TREE_STOP"] = "TERM"
    with pytest.raises(SystemExit) as ended:
        ran(session_tree, 'kill "-${TREE_STOP}" "${PPID}"\n')
    assert ended.value.code == 143
    assert findings.written() == before + 1


def test_a_tool_that_cannot_be_ended_is_not_waited_for(
    alive: subprocess.Popen[bytes],
    unended: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tool itself is what is left: it is named after the second grace."""
    sent: list[int] = []
    monkeypatch.setattr(session, "GRACE", 2)
    monkeypatch.setattr(session, "signalled", lambda _pids, number: sent.append(number))
    session.end(alive, "cargo")
    assert alive.poll() is None
    assert sent == [signal.SIGTERM, signal.SIGKILL, signal.SIGKILL]
    said = f"audit:mutants: left running after cargo: {unended}\n"
    assert capfd.readouterr().err == said


def test_another_users_process_is_listed() -> None:
    """The system's first process, root's and on no terminal of the leg's."""
    assert 1 in session.members(os.getsid(1))


def test_a_left_process_is_asked_for_by_its_id(
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The option POSIX gives `ps` for it, and its command with no heading."""
    as_task("audit:mutants")
    monkeypatch.setattr(session, "ps", lambda *options: " ".join(options).encode())
    session.left_running("tool", [41])
    said = "audit:mutants: left running after tool: 41 -o command= -p 41\n"
    assert capfd.readouterr().err == said


def test_a_command_that_is_no_text_is_still_named(
    session_tree: sessions.Tree,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """MacOS prints an argument's bytes as they are, a carriage return too."""
    as_task("audit:mutants")
    session_tree.store.plant(
        session_tree.folder / "ps", "#!/bin/sh\nprintf 'sh a\\rb \\377'\n"
    )
    monkeypatch.setenv("PATH", str(session_tree.folder), prepend=os.pathsep)
    session.left_running("tool", [41])
    said = "audit:mutants: left running after tool: 41 sh a\\rb \\xff\n"
    assert capfd.readouterr().err == said


def test_a_stop_sent_to_the_legs_group_leaves_the_listing(
    session_tree: sessions.Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An interrupt typed twice reaches the leg's group, and `ps` is not in it."""
    session_tree.store.plant(
        session_tree.folder / "ps",
        '#!/bin/sh\necho "$(/bin/ps -o pgid= -p $$) S"\n',
    )
    monkeypatch.setenv("PATH", str(session_tree.folder), prepend=os.pathsep)
    groups: list[int] = []
    monkeypatch.setattr(os, "getsid", groups.append)
    assert session.members(1) == []
    (group,) = groups
    assert group != os.getpgrp()


def test_in_session_keeps_a_lone_carriage_return_and_shows_bytes_that_are_not_utf8(
    session_tree: sessions.Tree,
) -> None:
    """What the session wrote is shown, no line cut in two (#3679)."""
    assert ran(session_tree, "printf 'a\\rb \\377\\n'\n") == (0, "a\rb \\xff\n")
