"""`belt record-draft` against a stubbed forge, in process (#597, #2191).

Each row calls `main` with the inputs the release steps set, and a stub
`gh` first on PATH. The stub answers the one read the recorder makes
from the release the row describes, and keeps the notes the recorder
would have posted, so a row asserts what was written rather than that
something was. Every refusal row asserts its message and that nothing
was posted: a draft is never deleted, and a wrong record is never
written over it.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt.release import record_draft

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests import support

COMMAND = "record-draft"
RUN = "https://example/run/1"
# The status the stub's refused edit exits with.
EDIT_REFUSED = 4
# The forge: every call's arguments go to ${STATE}/calls; `release view`
# prints ${STATE}/view.json, or refuses when there is none; `release
# edit` keeps its notes in ${STATE}/posted, or refuses when
# ${STATE}/edit-refused exists.
GH_STUB = """#!/usr/bin/env bash
set -uo pipefail
printf '%s\\n' "$*" >> "${STATE}/calls"
if [[ ${1:-} == release && ${2:-} == view ]]; then
  [[ -f ${STATE}/view.json ]] || { echo "release not found" >&2; exit 1; }
  cat "${STATE}/view.json"
  exit 0
fi
if [[ ${1:-} == release && ${2:-} == edit ]]; then
  [[ ! -f ${STATE}/edit-refused ]] || { echo "HTTP 403" >&2; exit 4; }
  notes=""
  while (($#)); do
    if [[ $1 == --notes-file ]]; then notes="$2"; fi
    shift
  done
  cat -- "${notes}" > "${STATE}/posted"
  exit 0
fi
echo "gh stub: refusing '$*'" >&2
exit 1
"""
NOTHING_PUBLIC = (
    "`v1.0.0` was tagged, and its publish run failed before anything"
    " became public. Tags are immutable, so this version number is spent:"
    " nothing shipped under it and nothing can. This draft is the record"
    " of that, not a release in flight."
)
SOME_PUBLIC_HEAD = (
    "`v1.0.0` was tagged, and its publish run failed after these became"
    " public, and they remain:\n\n"
)
SOME_PUBLIC_TAIL = (
    "\nTags are immutable, so this version number is spent: the release"
    " never published, and nothing more can ship under it. This draft is"
    " the record of that, not a release in flight."
)
UNKNOWN_RESULT = (
    "REGISTRIES: npm has job result 'neutral', not success, failure,"
    " cancelled, skipped or empty"
)
NOT_EVIDENCE = "REGISTRIES is evidence of a publish run: it needs KIND=burn and RUN_URL"


class Recorder:
    """One row's forge, inputs and captured output."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
    ) -> None:
        """Install the stub and default the forge to an unannotated draft."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.state = tmp_path / "state"
        self.state.mkdir()
        stubs = tmp_path / "stubs"
        stubs.mkdir()
        gh = stubs / "gh"
        gh.write_text(GH_STUB)
        gh.chmod(0o755)
        home = tmp_path / "home"
        home.mkdir()
        for name, value in env(home).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("STATE", str(self.state))
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setenv("MISE_TASK_NAME", "")
        monkeypatch.setattr(sys, "argv", [COMMAND])
        self.forge(is_draft=True, body="the release notes\n")

    def forge(self, *, is_draft: bool | None, body: str = "") -> None:
        """Set what the stubbed forge says; None is no release at all."""
        view = self.state / "view.json"
        if is_draft is None:
            view.unlink(missing_ok=True)
            return
        answer: dict[str, object] = {"isDraft": is_draft, "body": body}
        view.write_text(json.dumps(answer))

    def run(self, **inputs: str) -> tuple[int, str, str]:
        """Record with these inputs, as the release step sets them.

        Returns:
            The status, stdout and stderr.

        """
        for name, value in inputs.items():
            self.monkeypatch.setenv(name, value)
        status = launcher.ended(lambda: record_draft.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err

    def posted(self) -> str:
        """Read back what the recorder posted.

        Returns:
            The notes posted, or the empty string when none were.

        """
        posted = self.state / "posted"
        return posted.read_text() if posted.exists() else ""


@pytest.fixture
def recorder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Recorder:
    """Give each row its own forge.

    Returns:
        The row's Recorder.

    """
    return Recorder(tmp_path, monkeypatch, capfd, env)


@pytest.fixture
def far_from_utc() -> Iterator[None]:
    """Put the machine's zone fourteen hours from UTC for the row.

    The zone is read again by `time.tzset`, before and after, so the
    row's zone never outlives it.

    Yields:
        Nothing; the zone is set while the row runs.

    """
    was = os.environ.get("TZ")
    os.environ["TZ"] = "Etc/GMT-14"
    time.tzset()
    try:
        yield
    finally:
        if was is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = was
        time.tzset()


def refused(recorder: Recorder, message: str, **inputs: str) -> None:
    """Assert the recorder refuses with exactly this finding, posting nothing."""
    status, out, err = recorder.run(**inputs)
    assert status == 1
    assert not out
    assert f"{COMMAND}: {message}\n" == err
    assert not recorder.posted()


# The inputs the recorder will not act on.
@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        ({"TAG": "v1.0.0", "KIND": "burn"}, "REPO is unset"),
        ({"REPO": "o/r", "KIND": "burn"}, "TAG is unset"),
        (
            {"REPO": "o/r", "TAG": "v1.0.0", "KIND": "cleanup"},
            "KIND must be burn or rehearsal, got 'cleanup'",
        ),
        (
            {"REPO": "o/r", "TAG": "v1.0.0"},
            "KIND must be burn or rehearsal, got ''",
        ),
        (
            {
                "REPO": "o/r",
                "TAG": "v1.0.0",
                "KIND": "burn",
                "REGISTRIES": "npm=success",
            },
            NOT_EVIDENCE,
        ),
        (
            {
                "REPO": "o/r",
                "TAG": "v1.0.0",
                "KIND": "rehearsal",
                "RUN_URL": RUN,
                "REGISTRIES": "npm=success",
            },
            NOT_EVIDENCE,
        ),
        (
            {
                "REPO": "o/r",
                "TAG": "v1.0.0",
                "KIND": "burn",
                "RUN_URL": RUN,
                "REGISTRIES": "npm",
            },
            "REGISTRIES line 'npm' is not <registry>=<job result>",
        ),
        (
            {
                "REPO": "o/r",
                "TAG": "v1.0.0",
                "KIND": "burn",
                "RUN_URL": RUN,
                "REGISTRIES": "=success",
            },
            "REGISTRIES line '=success' is not <registry>=<job result>",
        ),
        (
            {
                "REPO": "o/r",
                "TAG": "v1.0.0",
                "KIND": "burn",
                "RUN_URL": RUN,
                "REGISTRIES": "npm=neutral",
            },
            UNKNOWN_RESULT,
        ),
    ],
    ids=[
        "no-repo",
        "no-tag",
        "a-third-kind",
        "no-kind",
        "registries-without-a-run",
        "registries-on-a-rehearsal",
        "a-line-without-a-result",
        "a-line-without-a-registry",
        "an-unknown-result",
    ],
)
def test_an_input_it_will_not_act_on_is_refused(
    recorder: Recorder, inputs: dict[str, str], message: str
) -> None:
    """Each refusal names its input, before the forge is read."""
    refused(recorder, message, **inputs)


def test_the_repository_defaults_to_the_runs_own(recorder: Recorder) -> None:
    """REPO falls back to GITHUB_REPOSITORY, as a workflow step sets it."""
    status, out, _ = recorder.run(GITHUB_REPOSITORY="o/r", TAG="v1.0.0", KIND="burn")
    assert status == 0
    assert out == "record-draft: recorded burn on o/r@v1.0.0\n"


def test_a_read_that_fails_is_never_read_as_no_record_yet(recorder: Recorder) -> None:
    """An unreadable release stops the recorder; nothing is posted.

    Treating a failed read as "nothing there" would annotate a release
    that has already published, or write a second record onto an
    annotated draft.
    """
    recorder.forge(is_draft=None)
    status, _, err = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert status == 1
    assert err.endswith(
        f"{COMMAND}: no release at o/r@v1.0.0, or it could not be read\n"
    ), err
    assert not recorder.posted()


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ('{"body": ""}', "its isDraft is not true or false"),
        ('{"isDraft": 1, "body": ""}', "its isDraft is not true or false"),
        ("[]", "gh's answer is not an object"),
        ('{"isDraft": true, "body": 1}', "its body is not a string"),
        ("{", "Expecting property name enclosed in double quotes"),
    ],
    ids=["no-draft-state", "a-number", "not-an-object", "a-body-not-text", "not-json"],
)
def test_an_answer_that_is_not_a_release_is_never_read_as_one(
    recorder: Recorder, answer: str, reason: str
) -> None:
    """A read that is not a release's state is unreadable, not "published".

    The finding says what the reader refused (#2478).
    """
    (recorder.state / "view.json").write_text(answer)
    status, out, err = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{COMMAND}: no release at o/r@v1.0.0, or it could not be read: {reason}"
    ), err
    assert not recorder.posted()


def test_a_release_with_no_notes_is_recorded_above_nothing(
    recorder: Recorder,
) -> None:
    """An answer without a body is a draft with no notes yet."""
    (recorder.state / "view.json").write_text('{"isDraft": true}')
    status, _, _ = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert status == 0
    assert recorder.posted().endswith("\n\n---\n\n")


def test_the_forge_is_asked_about_the_release_named(recorder: Recorder) -> None:
    """One read and one edit, each naming the tag and the repository."""
    recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    calls = (recorder.state / "calls").read_text().splitlines()
    assert calls == [
        "release view v1.0.0 --repo o/r --json isDraft,body",
        "release edit v1.0.0 --repo o/r --notes-file -",
    ]


def test_a_published_release_is_its_own_record(recorder: Recorder) -> None:
    """Not a failure: exit 0, and nothing posted."""
    recorder.forge(is_draft=False)
    status, out, _ = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert status == 0
    assert out == (
        "record-draft: o/r@v1.0.0 is published — a published release is its"
        " own record, nothing to annotate\n"
    )
    assert not recorder.posted()


def test_an_existing_record_is_left_alone(recorder: Recorder) -> None:
    """Idempotent: the marker is the check, so re-running is safe."""
    recorder.forge(is_draft=True, body="<!-- draft-record: burn -->\nwritten\n")
    status, out, _ = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert status == 0
    assert out == "record-draft: o/r@v1.0.0 already carries a record, leaving it\n"
    assert not recorder.posted()


def test_a_refused_write_fails_by_name(recorder: Recorder) -> None:
    """The forge's refusal is the recorder's status, said as a finding."""
    (recorder.state / "edit-refused").write_text("")
    status, out, err = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    assert status == EDIT_REFUSED
    assert not out
    assert err.endswith(f"{COMMAND}: could not write the record onto o/r@v1.0.0\n")


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, with the module's first line."""
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        record_draft.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        "usage: belt record-draft [-h]\n\n"
        "Turn a leftover draft release into the written record of why it"
        " exists.\n\n"
        "options:\n"
        "  -h, --help  show this help message and exit\n"
    )


@pytest.mark.usefixtures("far_from_utc")
def test_the_record_is_stamped_in_utc(recorder: Recorder) -> None:
    """The stamp ends in Z, so it is UTC whatever the machine's zone."""
    before = dt.datetime.now(dt.UTC).replace(microsecond=0)
    recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    after = dt.datetime.now(dt.UTC)
    _, _, tail = recorder.posted().partition("- Recorded: ")
    stamp = dt.datetime.strptime(tail.partition("\n")[0], "%Y-%m-%dT%H:%M:%S%z")
    assert before <= stamp <= after, stamp


# What the record SAYS, which is the whole point of writing one.
def test_a_burn_with_a_run_cites_it(recorder: Recorder) -> None:
    """The evidence outlives the logs, which expire at 90 days."""
    status, out, _ = recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn", RUN_URL=RUN)
    posted = recorder.posted()
    assert status == 0
    assert out == "record-draft: recorded burn on o/r@v1.0.0\n"
    head, _, tail = posted.partition("- Recorded: ")
    assert head == (
        "<!-- draft-record: burn -->\n"
        "**Burned version — never released.**\n\n"
        f"{NOTHING_PUBLIC}\n\n"
        f"- Burned by: {RUN}\n"
    )
    stamp, _, rest = tail.partition("\n")
    assert len(stamp) == len("2026-12-04T00:00:00Z"), stamp
    assert stamp.endswith("Z")
    assert rest == (
        "- Fixed forward in: pending — no fix had been cut when this record"
        " was written\n\n---\n\nthe release notes"
    )


def test_a_burn_with_no_run_does_not_fabricate_one(recorder: Recorder) -> None:
    """A citation for a run that never existed is the shape audits catch."""
    recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn")
    posted = recorder.posted()
    assert (
        "`v1.0.0` was tagged and never published; no publish run for it"
        " survives in the record. Tags are immutable"
    ) in posted
    assert (
        "- Burned by: no run recorded — written from the release history\n"
    ) in posted
    assert "its publish run failed" not in posted


def test_a_burn_names_the_fix_once_one_is_cut(recorder: Recorder) -> None:
    """The backfill completes the record the automatic path left pending."""
    recorder.run(REPO="o/r", TAG="v1.0.0", KIND="burn", FIXED_FORWARD="v1.0.1")
    assert "- Fixed forward in: v1.0.1\n" in recorder.posted()


def test_a_rehearsal_is_not_described_as_a_burn(recorder: Recorder) -> None:
    """A dry run leaves a draft ON PURPOSE and is otherwise identical."""
    status, out, _ = recorder.run(
        REPO="o/r", TAG="v1.0.0", KIND="rehearsal", RUN_URL="https://e/r/2"
    )
    posted = recorder.posted()
    assert status == 0
    assert out == "record-draft: recorded rehearsal on o/r@v1.0.0\n"
    assert posted.startswith(
        "<!-- draft-record: rehearsal -->\n"
        "**Rehearsal — deliberately left unpublished.**\n\n"
        "`v1.0.0` was published with `dry-run: true`. The evidence bundle"
        " was attached and the release was left a draft on purpose. The tag"
        " is immutable all the same, so the version number is spent.\n\n"
        "- Rehearsed by: https://e/r/2\n"
    )
    assert "Burned" not in posted
    assert "Fixed forward" not in posted


# What a burn left on the registries, read from its job results (#1280).
def burn(recorder: Recorder, registries: str) -> str:
    """Record a burn with these job results.

    Returns:
        The notes posted.

    """
    status, _, err = recorder.run(
        REPO="o/r", TAG="v1.0.0", KIND="burn", RUN_URL=RUN, REGISTRIES=registries
    )
    assert status == 0, err
    return recorder.posted()


def test_nothing_public_when_every_registry_job_skipped(recorder: Recorder) -> None:
    """A run that died before its commit point keeps the old sentence."""
    posted = burn(
        recorder,
        "crates.io=skipped\nnpm=skipped\n"
        "ghcr.io (extension images)=skipped\nghcr.io (image)=\n",
    )
    assert NOTHING_PUBLIC in posted
    assert "remain" not in posted


def test_some_public_names_each_registry_that_succeeded(recorder: Recorder) -> None:
    """The shape edtf v1.3.3 burned in: npm and image tags out, crates.io red."""
    posted = burn(
        recorder,
        "crates.io=failure\nnpm=success\n"
        "ghcr.io (extension images)=success\nghcr.io (image)=skipped\n",
    )
    assert (
        SOME_PUBLIC_HEAD
        + "- npm\n- ghcr.io (extension images)\n"
        + "- crates.io: may be partly published\n"
        + SOME_PUBLIC_TAIL
    ) in posted
    assert "before anything" not in posted
    assert "ghcr.io (image)" not in posted


def test_a_blank_line_between_results_is_stepped_over(recorder: Recorder) -> None:
    """A result after a blank line is read like any other."""
    posted = burn(recorder, "crates.io=skipped\n\nnpm=success\n")
    assert SOME_PUBLIC_HEAD + "- npm\n" + SOME_PUBLIC_TAIL in posted


def test_the_result_is_after_the_last_equals_sign(recorder: Recorder) -> None:
    """A job result holds no `=`, so a registry's name may."""
    posted = burn(recorder, "registry=x=success\n")
    assert SOME_PUBLIC_HEAD + "- registry=x\n" + SOME_PUBLIC_TAIL in posted


def test_a_cancelled_upload_may_be_partly_published(recorder: Recorder) -> None:
    """Cancelled mid-upload is the same claim as failed mid-upload."""
    posted = burn(recorder, "npm=cancelled\n")
    assert (
        SOME_PUBLIC_HEAD + "- npm: may be partly published\n" + SOME_PUBLIC_TAIL
    ) in posted


def test_a_result_github_does_not_report_is_refused_on_registries() -> None:
    """The reader raises the one refusal: its words, REGISTRIES and 1."""
    draft = record_draft.Draft(
        repo="o/r", tag="v1.0.0", kind="burn", run_url="u", registries="npm=neutral"
    )
    with pytest.raises(findings.RefusedError) as refused:
        record_draft.became_public(draft)
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        (
            "npm has job result 'neutral', not success, failure, cancelled,"
            " skipped or empty"
        ),
        "REGISTRIES",
        1,
    )
