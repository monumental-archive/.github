"""What a failed reproducibility audit says it found (#1262, #3563).

`Say what the audit found` runs where ANY step of the compare job has
failed. On release-lab#305 the mise install died on curl exit 22, the
comparison never ran, and the step filed "did not rebuild to the
published bytes" against a release whose digests matched. The step reads
the compare step's outcome: `failure` is a verdict; anything else is no
verdict, and says so without the words of one.

The code under test is `belt/release/repro_issue.py`, which the step runs
as its one command (#1386). Each row calls its `main` in this process
(#1698), ended as the launcher ends a command, and reads the finding it
recorded: the job's red-check issue is written from it, and the command
starts no program.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, launcher
from belt.release import repro_issue

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "repro-issue"
SUBJECT = "v0.28.1 pgrx-extension"
STEP = {
    "TAG": "v0.28.1",
    "MANIFEST": "{}",
    "CLASS": "pgrx-extension",
    "COMPARE": "failure",
}
NO_VERDICT = "could not be compared"
VERDICT = "did not rebuild to the published bytes"
SCOPED = "Judged population: the pgrx-extension artifacts v0.28.1 published."
UNSCOPED = (
    "Judged population: every build subject v0.28.1 published — it carries no"
    " per-class typing, so this pgrx-extension rebuild could not be scoped to"
    " its own class."
)
BANNED = ("differs", "did not rebuild", "pinning")


def verdict(scope: str) -> list[str]:
    """Write a verdict's detail with its scope sentence.

    Returns:
        The lines.

    """
    return [
        (
            "The reproducibility audit rebuilt v0.28.1 with the pgrx-extension"
            " class workflow and the verdict is not a pass."
        ),
        scope,
        (
            "A digest that DIFFERS from the published one means a build input"
            " escaped the pinning, or a later runner image, which nothing pins,"
            " changed the bytes: the workflow that rebuilt it is the release's own."
        ),
        (
            "An artifact reported ABSENT is one in the judged population this"
            " rebuild did not produce; read the scope the run states before"
            " treating it as a pinning defect."
        ),
    ]


class Step:
    """The step's world, and the findings its command recorded."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Set the step's inputs, and let the command start nothing."""
        self.records = tmp_path / "findings.jsonl"
        self.monkeypatch = monkeypatch
        for name, value in STEP.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("MISE_TASK_NAME", "")
        monkeypatch.setenv("ORG_FINDINGS", str(self.records))
        monkeypatch.setattr(sys, "argv", [COMMAND])
        monkeypatch.setattr(subprocess, "Popen", self.started)

    @staticmethod
    def started(*args: object, **_: object) -> None:
        """Fail the row: the command started a program."""
        pytest.fail(f"started {args}")

    def found(self, **inputs: str) -> tuple[str, list[str]]:
        """Run the command with these inputs, which ends red.

        Returns:
            The message and the detail of the one finding it recorded.

        """
        for name, value in inputs.items():
            self.monkeypatch.setenv(name, value)
        assert launcher.ended(lambda: repro_issue.main([])) == 1
        (line,) = self.records.read_bytes().splitlines()
        record = decoded.as_object(decoded.load_json(line), "the record")
        assert (record["task"], record["subject"]) == (COMMAND, SUBJECT)
        detail = decoded.as_array(record["detail"], "detail")
        return (
            decoded.as_str(record["message"], "message"),
            [decoded.as_str(each, "a line") for each in detail],
        )


@pytest.fixture
def step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Step:
    """Give each row its own Step.

    Returns:
        The row's Step.

    """
    return Step(tmp_path, monkeypatch)


def test_failure_is_a_verdict(step: Step) -> None:
    """A comparison that ran and failed names the class's own artifacts."""
    assert step.found() == (VERDICT, verdict(SCOPED))


@pytest.mark.parametrize("outcome", ["skipped", "cancelled"])
def test_no_comparison_is_no_verdict(step: Step, outcome: str) -> None:
    """release-lab#305: the install died, the compare never ran."""
    message, detail = step.found(COMPARE=outcome)
    assert message == NO_VERDICT
    assert detail == [
        (
            "The reproducibility audit set out to rebuild v0.28.1 with the"
            " pgrx-extension class workflow, and no verdict was reached: the job"
            f" failed before the comparison ran (the compare step was {outcome})."
        ),
        "Nothing is known about the published bytes from this run.",
        "Read the run to see which step failed, then start it again at v0.28.1.",
    ]
    said = "\n".join([message, *detail]).lower()
    assert not [word for word in BANNED if word in said]


@pytest.mark.parametrize("manifest", ["", " \n"])
def test_untyped_release_names_the_unscoped_population(
    step: Step, manifest: str
) -> None:
    """No typed manifest: the verdict says it judged the whole release."""
    assert step.found(MANIFEST=manifest) == (VERDICT, verdict(UNSCOPED))


@pytest.mark.parametrize("name", list(STEP))
def test_an_input_not_set_is_refused(
    step: Step,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """The input is named, and nothing is said of the release (#2909)."""
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.delenv(name)
    assert launcher.ended(lambda: repro_issue.main([])) == 1
    assert capfd.readouterr() == ("", f"{COMMAND}: {name} must be set\n")
    assert not step.records.exists()
