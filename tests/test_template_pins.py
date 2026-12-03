"""Table tests for lint:template-pins and belt/template_pins.py (#1887).

Each row plants workflow templates in a git tree with tagged commits,
and asserts the exit status and every line of the message: a pin that
holds, each way a pin can fail, a clone with no tags, a template that
is not UTF-8, and a call with no canon. Two rows run the task's own
body, read from mise/config.toml: the skip when there are no templates,
and the canon action pin end to end; the rest call the helper's `main`
in this process, in the planted tree.

scorecard.yml is self-contained by design: Scorecard's publish path
refuses a reusable workflow. Its `report` job needs two canon actions,
`canon` for the belt's Python (owner's ruling, 2026-11-21) and
`standing-issue` for the red-check issues (#2224), so those two pins
are allowed and held to the same released SHA as every other.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, template_pins
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:template-pins"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
CANON_DIR = BELT.parent
BASH = support.tool("bash")
GIT = support.tool("git")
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


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def body() -> str:
    """Read lint:template-pins' run body from the belt's config.

    Returns:
        The bash the task runs.

    """
    config = decoded.load_toml((BELT / "config.toml").read_bytes())
    tasks = decoded.as_object(config["tasks"], "tasks")
    task = decoded.as_object(tasks["lint:template-pins"], "lint:template-pins")
    return decoded.as_str(task["run"], "lint:template-pins.run")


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

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a tree whose first commit is released as v1.0.0."""
        self.make_env = env
        self.tree = tmp_path
        self.env = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_BELT_DIR=str(BELT),
            ORG_CANON_DIR=str(CANON_DIR),
            ORG_PYTHON=sys.executable,
        )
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
            [GIT, *unsigned, *args],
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
            path.write_text(text, encoding="utf-8")
        self.git("add", "--", name)

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the task's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def task(self) -> subprocess.CompletedProcess[str]:
        """Run the task body in the planted tree.

        Returns:
            The finished process.

        """
        as_mise = support.task_run("lint:template-pins", body())
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )


@fixture
def pins(tmp_path: Path, env: support.Env) -> Pins:
    """Give each row its own Pins.

    Returns:
        The row's Pins.

    """
    return Pins(tmp_path, env=env)


def test_no_templates_is_skipped_by_name(pins: Pins) -> None:
    """No workflow-templates/: the task says it skipped."""
    shutil.rmtree(pins.tree / "workflow-templates")
    done = pins.task()
    same(done.returncode, 0, done.stderr)
    skipped = ["lint:template-pins: no workflow-templates/, skipped"]
    same(done.stdout.splitlines(), skipped)


def test_canon_action_pin_passes(pins: Pins) -> None:
    """The canon action, at a released SHA, is scorecard's one pin."""
    pins.plant(SCORECARD, template(ACTION, pins.sha))
    done = pins.task()
    same(done.returncode, 0, done.stderr)
    expected = (
        "lint:template-pins: 1 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as v1.0.0"
    )
    same(done.stdout.splitlines(), [expected])


def test_both_canon_actions_on_one_released_sha_pass(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scorecard's two canon actions, on one released SHA, pass (#2224)."""
    pins.plant(SCORECARD, report_job(pins.sha, pins.sha))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, SCORECARD])
    out, err = capfd.readouterr()
    same(status, 0, err)
    expected = (
        "lint:template-pins: 2 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as v1.0.0"
    )
    same(out.splitlines(), [expected])


def test_canon_actions_on_two_shas_are_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scorecard's two canon actions on two released SHAs are red, both named."""
    newer = pins.commit("v1.1.0")
    pins.plant(SCORECARD, report_job(pins.sha, newer))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, SCORECARD])
    err = capfd.readouterr().err
    same(status, 1)
    violation = f"(templates disagree, 2 distinct SHAs: {pins.sha} {newer})"
    same(err.splitlines(), red(violation))


