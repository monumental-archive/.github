"""lazy_tools.py, on any PATH, link and answer of mise's (#3681).

- Found (F): a command on PATH that is no shim of mise's is the tool, and a
  shim is the tool only where mise names its binary, which then comes first
  on PATH.
- Start (S): a shim with no binary behind it is started once, by the tool's
  version command, whose status decides nothing, and mise is asked again.
  Nothing else is started, and no install is asked for. What is not there
  after it is refused, never anything else.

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
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering

UNKNOWN = Answer(1, b"", b"mise ERROR no such bin\n")
PRINTED = st.binary(max_size=8) | st.sampled_from([
    b"/installs/tool/bin/tool\n",
    b"\n",
    b"/installs/\xff/tool\n",
])


# What mise says of the tool.
SAID = st.builds(Answer, st.sampled_from([0, 1, 127]), PRINTED, st.binary(max_size=8))


class State(NamedTuple):
    """What is at the tool's name on PATH, and what mise says of it."""

    # "" for nothing, "file", or what a link there names.
    held: str
    # Before the shim is started, and after.
    said: tuple[Answer, Answer]


STATE = st.builds(
    State, st.sampled_from(["", "file", "real", "mise"]), st.tuples(SAID, SAID)
)


def plant(command: Path, held: str) -> None:
    """Put what a state says at a command's path."""
    if held == "file":
        command.touch(mode=0o755)
    elif held:
        command.symlink_to(held)


def named(said: Answer) -> str:
    """Read the binary mise's answer names.

    Returns:
        Its path, or "" where it names none.

    """
    path = "" if said.status else decoded.load_text(said.out).strip()
    return path and str(decoded.as_path(path, "the path"))


def expected(state: State, command: Path, *, mise: bool) -> tuple[str, bool]:
    """Say what the search ends in.

    A link to a mise that is not there is no command.

    Returns:
        The tool's path, "refused" where there is none or no text names it;
        and whether the shim is started.

    """
    if state.held in {"file", "real"}:
        return str(command), False
    if not state.held or not mise:
        return "refused", False
    started = False
    try:
        if found := named(state.said[0]):
            return found, started
        started = True
        return named(state.said[1]) or "refused", started
    except decoded.UndecodableError:
        return "refused", started


@given(
    name=st.sampled_from([*lazy_tools.TOOLS]),
    state=STATE,
    status=st.integers(0, 255),
    tracks=st.booleans(),
    mise=st.booleans(),
)
@example(
    name="gobco",
    state=State("mise", (UNKNOWN, Answer(0, b"/installs/tool/bin/tool\n"))),
    status=1,
    tracks=True,
    mise=True,
)
def test_the_tool_is_found_or_started_once_or_refused(
    name: str, state: State, status: int, *, tracks: bool, mise: bool
) -> None:
    """F and S."""
    with tempfile.TemporaryDirectory() as made:
        command = Path(made) / name
        (Path(made) / "real").touch(mode=0o755)
        if mise:
            (Path(made) / "mise").touch(mode=0o755)
        plant(command, state.held)
        starts: list[list[str]] = []

        def answer(call: Call) -> Answer:
            if call.program == "git":
                return git_lists.holds(call, tracked=tracks)
            if call.argv[1:] == ["which", name]:
                return state.said[len(starts)]
            starts.append(call.argv)
            return Answer(status)

        # What the refusal says beside its message: the install, and the
        # environment's file where the tree tracks none.
        remedy = 1 + (not tracks)
        lines = remedy
        with answering(answer, PATH=made):
            try:
                got = lazy_tools.tool(name)
            except decoded.UndecodableError:
                got = "refused"
            except findings.RefusedError as refused:
                got, lines = "refused", len(refused.detail)
            first = os.environ["PATH"].split(os.pathsep)[0]
    want, started = expected(state, command, mise=mise)
    assert (got, lines) == (want, remedy)
    assert first == (
        made if got in {str(command), "refused"} else str(Path(got).parent)
    )
    version = lazy_tools.TOOLS[name].version
    assert starts == ([[str(command), *version]] if started else [])
