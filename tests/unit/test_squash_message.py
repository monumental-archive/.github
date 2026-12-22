"""Call `belt squash-message` against a stub `mise` (#1386).

The gate's squash-message step is now one call to the helper. These rows
run it as the step does, with a stub `mise` first on PATH that keeps a
copy of the message `commits:check` was handed and answers with the
row's verdict. Every refusal row asserts the step's message.

The breaking-change footer rule (#1924) is held to its reader: one class
runs the belt's pinned `stele` over a scratch repository, one commit per
body, and asserts the rule refuses exactly the bodies whose rendered
"Breaking" entry carries text from after a blank line.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, squash_message
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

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
PASSES = "squash-message: title and body mint a conforming commit\n"
STELE = support.optional_tool("stele")
GIT = support.optional_tool("git")
# The release notes, the breaking changes lifted into their own group.
NOTES = ("derive", "notes", "-git-dir", ".", "-breaking-group", "Breaking")

# edtf#316's body as it was merged (a9035118): the attribution line
# after the footer became part of v2.0.0's "Breaking" entry.
ATTRIBUTION = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
EDTF_316_LEAD = """\
edtf#289 removed the `pg14` Cargo feature from `edtf-postgres` under a
`feat` title that said the change was not breaking. Cargo's semver
rules class a removed feature as a major change, and `audit:semver`
judges it so against crates.io 1.3.5. The release plan takes the
number from commit types, so the open Release PR proposes 1.4.0.

This commit declares the break so the plan cuts 2.0.0 and its notes
list it. The diff is one sentence in the README paragraph that already
records Postgres 14 leaving the matrix. The type is `feat` because
`docs` and `chore` release nothing.

"""
EDTF_316_FOOTERS = """\
Refs #315

BREAKING CHANGE: the `pg14` feature of `edtf-postgres` is removed;
1.3.5 is the last release that has it.
"""
EDTF_316 = f"{EDTF_316_LEAD}{EDTF_316_FOOTERS}\n{ATTRIBUTION}\n"
EDTF_316_FIXED = f"{EDTF_316_LEAD}{ATTRIBUTION}\n\n{EDTF_316_FOOTERS}"

# Every body the footer rule is held to, and whether it is refused.
# The last four are the bodies the issue probed stele 0.27.0 with.
BREAKING_ROWS: dict[str, tuple[str, bool]] = {
    "edtf#316 as it was": (EDTF_316, True),
    "edtf#316, attribution above the footer": (EDTF_316_FIXED, False),
    "hyphened token, then a paragraph": (
        "BREAKING-CHANGE: x is removed.\n\nA paragraph.",
        True,
    ),
    "footer after a footer line, then a paragraph": (
        "Refs #12\nBREAKING CHANGE: x is removed.\n\nA paragraph.",
        True,
    ),
    "a footer after the blank line": (
        "BREAKING CHANGE: x is removed.\n\nRefs #12",
        False,
    ),
    "a paragraph after another footer": ("Refs #12\n\nA paragraph.", False),
    "lower case is not the token": (
        "breaking change: x is removed.\n\nA paragraph.",
        False,
    ),
    "a two-line value": ("BREAKING CHANGE: x is removed;\nsecond line.", False),
    "trailing blank lines": ("BREAKING CHANGE: x is removed.\n\n\n", False),
    "probe A": (
        "BREAKING CHANGE: A is removed;\nsecond line.\n\nGenerated with Tool",
        True,
    ),
    "probe B": (
        "Refs #12\nBREAKING CHANGE: B is removed.\n\nGenerated with Tool",
        True,
    ),
    "probe C": (
        "Generated with Tool\n\nBREAKING CHANGE: C is removed.\nRefs #12",
        False,
    ),
    "probe D": (
        "BREAKING CHANGE: D is removed.\n\nCloses #9\n\ntrailing prose",
        False,
    ),
}


def refusal(number: int, line: str) -> str:
    """Build the step's refusal of a paragraph inside the break's footer.

    Returns:
        The workflow command the step prints.

    """
    return (
        f"::error::{STEP}: PR body line {number} follows a blank line inside the"
        f" BREAKING CHANGE footer: {line!r} — everything from a"
        " `BREAKING CHANGE:` footer to the next footer is the break's"
        " description in the release notes — move that text above the footer,"
        " so the footer and any footers after it end the body\n"
    )


class StepHarness:
    """Run the helper as the step does, with a stub `mise`."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give each row its own stub `mise` and the directory it writes."""
        self.make_env = env
        self.tmp = tmp_path
        bindir = self.tmp / "bin"
        bindir.mkdir()
        stub = bindir / "mise"
        stub.write_text(STUB_MISE)
        stub.chmod(0o755)
        self.bindir = bindir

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
def step_harness(tmp_path: Path, env: support.Env) -> StepHarness:
    """Give each row its own StepHarness.

    Returns:
        The row's StepHarness.

    """
    return StepHarness(tmp_path, env=env)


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


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", [STEP])
    with pytest.raises(SystemExit) as ended:
        squash_message.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out == (
        "usage: belt squash-message [-h]\n"
        "\n"
        "Compose the squash message and hold it to the commit canon\n"
        "\n"
        "options:\n"
        "  -h, --help  show this help message and exit\n"
    )


