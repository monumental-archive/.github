"""Every job hands its findings to the report job (#1933).

A finding's writer names its own records file on a runner, under
`${RUNNER_TEMP}/findings/` (docs/findings.md, #1976), whatever ran it:
`mise run`, a workflow step, a script run bare. Jobs of one run share
nothing unless the workflow hands it on, so in every workflow whose
`report` job runs the standing-issue action (#2224):

- every job with `steps` that does not run the action ends with
  `$/.github/actions/findings`, however the job ended (#1976, #3161):
  one that was cut off hands on what it had recorded. Which jobs write
  records is not read from their `run:` text: every job is in the set,
  so no way of writing a record falls outside it. A job that calls a
  reusable workflow has no steps and is not in the set, and one that
  runs Scorecard has no hand-off, since its publish refuses the action
  (#3178);
- the hand-off puts the records in a directory named for the job's id
  (#2178), and each of its steps runs whatever the job's status;
- the report job downloads every `findings-*` artifact into one
  directory before the action runs, and gives it as `findings:`.

The set is computed from the files, never listed. A planted workflow
missing either half is red by message, naming the workflow and the job.
The canon's own workflows are held to it in
tests/repo/test_findings_handoff.py.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from tests.support.findings_handoff import (
    ALWAYS,
    DOWNLOAD_PATH,
    HANDOFF,
    HELPER,
    NOT_LAST,
    PATTERN,
    SCORECARD,
    WORKFLOWS,
    action_problems,
    problems,
)

HANDOFF_STEP = """\
      - if: ${{ always() }}
        uses: $/.github/actions/findings
"""

DOWNLOAD_STEP = """\
      - if: ${{ !cancelled() }}
        uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333
        with:
          pattern: findings-*
          merge-multiple: true
          path: ${{ runner.temp }}/findings
"""

SCORECARD_STEP = """\
      - uses: ossf/scorecard-action@23f22cd43608bae7a1f1fa2603d7314dee9538a5
"""

CHECK = """\
      - run: mise run audit:thing
"""

# A step that records through a writer outside `mise run`.
PLAIN = """\
      - run: '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" repo-baseline check'
"""

HELPER_STEP = """\
      - if: ${{ !cancelled() }}
        uses: $/.github/actions/standing-issue
        with:
          findings: ${{ runner.temp }}/findings
"""

BARE_HELPER_STEP = """\
      - if: ${{ !cancelled() }}
        uses: $/.github/actions/standing-issue
"""

PLANTED = """\
---
name: planted
"on":
  schedule:
    - cron: 0 6 * * 1
jobs:
  check:
    runs-on: ubuntu-26.04
    steps:
{check}  called:
    uses: ./.github/workflows/callee.yml
  report:
    needs: [check, called]
    if: ${{{{ always() }}}}
    runs-on: ubuntu-26.04
    steps:
{report}"""


# A planted reporting workflow, red by message.
def plant(check: str, report: str) -> list[str]:
    """Write a planted workflow and check its tree.

    Returns:
        The messages.

    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / WORKFLOWS).mkdir(parents=True)
        (root / WORKFLOWS / "planted.yml").write_text(
            PLANTED.format(check=check, report=report)
        )
        return problems(root)


def test_as_built_passes() -> None:
    """A hand-off after the check and a download the helper reads pass."""
    assert plant(CHECK + HANDOFF_STEP, DOWNLOAD_STEP + HELPER_STEP) == []


def test_a_job_with_no_handoff() -> None:
    """A job that runs `mise run` and hands nothing on is red by name."""
    assert plant(CHECK, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: does not use {HANDOFF}"
    ]


def test_a_plain_run_job_with_no_handoff() -> None:
    """A job that records only through a plain `run:` step is in the set."""
    assert plant(PLAIN, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: does not use {HANDOFF}"
    ]


def test_a_job_with_no_steps_is_not_in_the_set() -> None:
    """A job that calls a reusable workflow hands nothing on and passes."""
    assert plant(PLAIN + HANDOFF_STEP, DOWNLOAD_STEP + HELPER_STEP) == []


def test_a_handoff_that_is_not_last() -> None:
    """A hand-off with a step after it is red by name."""
    assert plant(PLAIN + HANDOFF_STEP + PLAIN, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: {NOT_LAST}"
    ]


def test_a_scorecard_job_hands_nothing_on() -> None:
    """A job that runs Scorecard passes without the hand-off, and only so."""
    assert plant(SCORECARD_STEP, DOWNLOAD_STEP + HELPER_STEP) == []
    assert plant(SCORECARD_STEP + HANDOFF_STEP, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: {SCORECARD} refuses {HANDOFF}"
    ]


def test_a_step_of_the_action_that_can_be_skipped() -> None:
    """A step a failed job would skip is red by name; one that says so is not."""
    steps = [{"name": "stage", "if": ALWAYS}, {"name": "upload"}]
    assert action_problems({"runs": {"steps": steps}}) == [
        f".github/actions/findings/action.yml: upload is not if: {ALWAYS}"
    ]


@pytest.mark.parametrize("condition", ["success()", "!cancelled()"])
def test_a_handoff_that_can_be_skipped(condition: str) -> None:
    """A hand-off that a failed check or a cut-off job skips is red by name."""
    skipped = HANDOFF_STEP.replace(ALWAYS, f"${{{{ {condition} }}}}")
    assert plant(CHECK + skipped, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: the findings hand-off is not if: {ALWAYS}"
    ]


def test_a_report_with_no_download() -> None:
    """A report job that downloads nothing is red by name."""
    assert plant(CHECK + HANDOFF_STEP, HELPER_STEP) == [
        f"planted.yml: report: downloads no {PATTERN} before {HELPER}"
    ]


def test_a_download_after_the_helper() -> None:
    """A download the helper runs before is no download."""
    assert plant(CHECK + HANDOFF_STEP, HELPER_STEP + DOWNLOAD_STEP) == [
        f"planted.yml: report: downloads no {PATTERN} before {HELPER}"
    ]


def test_a_report_that_does_not_pass_the_flag() -> None:
    """A report job whose action is not given `findings:` is red by name."""
    assert plant(CHECK + HANDOFF_STEP, DOWNLOAD_STEP + BARE_HELPER_STEP) == [
        f"planted.yml: report: {HELPER} is not given findings: {DOWNLOAD_PATH}"
    ]
