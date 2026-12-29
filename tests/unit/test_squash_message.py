"""Call `belt squash-message` against a stub `mise` (#1386).

The gate's squash-message step is now one call to the helper. These rows
run it as the step does, with a stub `mise` first on PATH that keeps a
copy of the message `commits:check` was handed and answers with the
row's verdict. What a footer is, the belt's own stele answers (#3277), so
a row that passes the canon runs that stele, and none skips where it is
missing. Every refusal row asserts the step's message.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, pinned, squash_message
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

# A workflow step runs the command outside mise, so its findings carry
# the command's own name, which the launcher sets (findings.task_name,
# #1934).
STEP = "squash-message"
STUB_MISE = """#!/usr/bin/env bash
printf '%s\\n' "$*" > "${STUB_DIR}/mise-args"
cp "${ORG_COMMIT_MSG_FILE}" "${STUB_DIR}/checked-message"
exit "${STUB_EXIT}"
"""
OWN_REF = (
    f"::error::{STEP}: the PR title already ends in this pull request's own reference"
    " (#812), and the merge appends it again — the permanent subject would"
    " carry it twice — fix the TITLE: it carries the ISSUE reference only, the"
    " squash appends the PR's\n"
)
FAILS_CANON = (
    f"::error::{STEP}: the PR title and body become the permanent squash subject (plus"
    " ' (#812)') and body, and they fail the commit canon — fix the TITLE or the"
    " BODY, not a commit\n"
)
# monumental-archive/edtf#494's body, as the gate read it: its footer's
# third line starts `edtf-calendars: `, and its changelog entry was cut there.
EDTF_494 = (
    Path(__file__).resolve().parents[1] / "testdata" / "squash-message" / "edtf-494.txt"
)
PASSES = "squash-message: title and body mint a conforming commit\n"

# edtf#316's body as it was merged (a9035118): an attribution line after
# the breaking-change footer.
EDTF_316 = """\
edtf#289 removed the `pg14` Cargo feature from `edtf-postgres` under a
`feat` title that said the change was not breaking. Cargo's semver
rules class a removed feature as a major change, and `audit:semver`
judges it so against crates.io 1.3.5. The release plan takes the
number from commit types, so the open Release PR proposes 1.4.0.

This commit declares the break so the plan cuts 2.0.0 and its notes
list it. The diff is one sentence in the README paragraph that already
records Postgres 14 leaving the matrix. The type is `feat` because
`docs` and `chore` release nothing.

Refs #315

BREAKING CHANGE: the `pg14` feature of `edtf-postgres` is removed;
1.3.5 is the last release that has it.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
"""


class StepHarness:
    """Run the helper as the step does, with a stub `mise`."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Give each row its own stub `mise` and the directory it writes."""
        self.make_env = env
        self.tmp = tmp_path
        self.bindir = self.tmp / "bin"
        store.plant(self.bindir / "mise", STUB_MISE)

    def step_env(self, title: str, body: str | None, verdict: int) -> dict[str, str]:
        """Build the environment the workflow step hands the helper.

        Returns:
            The environment, the stub `mise` leading PATH.

        """
        env = self.make_env(
            PATH=f"{self.bindir}{os.pathsep}{os.environ['PATH']}",
            HOME=str(self.tmp),
            STUB_DIR=str(self.tmp),
            STUB_EXIT=str(verdict),
            PR_TITLE=title,
            PR_NUMBER="812",
        )
        if body is not None:
            env["PR_BODY"] = body
        return env

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        title: str,
        body: str | None,
        *,
        verdict: int = 0,
    ) -> None:
        """Set the step's world on one pull request, in this process (#1697)."""
        for name, value in (self.step_env(title, body, verdict)).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(sys, "argv", [STEP])

    def checked(self) -> str:
        """Read the message `commits:check` was handed.

        Returns:
            Its bytes, decoded, with every carriage return kept.

        """
        # Bytes, not read_text: universal newlines would turn a CRLF the
        # helper failed to strip into the LF this test expects (#880).
        return (self.tmp / "checked-message").read_bytes().decode()


