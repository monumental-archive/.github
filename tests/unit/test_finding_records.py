"""finding_records.py's reading of the records a run left (#1890, #3099).

Each row leaves findings files in the directory of each leg and asserts
the findings and the refused lines read from them. A record is one belt/findings.py
wrote, so the reader is held to its writer; the shell writer's is
tests/repo/test_findings_bash_env.py's row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import finding_records, findings

if TYPE_CHECKING:
    from pathlib import Path

DENY = (
    "audit:deny",
    "chrono@0.4.45",
    "RUSTSEC-2026-0543 is undecided",
    ("reached through object_store 0.14.2", "and through arrow 57.0.0"),
)
SPELL = ("lint:typos", "README.md", "a word is misspelt", ())
LOOSE = ("audit:deny", "", "a pin is loose", ())


def test_a_finding_reads_back_as_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `findings.finding` appends is read as the same finding."""
    task, subject, message, detail = DENY
    monkeypatch.setenv("MISE_TASK_NAME", task)
    monkeypatch.setenv("ORG_FINDINGS", str(tmp_path / "11" / "job.jsonl"))
    findings.finding(subject, message, detail)
    assert finding_records.read_findings(tmp_path) == finding_records.Findings(
        (finding_records.Finding(11, *DENY),), ()
    )


def test_no_directory_holds_no_record(tmp_path: Path) -> None:
    """A run that recorded nothing left no directory."""
    assert finding_records.read_findings(
        tmp_path / "findings"
    ) == finding_records.Findings((), ())


def test_a_file_that_cannot_be_read_is_counted(tmp_path: Path) -> None:
    """A file that cannot be read counts once; later files are still read."""
    leg = tmp_path / "11"
    leg.mkdir()
    (leg / "a.jsonl").write_text(
        f"{findings.record(*DENY)}\n\nnot json\n\n{findings.record(*SPELL)}\n"
    )
    (leg / "b.jsonl").mkdir()
    (leg / "c.jsonl").write_text(f"{findings.record(*LOOSE)}\n")
    assert finding_records.read_findings(tmp_path) == finding_records.Findings(
        (
            finding_records.Finding(11, *DENY),
            finding_records.Finding(11, *SPELL),
            finding_records.Finding(11, *LOOSE),
        ),
        (
            "11/a.jsonl:3: Expecting value: line 1 column 1 (char 0)",
            "11/b.jsonl: Is a directory",
        ),
    )


def test_a_finding_carries_the_leg_its_directory_names(tmp_path: Path) -> None:
    """Two legs' directories: each finding has the id of its own."""
    for leg, found in (("12", SPELL), ("11", LOOSE)):
        (tmp_path / leg).mkdir()
        (tmp_path / leg / "a.jsonl").write_text(f"{findings.record(*found)}\n")
    assert finding_records.read_findings(tmp_path) == finding_records.Findings(
        (finding_records.Finding(11, *LOOSE), finding_records.Finding(12, *SPELL)), ()
    )


def test_what_is_no_leg_s_directory_is_counted(tmp_path: Path) -> None:
    """A file beside the directories, and one named otherwise, hold no finding."""
    (tmp_path / "a.jsonl").write_text(f"{findings.record(*DENY)}\n")
    for name in ("findings-11", "12"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.jsonl").write_text(f"{findings.record(*SPELL)}\n")
    assert finding_records.read_findings(tmp_path) == finding_records.Findings(
        (finding_records.Finding(12, *SPELL),),
        (
            "a.jsonl: not in a job's directory",
            "findings-11: a directory not named for a job's id",
        ),
    )


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("[1]", "the record is not an object"),
        (
            '{"v": true, "task": "t", "subject": "", "message": "m", "detail": []}',
            "v is not an integer",
        ),
        (
            '{"v": 1, "task": 1, "subject": "", "message": "m", "detail": []}',
            "task is not a string",
        ),
        (
            '{"v": 1, "task": "t", "subject": 2, "message": "m", "detail": []}',
            "subject is not a string",
        ),
        (
            '{"v": 1, "task": "t", "subject": "", "message": 3, "detail": []}',
            "message is not a string",
        ),
        (
            '{"v": 1, "task": "t", "subject": "", "message": "m", "detail": {}}',
            "detail is not a list",
        ),
        (
            '{"v": 1, "task": "t", "subject": "", "message": "m", "detail": ["a", 4]}',
            "detail 1 is not a string",
        ),
    ],
)
def test_a_line_that_is_not_a_record_says_why(
    tmp_path: Path, line: str, why: str
) -> None:
    """Each field a line gets wrong is named with its file and line."""
    (tmp_path / "11").mkdir()
    (tmp_path / "11" / "a.jsonl").write_text(f"{line}\n")
    assert finding_records.read_findings(tmp_path) == finding_records.Findings(
        (), (f"11/a.jsonl:1: {why}",)
    )