class BreakingFooter(StepHarness):
    """#1924: the break's footer ends the body, as stele will read it."""

    def assert_refused(
        self, number: int, line: str, status: int, out: str, err: str
    ) -> None:
        """Assert a row's run was refused, naming its line, before the canon."""
        assert status == 1, out + err
        assert err == refusal(number, line)
        assert not (self.tmp / "mise-args").exists()

    def assert_passes(self, row: str, status: int, out: str, err: str) -> None:
        """Assert a row's run reached the commit canon and passed."""
        body = BREAKING_ROWS[row][0]
        assert status == 0, out + err
        assert out == PASSES
        assert self.checked() == f"feat: x (#812)\n\n{body}\n"


@pytest.fixture
def breaking_footer_state(tmp_path: Path, env: support.Env) -> BreakingFooter:
    """Give each row its own BreakingFooter.

    Returns:
        The row's BreakingFooter.

    """
    return BreakingFooter(tmp_path, env=env)


def test_edtf_316_as_it_was_names_the_attribution(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: the attribution line was published as part of the break."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["edtf#316 as it was"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_refused(17, ATTRIBUTION, status, out, err)


def test_edtf_316_with_the_attribution_above_the_footer(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: the footers end the body, so the break is the footer alone."""
    breaking_footer_state.enter(
        monkeypatch,
        "feat: x",
        BREAKING_ROWS["edtf#316, attribution above the footer"][0],
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes(
        "edtf#316, attribution above the footer", status, out, err
    )


def test_hyphened_token_then_a_paragraph(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: BREAKING-CHANGE is the same footer (§16)."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["hyphened token, then a paragraph"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_refused(3, "A paragraph.", status, out, err)


def test_footer_after_a_footer_line_then_a_paragraph(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: a footer not first in its paragraph is still read."""
    breaking_footer_state.enter(
        monkeypatch,
        "feat: x",
        BREAKING_ROWS["footer after a footer line, then a paragraph"][0],
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_refused(4, "A paragraph.", status, out, err)


def test_a_footer_after_the_blank_line(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: the next footer ends the break's value."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["a footer after the blank line"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes(
        "a footer after the blank line", status, out, err
    )


def test_a_paragraph_after_another_footer(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: other footers' values are never rendered."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["a paragraph after another footer"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes(
        "a paragraph after another footer", status, out, err
    )


def test_lower_case_is_not_the_token(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: the token is upper case only (§15)."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["lower case is not the token"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes("lower case is not the token", status, out, err)


def test_a_two_line_value(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: a value may span lines; only a blank line splits it."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["a two-line value"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes("a two-line value", status, out, err)


def test_trailing_blank_lines(
    breaking_footer_state: BreakingFooter,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1924: blank lines that nothing follows are not a finding."""
    breaking_footer_state.enter(
        monkeypatch, "feat: x", BREAKING_ROWS["trailing blank lines"][0]
    )
    status = launcher.ended(lambda: squash_message.main([]))
    out, err = capfd.readouterr()
    breaking_footer_state.assert_passes("trailing blank lines", status, out, err)


@pytest.mark.usefixtures("breaking_footer_state")
def test_breaking_reads_the_footer() -> None:
    """#1924: the footer's lines, to the next footer or the end."""
    assert squash_message.breaking("Refs #1\nBREAKING CHANGE: a\nb\n\nCloses #2") == [
        "BREAKING CHANGE: a",
        "b",
        "",
    ]
    assert squash_message.breaking("Refs #1\n\nprose") == []
    assert squash_message.breaking("BREAKING-CHANGE: a\n\nc") == [
        "BREAKING-CHANGE: a",
        "",
        "c",
    ]


def entry_after_blank(body: str, entry: list[str]) -> bool:
    """Say whether a rendered entry carries body text from after a blank line.

    stele drops the footer's blank lines when it renders, so the entry's
    lines are found in the body in order and the blank lines between
    them are counted.

    Returns:
        True when a blank body line separates two of the entry's lines.

    Raises:
        AssertionError: The entry is not in the body.

    """
    lines = body.split("\n")
    for start, line in enumerate(lines):
        if not line.endswith(entry[0]):
            continue
        at, blank = start + 1, False
        for want in entry[1:]:
            while at < len(lines) and not lines[at].strip():
                at, blank = at + 1, True
            if at == len(lines) or lines[at] != want:
                break
            at += 1
        else:
            return blank
    msg = f"the entry {entry!r} is not in the body"
    raise AssertionError(msg)


class TheReaderAgrees:
    """#1924: the rule refuses exactly what stele would publish in the break."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Skip unless the belt's stele is installed; make the scratch repo."""
        self.make_env = env
        if not STELE or not GIT:
            pytest.skip("stele is the belt's release engine and renders the notes")
        self.tmp = tmp_path
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.env = self.make_env(self.tmp)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "chore: start")
        self.git("tag", "v1.0.0")

    def git(self, *args: str) -> str:
        """Run git in the scratch repository.

        Returns:
            Its standard output.

        """
        return subprocess.run(
            [
                "git",
                *("-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"),
                *args,
            ],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout

    def breaking_entry(self, body: str) -> list[str]:
        """Commit one body as the squash would and render its notes.

        Returns:
            The "Breaking" entry's lines, empty when there is none.

        """
        message = self.tmp / "message"
        message.write_text(f"feat: a row\n\n{body}\n")
        self.git(
            "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", str(message)
        )
        done = subprocess.run(
            ["stele", *NOTES],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        tags = self.git("tag", "--list", "v*").split()
        self.git("tag", f"v{len(tags) + 1}.0.0")
        section = done.stdout.split("### Breaking\n", 1)
        if len(section) == 1:
            return []
        entry = section[1].split("\n### ", 1)[0].strip("\n").split("\n")
        assert entry[0].startswith("- "), done.stdout
        assert sum(line.startswith("- ") for line in entry) == 1, done.stdout
        return [entry[0].removeprefix("- "), *entry[1:]]


@pytest.fixture
def the_reader_agrees(tmp_path: Path, env: support.Env) -> TheReaderAgrees:
    """Give each row its own TheReaderAgrees.

    Returns:
        The row's TheReaderAgrees.

    """
    return TheReaderAgrees(tmp_path, env=env)


def test_every_row(the_reader_agrees: TheReaderAgrees) -> None:
    """Refused exactly when the rendered break carries a later paragraph."""
    for body, refused in BREAKING_ROWS.values():
        entry = the_reader_agrees.breaking_entry(body)
        published = bool(entry) and entry_after_blank(body, entry)
        try:
            squash_message.breaking_footer(body)
        except findings.RefusedError:
            found = True
        else:
            found = False
        assert (found, published) == (refused, refused), entry
