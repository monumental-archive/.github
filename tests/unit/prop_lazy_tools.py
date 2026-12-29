"""lazy_tools.py, on any PATH, link and answer of mise's (#3681).

- Found (F): a command on PATH that is no shim of mise's is the tool, and a
  shim is the tool only where mise names its binary, which then comes first
  on PATH.
- Install (I): a tool that is not there is installed once, by its name, and
  only where the tree tracks its environment's file and there is a mise.
  What is not there after it is refused, never anything else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, lazy_tools
from tests.support.answering import Answer, Call, answering

UNKNOWN = Answer(1, b"", b"mise ERROR no such bin\n")
PRINTED = st.binary(max_size=8) | st.sampled_from([
    b"/installs/tool/bin/tool\n",
    b"\n",
    b"/installs/\xff/tool\n",
])


class State(NamedTuple):
    """What is at the tool's name on PATH, and what mise says of it."""

    # "" for nothing, "file", or what a link there names.
    held: str
    answer: Answer


STATE = st.builds(
    State,
    st.sampled_from(["", "file", "real", "mise"]),
    st.builds(Answer, st.sampled_from([0, 1, 127]), PRINTED, st.binary(max_size=8)),
)


def plant(command: Path, held: str) -> None:
    """Put what a state says at a command's path."""
    command.unlink(missing_ok=True)
    if held == "file":
        command.touch(mode=0o755)
    elif held:
        command.symlink_to(held)


def there(state: State, command: Path, *, mise: bool) -> str | None:
    """Say what the tool is in a state.

    Returns:
        Its path, or None where there is none.

    """
    if state.held in {"file", "real"}:
        return str(command)
    if state.held == "" or not mise or state.answer.status:
        return None
    path = decoded.load_text(state.answer.out).strip()
    return str(decoded.as_path(path, "the path")) if path else None


def expected(
    states: tuple[State, State], command: Path, *, installs: bool, mise: bool
) -> str:
    """Say what the search ends in, by the two states.

    Returns:
        The tool's path; "refused" where there is none, or no text names it.

    """
    try:
        found = there(states[0], command, mise=mise)
        if found is None:
            found = there(states[installs], command, mise=mise)
    except decoded.UndecodableError:
        return "refused"
    return found or "refused"


@given(
    st.sampled_from([*lazy_tools.TOOLS]),
    st.tuples(STATE, STATE),
    st.booleans(),
    st.booleans(),
    st.integers(0, 255),
)
@example("gobco", (State("", UNKNOWN), State("file", UNKNOWN)), True, True, 1)
@example("gobco", (State("mise", UNKNOWN), State("mise", UNKNOWN)), True, False, 0)
def test_the_tool_is_found_or_installed_once_or_refused(
    name: str,
    states: tuple[State, State],
    tracks: bool,  # noqa: FBT001 -- a drawn value
    mise: bool,  # noqa: FBT001 -- a drawn value
    status: int,
) -> None:
    """F and I."""
    with tempfile.TemporaryDirectory() as made:
        command = Path(made) / name
        (Path(made) / "real").touch(mode=0o755)
        if mise:
            (Path(made) / "mise").touch(mode=0o755)
        plant(command, states[0].held)
        now = [states[0]]

        def answer(call: Call) -> Answer:
            if call.program == "git":
                return Answer(0 if tracks else 1)
            if call.argv[1] == "which":
                return now[-1].answer
            now.append(states[1])
            plant(command, states[1].held)
            return Answer(status)

        with answering(answer, PATH=made) as tools:
            try:
                got = lazy_tools.tool(name)
            except findings.RefusedError:
                got = "refused"
            first = os.environ["PATH"].split(os.pathsep)[0]
    installs = [call.argv for call in tools.calls if "install" in call.argv]
    want = expected(states, command, installs=tracks and mise, mise=mise)
    assert got == want
    assert first == (made if got in {str(command), "refused"} else str(Path(got).parent))
    assert installs in ([], [["mise", "install", lazy_tools.TOOLS[name].pin]])
    assert (not installs) or (tracks and mise)
