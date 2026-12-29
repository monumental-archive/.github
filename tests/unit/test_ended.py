"""tests/support/ended.py: the three ways a command's body ends (#3686).

A body that returns, one that refuses and one that raises, each with the
status and the streams a property reads, and nothing of the call left in
the caller's own.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings
from tests.support.ended import Ended, ended

if TYPE_CHECKING:
    from pathlib import Path

TASK = "lint:x"
REFUSED = 3


@pytest.fixture
def records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name a records file, as a caller's own environment would.

    Returns:
        The file, not there until a finding is recorded.

    """
    path = tmp_path / "records.jsonl"
    monkeypatch.setenv("ORG_FINDINGS", str(path))
    monkeypatch.setenv("MISE_TASK_NAME", "the caller's")
    return path


@pytest.mark.parametrize("status", [None, 0, REFUSED])
def test_a_body_that_returns_gives_its_status_and_streams(
    status: int | None, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing returned is 0; what it printed is kept, not printed."""

    def returns() -> int | None:
        print("judged")
        return status

    assert ended(TASK, returns) == Ended(status or 0, "judged\n", "")
    assert capfd.readouterr() == ("", "")


def test_a_finding_reds_a_body_that_returns_0(records: Path) -> None:
    """The launcher's own rule, the finding under the task and recorded nowhere."""

    def finds() -> int:
        findings.finding("a", "is wrong")
        return 0

    assert ended(TASK, finds) == Ended(1, "", f"{TASK}: a: is wrong\n")
    assert not records.exists()


def test_a_body_that_refuses_gives_the_refusal(records: Path) -> None:
    """Its own status, and its words on standard error."""

    def refuses() -> int:
        print("read")
        raise findings.RefusedError("not one", ["why"], subject="a", status=REFUSED)

    said = f"{TASK}: a: not one\n  why\n"
    assert ended(TASK, refuses) == Ended(REFUSED, "read\n", said)
    assert not records.exists()


def test_a_body_that_raises_is_raised_through(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A traceback in production has no status: the property fails on it."""

    def dies() -> int:
        print("read")
        raise KeyError("gone")

    with pytest.raises(KeyError, match="gone"):
        ended(TASK, dies)
    assert capfd.readouterr() == ("", "")


def test_the_streams_take_what_a_job_s_do() -> None:
    """A CR is seen, and a file name that is not UTF-8 is printed on each."""
    name = os.fsdecode(b"\xff.sh")

    def says() -> None:
        print(f"a\r\n{name}")
        print(f"a\r{name}", file=sys.stderr)

    assert ended(TASK, says) == Ended(0, f"a\r\n{name}\n", "a\r\\udcff.sh\n")


def test_a_surrogate_that_is_no_byte_cannot_be_printed() -> None:
    """Standard output raises, as a job's does."""

    def cannot() -> None:
        print("\ud800")

    with pytest.raises(UnicodeEncodeError):
        ended(TASK, cannot)
