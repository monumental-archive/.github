"""Table tests for lint:template-pins, belt/template_pins.py (#1887, #2706).

Each row plants workflow templates in a git tree with tagged commits,
calls the command's `main` in this process, standing in the tree with
the canon's identity planted as the package's tree, and asserts the
exit status and every line of the message: no template (the skip), a
pin that holds, each way a pin can fail, a clone with no release tag,
and the refusals (a template that is not UTF-8, no identity, an
argument).

scorecard.yml is self-contained by design: Scorecard's publish path
refuses a reusable workflow. Its `report` job needs two canon actions,
`canon` for the belt's Python (owner's ruling, 2026-11-21) and
`standing-issue` for the red-check issues (#2224), so those two pins
are allowed and held to the same released SHA as every other.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, identity, launcher, template_pins, tracked
from tests.support import shared as support
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:template-pins"


CANON = "monumental-archive/.github"
ACTION = f"{CANON}/.github/actions/canon"
STANDING = f"{CANON}/.github/actions/standing-issue"
REUSABLE = f"{CANON}/.github/workflows/ci.yml"
SCORECARD = "workflow-templates/scorecard.yml"
STUB = "workflow-templates/records.yml"
TAIL = [
    "  templates pin one merged, RELEASED canon SHA and move together",
    (
        "  (#111, #233); scorecard.yml pins the canon actions, never a reusable"
        " (#1887, #2224)."
    ),
]


def template(uses: str, sha: str) -> str:
    """Write a template with one canon pin beside a foreign one.

    Returns:
        The template's text.

    """
    return (
        "jobs:\n  a:\n    steps:\n"
        "      - uses: ossf/scorecard-action@" + "0" * 40 + " # v2\n"
        f"      - uses: {uses}@{sha} # v1.0.0\n"
    )


def report_job(canon_sha: str, standing_sha: str) -> str:
    """Write scorecard's report job: the canon action, then standing-issue.

    Returns:
        The template's text.

    """
    return (
        "jobs:\n  report:\n    steps:\n"
        f"      - uses: {ACTION}@{canon_sha} # v1.0.0\n"
        f"      - uses: {STANDING}@{standing_sha} # v1.0.0\n"
    )


def red(*violations: str) -> list[str]:
    """Build the red message for some violations.

    Returns:
        Its lines.

    """
    head = f"lint:template-pins: template pin violations: {' '.join(violations)}"
    return [head, *TAIL]


class Pins:
    """Planted templates in a tree with a released commit."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant a tree whose first commit is released as v1.0.0."""
        self.tree = tree
        self.env = env()
        self.git("init", "-q")
        self.sha = self.commit("v1.0.0")
        (self.tree / "workflow-templates").mkdir()

    def git(self, *args: str) -> str:
        """Run git in the planted tree, unsigned.

        Returns:
            Its standard output.

        """
        unsigned = ("-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false")
        return subprocess.run(
            ["git", *unsigned, *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit(self, tag: str = "") -> str:
        """Make an empty commit, tagged when a tag is given.

        Returns:
            Its SHA.

        """
        self.git("commit", "-q", "--allow-empty", "-m", tag or "untagged")
        if tag:
            self.git("tag", tag)
        return self.git("rev-parse", "HEAD").strip()

    def plant(self, name: str, text: str | bytes) -> None:
        """Write one template and track it: the task reads tracked files (#1986)."""
        path = self.tree / name
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        self.git("add", "--", name)


@pytest.fixture
def pins(
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Pins:
    """Give a row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The row's Pins.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    tree = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(tree)
    return Pins(tree, env)


def test_no_templates_is_skipped_by_name(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked workflow template: the task's skip line, 0 (#2706)."""
    assert pins.tree.is_dir()
    assert template_pins.main([]) == 0
    assert capfd.readouterr() == (
        "lint:template-pins: no workflow-templates/, skipped\n",
        "",
    )


def test_canon_action_pin_passes(pins: Pins, capfd: pytest.CaptureFixture[str]) -> None:
    """The canon action, at a released SHA, is scorecard's one pin."""
    pins.plant(SCORECARD, template(ACTION, pins.sha))
    status = template_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    expected = (
        "lint:template-pins: 1 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as v1.0.0"
    )
    assert out.splitlines() == [expected]


def test_templates_that_pin_nothing_say_so(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A template that calls nothing of the canon's: no pin, and no release."""
    pins.plant(SCORECARD, "on: push\njobs: {}\n")
    assert template_pins.main([]) == 0
    assert capfd.readouterr() == (
        (
            "lint:template-pins: 0 pins at one ancestor SHA, scorecard calls no"
            " reusable, released as none\n"
        ),
        "",
    )


def test_both_canon_actions_on_one_released_sha_pass(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """Scorecard's two canon actions, on one released SHA, pass (#2224)."""
    pins.plant(SCORECARD, report_job(pins.sha, pins.sha))
    status = template_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    expected = (
        "lint:template-pins: 2 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as v1.0.0"
    )
    assert out.splitlines() == [expected]


def test_canon_actions_on_two_shas_are_red(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """Scorecard's two canon actions on two released SHAs are red, both named."""
    newer = pins.commit("v1.1.0")
    pins.plant(SCORECARD, report_job(pins.sha, newer))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = f"(templates disagree, 2 distinct SHAs: {pins.sha} {newer})"
    assert err.splitlines() == red(violation)


def test_reusable_workflow_pin_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reusable workflow pinned in scorecard.yml is red by message."""
    pins.plant(SCORECARD, template(REUSABLE, pins.sha))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = f"{SCORECARD}(pins a reusable workflow: self-contained by design)"
    assert err.splitlines() == red(violation)


def test_short_sha_is_red(pins: Pins, capfd: pytest.CaptureFixture[str]) -> None:
    """A pin that is not 40 hex is red by message."""
    pins.plant(STUB, template(REUSABLE, pins.sha[:12]))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = f"{STUB}(pin is not a full 40-hex SHA)"
    assert err.splitlines() == red(violation)


def test_a_canon_uses_under_a_quoted_key_is_judged(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A quoted `uses` is a `uses`: its short SHA is red (#3456)."""
    text = template(REUSABLE, pins.sha[:12]).replace("uses:", '"uses":')
    pins.plant(STUB, text)
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    assert err.splitlines() == red(f"{STUB}(pin is not a full 40-hex SHA)")


def test_a_side_branch_is_red(pins: Pins, capfd: pytest.CaptureFixture[str]) -> None:
    """A released SHA off HEAD's line, sharing its root, is no ancestor."""
    home = pins.git("branch", "--show-current").strip()
    pins.git("checkout", "-q", "-b", "side")
    side = pins.commit("v1.1.0")
    pins.git("checkout", "-q", home)
    pins.commit()
    pins.plant(STUB, template(REUSABLE, side))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    assert err.splitlines() == red(f"{STUB}({side[:8]} not an ancestor of HEAD)")


def test_foreign_history_is_red(pins: Pins, capfd: pytest.CaptureFixture[str]) -> None:
    """A SHA HEAD does not contain is red, and names no release."""
    home = pins.git("branch", "--show-current").strip()
    pins.git("checkout", "-q", "--orphan", "other")
    foreign = pins.commit("v9.0.0")
    pins.git("checkout", "-q", home)
    pins.plant(STUB, template(REUSABLE, foreign))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = f"{STUB}({foreign[:8]} not an ancestor of HEAD)"
    assert err.splitlines() == red(violation)


def test_a_sha_the_clone_does_not_hold_is_red_in_the_lints_words(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """No ancestor and no release, and git's own complaint is not shown."""
    absent = "f" * 40
    pins.plant(STUB, template(REUSABLE, absent))
    status = template_pins.main([])
    assert (status, capfd.readouterr().err.splitlines()) == (
        1,
        red(
            f"{STUB}(ffffffff not an ancestor of HEAD)",
            "(ffffffff names no released tag — pins must name a release,"
            " not any ancestor)",
        ),
    )


def test_a_clone_git_cannot_read_is_not_a_violation(pins: Pins) -> None:
    """A broken config: git's refusal, never "not an ancestor" (#3063)."""
    pins.plant(STUB, template(REUSABLE, pins.sha))
    with (pins.tree / ".git" / "config").open("a") as config:
        config.write("[core\n")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            rf"^git could not say whether '{pins.sha}' is a commit \(exit 128\):"
            r" fatal: bad config line "
        ),
    ):
        template_pins.template_pins(Path(STUB), CANON)


def test_a_head_git_cannot_follow_is_not_a_violation(pins: Pins) -> None:
    """The commit is held and HEAD names none: git's refusal (#3063)."""
    pins.plant(STUB, template(REUSABLE, pins.sha))
    pins.git("symbolic-ref", "HEAD", "refs/heads/unborn")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            rf"^git could not say whether {pins.sha} is an ancestor of HEAD"
            r" \(exit 128\): fatal: "
        ),
    ):
        template_pins.template_pins(Path(STUB), CANON)


def test_two_templates_on_one_sha_count_every_pin(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow pin and scorecard's action on one released SHA: 2 pins."""
    pins.plant(STUB, template(REUSABLE, pins.sha))
    pins.plant(SCORECARD, template(ACTION, pins.sha))
    status = template_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    expected = (
        "lint:template-pins: 2 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as v1.0.0"
    )
    assert out.splitlines() == [expected]


def test_a_violation_stands_when_a_later_template_holds(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A short pin in the first template, a clean second: still red."""
    pins.plant(STUB, template(REUSABLE, pins.sha[:12]))
    pins.plant(SCORECARD, template(ACTION, pins.sha))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    assert err.splitlines() == red(f"{STUB}(pin is not a full 40-hex SHA)")


def test_every_pin_of_a_template_is_judged(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A short pin, then an unreleased one: both violations, in order."""
    untagged = pins.commit()
    text = template(REUSABLE, pins.sha[:12]) + f"      - uses: {REUSABLE}@{untagged}\n"
    pins.plant(STUB, text)
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    unreleased = (
        f"({untagged[:8]} names no released tag — pins must name a release,"
        " not any ancestor)"
    )
    assert err.splitlines() == red(f"{STUB}(pin is not a full 40-hex SHA)", unreleased)


def test_templates_disagree_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two templates on two SHAs are red, both named."""
    newer = pins.commit("v1.1.0")
    pins.plant(STUB, template(REUSABLE, pins.sha))
    pins.plant(SCORECARD, template(ACTION, newer))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = f"(templates disagree, 2 distinct SHAs: {pins.sha} {newer})"
    assert err.splitlines() == red(violation)


def test_unreleased_sha_is_red(pins: Pins, capfd: pytest.CaptureFixture[str]) -> None:
    """An ancestor no tag names is red: a pin names a release."""
    untagged = pins.commit()
    pins.plant(STUB, template(REUSABLE, untagged))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = (
        f"({untagged[:8]} names no released tag — pins must name a release,"
        " not any ancestor)"
    )
    assert err.splitlines() == red(violation)


def test_a_tag_that_is_not_a_release_names_none(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pin tagged only `nightly` names no release."""
    marked = pins.commit("nightly")
    pins.plant(STUB, template(REUSABLE, marked))
    status = template_pins.main([])
    err = capfd.readouterr().err
    assert status == 1
    violation = (
        f"({marked[:8]} names no released tag — pins must name a release,"
        " not any ancestor)"
    )
    assert err.splitlines() == red(violation)


def test_no_release_tag_skips_the_release_check_by_name(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """A clone whose one tag is no release says it skipped the check."""
    pins.git("tag", "-d", "v1.0.0")
    pins.git("tag", "nightly", pins.sha)
    pins.plant(STUB, template(REUSABLE, pins.sha))
    status = template_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    expected = (
        "lint:template-pins: 1 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as (no tags in this clone, released-tag check"
        " skipped)"
    )
    assert out.splitlines() == [expected]


def test_tags_git_cannot_list_are_not_no_tags(pins: Pins) -> None:
    """An unreadable config: git's refusal, never the skip for a clone with none."""
    with (pins.tree / ".git" / "config").open("a") as config:
        config.write("[core\n")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the release tags \(exit 128\): fatal: bad config ",
    ):
        template_pins.released([pins.sha])


def test_not_utf8_is_the_one_refusal(pins: Pins) -> None:
    """A template that is not UTF-8: refused, the file its subject, 2 (#2706)."""
    pins.plant(STUB, b"jobs: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        template_pins.main([])
    assert str(refused.value) == "not UTF-8: byte 6 cannot be decoded"
    assert (refused.value.subject, refused.value.status) == (STUB, 2)


def test_not_utf8_is_the_launchers_finding(
    pins: Pins, capfd: pytest.CaptureFixture[str]
) -> None:
    """Ended as the launcher ends it: refused by name, exit 2."""
    pins.plant(STUB, b"jobs: \xff\n")
    assert launcher.ended(lambda: template_pins.main([])) == 2
    err = capfd.readouterr().err
    assert err == f"lint:template-pins: {STUB}: not UTF-8: byte 6 cannot be decoded\n"


def test_no_identity_is_the_launchers_finding(
    pins: Pins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    pins.plant(STUB, template(REUSABLE, pins.sha))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: template_pins.main([])) == 1
    declaration = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: {declaration} missing — a tree carrying the belt owes the"
            " identity declaration (#579)\n"
        ),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own templates: one named is argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        template_pins.main([STUB])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err.splitlines() == [
        "usage: belt template-pins [-h]",
        f"belt template-pins: error: unrecognized arguments: {STUB}",
    ]


def test_a_tag_that_is_not_utf8_is_refused() -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff\n")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        template_pins.first_tag()