def test_reusable_workflow_pin_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reusable workflow pinned in scorecard.yml is red by message."""
    pins.plant(SCORECARD, template(REUSABLE, pins.sha))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, SCORECARD])
    err = capfd.readouterr().err
    same(status, 1)
    violation = f"{SCORECARD}(pins a reusable workflow: self-contained by design)"
    same(err.splitlines(), red(violation))


def test_short_sha_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pin that is not 40 hex is red by message."""
    pins.plant(STUB, template(REUSABLE, pins.sha[:12]))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB])
    err = capfd.readouterr().err
    same(status, 1)
    violation = f"{STUB}(pin is not a full 40-hex SHA)"
    same(err.splitlines(), red(violation))


def test_foreign_history_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A SHA HEAD does not contain is red, and names no release."""
    home = pins.git("branch", "--show-current").strip()
    pins.git("checkout", "-q", "--orphan", "other")
    foreign = pins.commit("v9.0.0")
    pins.git("checkout", "-q", home)
    pins.plant(STUB, template(REUSABLE, foreign))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB])
    err = capfd.readouterr().err
    same(status, 1)
    violation = f"{STUB}({foreign[:8]} not an ancestor of HEAD)"
    same(err.splitlines(), red(violation))


def test_templates_disagree_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two templates on two SHAs are red, both named."""
    newer = pins.commit("v1.1.0")
    pins.plant(STUB, template(REUSABLE, pins.sha))
    pins.plant(SCORECARD, template(ACTION, newer))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB, SCORECARD])
    err = capfd.readouterr().err
    same(status, 1)
    violation = f"(templates disagree, 2 distinct SHAs: {pins.sha} {newer})"
    same(err.splitlines(), red(violation))


def test_unreleased_sha_is_red(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ancestor no tag names is red: a pin names a release."""
    untagged = pins.commit()
    pins.plant(STUB, template(REUSABLE, untagged))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB])
    err = capfd.readouterr().err
    same(status, 1)
    violation = (
        f"({untagged[:8]} names no released tag — pins must name a release,"
        " not any ancestor)"
    )
    same(err.splitlines(), red(violation))


def test_no_tags_skips_the_release_check_by_name(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clone with no tags says it skipped the released-tag check."""
    pins.git("tag", "-d", "v1.0.0")
    pins.plant(STUB, template(REUSABLE, pins.sha))
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB])
    out, err = capfd.readouterr()
    same(status, 0, err)
    expected = (
        "lint:template-pins: 1 pins at one ancestor SHA, scorecard calls no"
        " reusable, released as (no tags in this clone, released-tag check"
        " skipped)"
    )
    same(out.splitlines(), [expected])


def test_not_utf8_is_an_error(
    pins: Pins, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A template that is not UTF-8 is refused by name, exit 2."""
    pins.plant(STUB, b"jobs: \xff\n")
    pins.enter(monkeypatch)
    status = template_pins.main([CANON, STUB])
    err = capfd.readouterr().err
    same(status, template_pins.EXIT_ERROR)
    assert err.startswith(f"lint:template-pins: {STUB}: cannot be read as UTF-8:"), err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            (
                "belt template-pins: error: the following arguments are required: "
                "OWNER/REPO"
            ),
            id="nothing",
        ),
        pytest.param(
            ["/repo", STUB],
            "belt template-pins: error: argument OWNER/REPO: '/repo' is not OWNER/REPO",
            id='["/repo", STUB]',
        ),
        pytest.param(
            ["owner/", STUB],
            (
                "belt template-pins: error: argument OWNER/REPO: 'owner/' is not "
                "OWNER/REPO"
            ),
            id='["owner/", STUB]',
        ),
    ],
)
def test_no_canon_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A usage error: argparse's exit 2 and its error.

    No canon, or one missing its owner or repository.
    """
    with pytest.raises(SystemExit) as ended:
        template_pins.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt template-pins "), err
    assert err.splitlines()[-1] == error