@pytest.fixture
def step_harness(
    tmp_path: Path, env: support.Env, store: standins.Store
) -> StepHarness:
    """Give each row its own StepHarness.

    Returns:
        The row's StepHarness.

    """
    return StepHarness(tmp_path, env=env, store=store)


def test_title_ending_in_its_own_reference(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#800: the merge would append the PR's number a second time."""
    step_harness.enter(monkeypatch, "fix(ci): hold the title (#812)", "Body.")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == OWN_REF
    assert not (step_harness.tmp / "mise-args").exists()


def test_title_ending_in_the_issue_reference_is_the_convention(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only this PR's own number is refused, never the issue's."""
    step_harness.enter(monkeypatch, "fix(ci): hold the title (#800)", "Closes #800")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert out == PASSES
    assert (
        step_harness.checked()
        == "fix(ci): hold the title (#800) (#812)\n\nCloses #800\n"
    )
    assert (step_harness.tmp / "mise-args").read_text() == "run commits:check\n"


def test_body_with_carriage_returns(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#880: the API's CRLF body is measured without its CRs."""
    step_harness.enter(monkeypatch, "fix: x", "First line.\r\n\r\nSecond.\r\n")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert step_harness.checked() == "fix: x (#812)\n\nFirst line.\n\nSecond.\n\n"


def test_a_body_that_is_not_utf_8_is_handed_on_as_it_is(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The environment's bytes reach the canon and stele unchanged (#3653)."""
    step_harness.enter(monkeypatch, "fix: x", "\udce9t\udce9")
    status = launcher.ended(lambda: squash_message.main([]))
    assert (step_harness.tmp / "checked-message").read_bytes() == (
        b"fix: x (#812)\n\n\xe9t\xe9\n"
    )
    assert (status, *capfd.readouterr()) == (0, PASSES, "")


def test_empty_body_composes_the_subject_alone(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No body: the subject and nothing after it."""
    step_harness.enter(monkeypatch, "fix: x", "")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert step_harness.checked() == "fix: x (#812)\n"


def test_absent_body_composes_the_subject_alone(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pull request with no body at all reads as an empty one."""
    step_harness.enter(monkeypatch, "fix: x", None)
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert step_harness.checked() == "fix: x (#812)\n"


def test_whitespace_only_body_composes_the_subject_alone(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blank lines and CRs are no body."""
    step_harness.enter(monkeypatch, "fix: x", " \r\n\t\r\n")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert step_harness.checked() == "fix: x (#812)\n"


def test_a_no_break_space_is_a_body(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only ASCII whitespace is no body; any other character is one."""
    step_harness.enter(monkeypatch, "fix: x", "\u00a0")
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (0, PASSES, "")
    assert step_harness.checked() == "fix: x (#812)\n\n\u00a0\n"


def test_body_line_beginning_with_committer(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1529: GitHub splices its signature after such a line."""
    body = (
        "Then `HOME`, the git identity (the author and\r\n"
        "committer) and the row's own overrides.\r\n"
    )
    step_harness.enter(monkeypatch, "fix: x", body)
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        f"::error::{STEP}: PR body line 2 begins with 'committer':"
        ' "committer) and'
        " the row's own overrides.\" — GitHub splices the queue squash"
        " commit's signature after that line, the commit is unverifiable"
        " and the queue drops the pull request (#1529) — reword the BODY so"
        " no line starts with 'committer'\n"
    )
    assert not (step_harness.tmp / "mise-args").exists()


def test_committer_as_a_bare_prefix(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1529: no delimiter is needed; `committerx y` was spliced too."""
    step_harness.enter(monkeypatch, "fix: x", "Plain line.\ncommitterx y")
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert "PR body line 2 begins with 'committer'" in err


def test_committer_inside_a_line_is_not_a_header(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The measured verified shapes: mid-line, indented, capitalised."""
    body = "the committer) x\n    committer x\nCommitter x\nauthor x\n"
    step_harness.enter(monkeypatch, "fix: x", body)
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert out == PASSES


def test_failing_commit_check(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#411: the canon's refusal names what to fix, the title or the body."""
    step_harness.enter(monkeypatch, "Fix: Capitalised", "Body.", verdict=1)
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == FAILS_CANON
    assert step_harness.checked() == "Fix: Capitalised (#812)\n\nBody.\n"


@pytest.mark.parametrize(
    ("name", "value"),
    [("PR_NUMBER", None), ("PR_NUMBER", ""), ("PR_TITLE", None)],
)
def test_an_input_not_stated_is_refused(
    name: str,
    value: str | None,
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No number, or no title stated: refused by name, nothing checked."""
    step_harness.enter(monkeypatch, "feat: a title", "")
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (1, "", f"{STEP}: {name} must be set\n")
    assert not (step_harness.tmp / "checked-message").exists()


def test_a_blank_title_is_the_canons_to_judge(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A title stated blank is composed and handed on, not refused as unset."""
    step_harness.enter(monkeypatch, "", "", verdict=1)
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (1, "", FAILS_CANON)
    assert step_harness.checked() == " (#812)\n"


def test_a_body_with_a_paragraph_after_its_breaking_change_footer_composes(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#3221: the engine ends the break at the blank line, so nothing is refused."""
    step_harness.enter(monkeypatch, "feat: x", EDTF_316)
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (0, PASSES, "")
    assert step_harness.checked() == f"feat: x (#812)\n\n{EDTF_316}\n"


def cut(token: str) -> str:
    """Word the refusal of a body line that cuts a changelog entry.

    Returns:
        The finding's line.

    """
    return (
        f"::error::{STEP}: a body line that starts with '{token}' is read as a"
        " footer of its own, which ends the changelog text above it — reword so the"
        " line starts otherwise, or put a blank line before it if it is a footer of"
        " its own\n"
    )


def test_a_body_line_that_cuts_a_breaking_change_is_refused_by_its_token(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#3277: edtf#494 merged green, and its entry named five of nineteen types."""
    step_harness.enter(monkeypatch, "refactor!: x", EDTF_494.read_text())
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (1, "", cut("edtf-calendars"))


def test_the_same_body_with_a_blank_line_before_the_footer_passes(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A footer of its own paragraph cuts nothing."""
    text = EDTF_494.read_text()
    assert text.count("\nedtf-calendars: ") == 1
    body = text.replace("\nedtf-calendars: ", "\n\nedtf-calendars: ")
    step_harness.enter(monkeypatch, "refactor!: x", body)
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (0, PASSES, "")


def test_two_cuts_are_both_named(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every cut is named in one run, in the message's order."""
    body = "Release-Note: one\nfirst: a\n\nBREAKING CHANGE: two\nsecond: b\n"
    step_harness.enter(monkeypatch, "feat: x", body)
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (1, "", cut("first") + cut("second"))


def test_the_cuts_are_one_group_that_says_what_it_is(tmp_path: Path) -> None:
    """A caller that catches the refusals reads what they are of."""
    message = tmp_path / "message"
    message.write_text("fix: x\n\nRelease-Note: one\nfirst: a\n")
    with pytest.RaisesGroup(
        findings.RefusedError, match=r"^the body cuts a changelog entry$"
    ):
        squash_message.uncut(message)


def test_an_issue_reference_under_a_release_note_cuts_it(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The format's other separator: a token, a space and `#`."""
    step_harness.enter(monkeypatch, "fix: x", "Release-Note: a note\nCloses #17\n")
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (1, "", cut("Closes"))


def test_no_stele_is_red_by_name(
    step_harness: StepHarness,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A belt with no stele cannot read a footer, so no message passes."""
    step_harness.enter(monkeypatch, "fix: x", "")
    # The stub `mise` is a bash script, and git_only's directory has none.
    bins = tmp_path / "no-stele"
    bins.mkdir()
    for name in ("bash", "cp"):
        (bins / name).symlink_to(support.tool(name))
    monkeypatch.setenv("PATH", f"{step_harness.bindir}{os.pathsep}{bins}")
    status = launcher.ended(lambda: squash_message.main([]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{STEP}: stele is not on PATH\n  {pinned.FIX}\n",
    )
