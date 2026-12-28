"""Every scheduled workflow ends with a `report` job (#1887).

The set is computed from the files, never listed: every workflow in
.github/workflows/ with a `schedule:` trigger, and every reusable
workflow that a scheduled workflow calls, from .github/workflows/
(`$/.github/workflows/<file>`) or from a stub in workflow-templates/
(`<owner>/.github/.github/workflows/<file>@<sha>`). A scheduled
workflow whose every job is such a call is a stub: the job lives in
the workflow it calls. One with a job of its own carries the job
itself, so a stub that also has one (self-records.yml) holds both, and
a self-contained template (scorecard.yml) carries it as the canon's own
copy does.

Each one's last job is `report`, its `needs:` reaches every other job,
named or waited for by one that is, it runs `if: ${{ always() }}` and
holds the three grants. Each scheduled stub grants the same three at its
calling job: in a reusable workflow the caller's grant is the ceiling. A
planted workflow with no `report` job, and one with a job its `needs:`
never reaches, are each red by message.
These rows hold the checks on planted workflows; the two that read the
canon's own tree are tests/repo/test_report_job.py's.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from tests.support.report_job import HELPER, NOT_CANCELLED, WORKFLOWS, problems

REPORT = """\
  report:
    needs:
{needs}
    if: ${{{{ always() }}}}
    runs-on: ubuntu-26.04
    permissions:
      issues: write
      actions: read
      checks: read
    steps:
      - if: ${{{{ !cancelled() }}}}
        uses: $/.github/actions/standing-issue
"""

PLANTED = """\
---
name: planted
"on":
  schedule:
    - cron: 0 6 * * 1
jobs:
  one:
    runs-on: ubuntu-26.04
    steps:
      - run: "true"
  two:
    runs-on: ubuntu-26.04
    steps:
      - run: "true"
{report}"""


# A planted scheduled workflow, red by message.
def plant(report: str, *, jobs: str = PLANTED) -> list[str]:
    """Write a planted workflow and check its tree.

    Returns:
        The messages.

    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / WORKFLOWS).mkdir(parents=True)
        (root / WORKFLOWS / "planted.yml").write_text(jobs.format(report=report))
        return problems(root)


def test_as_built_passes() -> None:
    """A report needing both jobs passes."""
    assert plant(REPORT.format(needs="      - one\n      - two")) == []


def test_no_report_job() -> None:
    """A scheduled workflow with no report job is red by name."""
    assert plant("") == ["planted.yml: the last job is not `report` (it is ['two'])"]


def test_needs_reaches_no_such_job() -> None:
    """A job no needs: leads to is named."""
    found = plant(REPORT.format(needs="      - one"))
    assert found == ["planted.yml: report's needs: reaches no two"]


@pytest.mark.parametrize("needs", ["one", "[one]"])
def test_needs_reaches_a_job_through_another(needs: str) -> None:
    """A job that one it names waits for is reached (#3538)."""
    found = plant(
        REPORT.format(needs="      - two"),
        jobs=PLANTED.replace("  two:\n", f"  two:\n    needs: {needs}\n"),
    )
    assert found == []


def test_cancelled_run_reaches_the_helper() -> None:
    """A helper step without the cancelled guard is red by name."""
    report = REPORT.format(needs="      - one\n      - two").replace(
        "      - if: ${{ !cancelled() }}\n        uses", "      - uses"
    )
    found = plant(report)
    assert found == [f"planted.yml: report's {HELPER} step is not if: {NOT_CANCELLED}"]


def test_stub_without_grants() -> None:
    """A scheduled stub that calls a reporting workflow must grant all three."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / WORKFLOWS).mkdir(parents=True)
        text = PLANTED.format(report=REPORT.format(needs="      - one\n      - two"))
        (root / WORKFLOWS / "callee.yml").write_text(
            text.replace("schedule:\n    - cron: 0 6 * * 1", "workflow_call: {}"),
        )
        stub = (
            '---\nname: stub\n"on":\n  schedule:\n    - cron: 0 6 * * 1\n'
            "jobs:\n  call:\n    uses: $/.github/workflows/callee.yml\n"
        )
        (root / WORKFLOWS / "stub.yml").write_text(stub)
        assert problems(root) == [
            "stub.yml: call does not grant issues: write",
            "stub.yml: call does not grant actions: read",
            "stub.yml: call does not grant checks: read",
        ]
