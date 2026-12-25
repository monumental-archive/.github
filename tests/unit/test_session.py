"""Rows for a tool started as a session's leader, and its end (#3143, #3173).

The tool is a shell that leaves real processes behind
(tests/support/sessions.py). Told to stop, the leg is this process: the
shell signals its parent, and `outer_stops` holds what a stop would do
outside a session.
"""

import os
import signal
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import session
from belt.tree import ROOT
from tests.support import sessions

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


def ran(tree: sessions.Tree, body: str) -> tuple[int, str]:
    """Run the shell in a session with no ceiling.

    Returns:
        Its status and what the session wrote.

    """
    return session.in_session([tree.tool(body)], tree.env, tree.folder, None)


def test_nothing_a_tool_started_outlives_it(session_tree: sessions.Tree) -> None:
    """It returned: the two sleeps it left are ended, and its status kept."""
    done = ran(session_tree, f"{sessions.TWO_SLEEPS}exit 3\n")
    assert done == (3, "started\n")
    assert session_tree.left() == []


@pytest.mark.parametrize(
    ("data", "words"),
    [(None, "run"), (4096, "-I {root} limited --data 4096 {tool} run")],
    ids=["none", "a ceiling"],
)
def test_the_caller_states_the_ceiling(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    data: int | None,
    words: str,
) -> None:
    """None starts the tool itself; a figure starts it through the belt (#3164)."""
    tool = session_tree.tool('echo "$*"\n')
    monkeypatch.setattr(sys, "executable", tool)
    done = session.in_session(
        [tool, "run"], session_tree.env, session_tree.folder, data
    )
    assert done == (0, words.format(root=ROOT, tool=tool) + "\n")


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


def test_a_tools_output_is_said_as_it_runs(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tool goes on only once its first line was said (#3175)."""
    said: list[str] = []
    ready = Path(session_tree.env["TREE_READY"])

    def looked(seconds: float) -> None:
        time.sleep(seconds)
        said.append(capfd.readouterr().out)
        if said[-1]:
            ready.write_text("go on\n")

    monkeypatch.setattr(session, "time", SimpleNamespace(sleep=looked))
    body = 'echo started\nread -r < "${TREE_READY}"\nprintf "\\377ended"\nexit 3\n'
    argv = [session_tree.tool(body)]
    assert session.echoed(argv, session_tree.env, session_tree.folder, None) == 3
    said.append(capfd.readouterr().out)
    assert [text for text in said if text] == ["started\n", "\ufffdended"]


def test_a_stopped_leg_has_said_what_its_tool_wrote(
    session_tree: sessions.Tree,
    outer_stops: Callable[[int, object], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A leg that is cut off shows how far it came (#3175)."""
    session_tree.env["TREE_STOP"] = "TERM"
    argv = [session_tree.tool(f"echo started\n{STOPS_THE_LEG}")]
    with pytest.raises(SystemExit):
        session.echoed(argv, session_tree.env, session_tree.folder, None)
    assert capfd.readouterr().out == "started\n"
    assert session_tree.left() == []
    assert signal.getsignal(signal.SIGTERM) is outer_stops


def test_an_echoed_tool_is_given_the_callers_ceiling(
    session_tree: sessions.Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A figure starts it through the belt, in the caller's directory."""
    tool = session_tree.tool('echo "$3 $4"; pwd -P\n')
    monkeypatch.setattr(sys, "executable", tool)
    session.echoed([tool, "run"], session_tree.env, session_tree.folder, 4096)
    where = session_tree.folder.resolve()
    assert capfd.readouterr().out == f"limited --data\n{where}\n"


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


def test_a_group_of_exited_processes_is_still_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MacOS refuses a signal to a group none of which is reaped yet."""

    def refused(_group: int, _number: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "killpg", refused)
    assert session.signalled(1, 0)
