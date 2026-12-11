"""The go reader of belt/shard_times.py, started as a process (#2664).

`measured` starts `belt shard-times go` on a pipe, and these rows do
the same: the reader copies go's output byte for byte as it reads it,
passes a partial line on at once, and leaves a signal to go. The
formats, the merge and the reports a run leaves are
tests/unit/test_shard_times.py's, whose recorded reports these rows
read.
"""

import os
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt.tree import ROOT
from tests.repo import support as repo_support
from tests.unit.test_shard_times import recorded

if TYPE_CHECKING:
    from pathlib import Path


# The go reader, run as `measured` starts it: a process on a pipe.
def reader(out: Path) -> subprocess.Popen[bytes]:
    """Start `belt shard-times go`, its input a pipe.

    Returns:
        The reader.

    """
    return subprocess.Popen(
        [sys.executable, "-I", str(ROOT), "shard-times", "go", str(out)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=repo_support.environment(),
    )


def test_the_reader_copies_gos_output_and_times_each_package(tmp_path: Path) -> None:
    """Its output is go's, byte for byte; its file names every summary line."""
    output = recorded("go-1.27.4-test.txt") + b"--- FAIL: TestC\nFAIL\tex/c\t1.250s\n"
    out = tmp_path / "times.json"
    with reader(out) as proc:
        copied, _ = proc.communicate(output)
    assert copied == output
    assert decoded.load_json(out.read_bytes()) == {
        "ex/a": None,
        "ex/b": 0.552,
        "ex/c": 1.25,
    }


def test_the_reader_passes_a_partial_line_on_at_once(tmp_path: Path) -> None:
    """A chunk is written on as it arrives, not held for its newline."""
    with reader(tmp_path / "times.json") as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(b"=== RUN   TestA")
        proc.stdin.flush()
        assert os.read(proc.stdout.fileno(), 64) == b"=== RUN   TestA"
        proc.stdin.close()
        assert proc.wait() == 0


@pytest.mark.parametrize(
    "number", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT]
)
def test_the_reader_leaves_a_signal_to_go(number: int, tmp_path: Path) -> None:
    """Signalled, it reads on to the end of go's output."""
    out = tmp_path / "times.json"
    with reader(out) as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(b"ok  \tex/a\t0.100s\n")
        proc.stdin.flush()
        assert proc.stdout.readline() == b"ok  \tex/a\t0.100s\n"
        proc.send_signal(number)
        proc.stdin.write(b"ok  \tex/b\t0.200s\n")
        proc.stdin.close()
        assert proc.stdout.read() == b"ok  \tex/b\t0.200s\n"
        assert proc.wait() == 0
    assert decoded.load_json(out.read_bytes()) == {"ex/a": 0.1, "ex/b": 0.2}
