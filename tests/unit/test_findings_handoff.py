"""Every job hands its findings to the report job (#1933).

A finding's writer names its own records file on a runner, under
`${RUNNER_TEMP}/findings/` (docs/findings.md, #1976), whatever ran it:
`mise run`, a workflow step, a script run bare. Jobs of one run share
nothing unless the workflow hands it on, so in every workflow whose
`report` job runs the standing-issue action (#2224):

- every job with `steps` that does not run the action ends with the
  upload of `${{ runner.temp }}/findings/`, as `findings-<job>-<index>`,
  however the job ended (#1976, #3161): one that was cut off hands on
  what it had recorded. Which jobs write records is not read from
  their `run:` text: every job is in the set, so no way of writing a
  record falls outside it. A job that calls a reusable workflow has no
  steps and is not in the set;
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
    HELPER,
    NAME,
    NOT_LAST,
    PATTERN,
    UPLOAD_PATH,
    WORKFLOWS,
    problems,
)

UPLOAD_STEP = """\
      - if: ${{ always() }}
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: findings-${{ github.job }}-${{ strategy.job-index }}
          path: ${{ runner.temp }}/findings/
          if-no-files-found: ignore
          retention-days: 1
"""

DOWNLOAD_STEP = """\
      - if: ${{ !cancelled() }}
        uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333
        with:
          pattern: findings-*
          merge-multiple: true
          path: ${{ runner.temp }}/findings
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
    """An upload after the check and a download the helper reads pass."""
    assert plant(CHECK + UPLOAD_STEP, DOWNLOAD_STEP + HELPER_STEP) == []


def test_a_job_with_no_upload() -> None:
    """A job that runs `mise run` and uploads nothing is red by name."""
    assert plant(CHECK, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: uploads no {NAME}"
    ]


def test_a_plain_run_job_with_no_upload() -> None:
    """A job that records only through a plain `run:` step is in the set."""
    assert plant(PLAIN, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: uploads no {NAME}"
    ]


def test_a_job_with_no_steps_is_not_in_the_set() -> None:
    """A job that calls a reusable workflow uploads nothing and passes."""
    assert plant(PLAIN + UPLOAD_STEP, DOWNLOAD_STEP + HELPER_STEP) == []


def test_an_upload_that_is_not_last() -> None:
    """An upload with a step after it is red by name."""
    assert plant(PLAIN + UPLOAD_STEP + PLAIN, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: {NOT_LAST}"
    ]


def test_an_upload_under_another_name() -> None:
    """An upload of the findings path under another name is red by name."""
    renamed = UPLOAD_STEP.replace(NAME, "findings-${{ github.job }}")
    assert plant(PLAIN + renamed, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: the findings upload's name is not {NAME}"
    ]


def test_an_upload_from_another_path() -> None:
    """An upload under the findings name from another path is red by name."""
    moved = UPLOAD_STEP.replace(UPLOAD_PATH, "${{ runner.temp }}/out/")
    assert plant(PLAIN + moved, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: the findings upload's path is not {UPLOAD_PATH}"
    ]


@pytest.mark.parametrize("condition", ["success()", "!cancelled()"])
def test_an_upload_that_can_be_skipped(condition: str) -> None:
    """An upload that a failed check or a cut-off job skips is red by name."""
    skipped = UPLOAD_STEP.replace(ALWAYS, f"${{{{ {condition} }}}}")
    assert plant(CHECK + skipped, DOWNLOAD_STEP + HELPER_STEP) == [
        f"planted.yml: check: the findings upload is not if: {ALWAYS}"
    ]


def test_a_report_with_no_download() -> None:
    """A report job that downloads nothing is red by name."""
    assert plant(CHECK + UPLOAD_STEP, HELPER_STEP) == [
        f"planted.yml: report: downloads no {PATTERN} before {HELPER}"
    ]


def test_a_download_after_the_helper() -> None:
    """A download the helper runs before is no download."""
    assert plant(CHECK + UPLOAD_STEP, HELPER_STEP + DOWNLOAD_STEP) == [
        f"planted.yml: report: downloads no {PATTERN} before {HELPER}"
    ]


def test_a_report_that_does_not_pass_the_flag() -> None:
    """A report job whose action is not given `findings:` is red by name."""
    assert plant(CHECK + UPLOAD_STEP, DOWNLOAD_STEP + BARE_HELPER_STEP) == [
        f"planted.yml: report: {HELPER} is not given findings: {DOWNLOAD_PATH}"
    ]
