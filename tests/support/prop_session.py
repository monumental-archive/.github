"""What a tool run in a session writes and ends with, drawn (#3661).

A mutation leg reads its tool's output from a file while the tool runs
(belt/session.py), so what it reads depends on how that output was cut into
writes. `PLAYED` draws a run: its writes, each any bytes, its exit status and
how many processes the memory cap ended. `playing` stands it in for
`session.started`, one write each time the leg looks, so a property starts no
process and waits for none.

What `playing` promises, held here: when the tool has ended the file holds
every write, in order, and the cap's file one line for each process ended.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import limits, session

if TYPE_CHECKING:
    from collections.abc import Generator


class Played(NamedTuple):
    """One run of a tool: its writes, its status and what the cap ended."""

    writes: list[bytes]
    status: int
    ended: int


# Any bytes, among them what a leg reads by: both line ends, a character cut
# in two, and the start of StrykerJS's progress line.
WRITE = st.binary(max_size=6) | st.sampled_from([
    b"\n",
    b"\r",
    b"1/9",
    b"\xf0\x9f",
    b"\x8e\x89",
    b"\nMutation testing 5%\n",
])
PLAYED = st.builds(
    Played,
    st.lists(WRITE, max_size=12),
    st.integers(-15, 255),
    st.integers(0, 2),
)


class Playing(NamedTuple):
    """The started tool, as `session.Tool` is to a leg."""

    process: subprocess.CompletedProcess[bytes]
    output: Path
    writes: list[bytes]

    def running(self) -> bool:
        """Make the next write.

        Returns:
            True while there was one.

        """
        if not self.writes:
            return False
        with self.output.open("ab") as out:
            out.write(self.writes.pop(0))
        return True


@contextlib.contextmanager
def playing(run: Played) -> Generator[list[list[str]]]:
    """Stand a run in for every session started in the block.

    Yields:
        The command of each session, as it starts.

    """
    commands: list[list[str]] = []

    @contextlib.contextmanager
    def started(
        argv: list[str],
        _env: dict[str, str],
        _cwd: Path | None,
        cap: limits.Cap,
        output: Path,
    ) -> Generator[Playing]:
        commands.append(argv)
        if run.ended:
            cap.capped.write_text("tool\n" * run.ended)
        ended: subprocess.CompletedProcess[bytes] = subprocess.CompletedProcess(
            argv, run.status
        )
        yield Playing(ended, output, [*run.writes])

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(session, "started", started)
        patched.setattr(session, "TICK", 0)
        yield commands


@given(PLAYED)
def test_a_run_is_every_write_in_order(run: Played) -> None:
    """The output whole, the status, the cap's lines and the command."""
    with tempfile.TemporaryDirectory() as scratch, playing(run) as commands:
        output, capped = Path(scratch, "output"), Path(scratch, "capped")
        output.touch()
        cap = limits.whole_session(capped)
        with session.started(["tool"], {}, None, cap, output) as tool:
            while tool.running():
                pass
        assert output.read_bytes() == b"".join(run.writes)
        assert limits.noted(capped) == run.ended
        assert tool.process.returncode == run.status
    assert commands == [["tool"]]
