"""Table tests for audit:template-pins and belt/template_drift.py (#1911).

Each row plants workflow templates in a git tree of dated, tagged
commits and asserts the exit status and every line of the report: no
pin, two pins, a pin the clone lacks, a pin with no drift since it,
drift with the pin untagged, drift inside and past the post-release
window (from the next tag in version order, or from the pin's own when
it is the newest, tags that are no release never read), a list a
decorating config leaves bare, a negative age, a failed git call, a
template that is not UTF-8, two that are not (each named, one exit), a
call with no canon or no template, and the help. Two rows run the
task's own file: the skip when there are no templates, and a clean pin
end to end; the rest call the helper's `main` in this process, in the
planted tree, at a `now` of the row's, or on the clock where the row
says so.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import template_drift
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:template-pins"
TOUCHING = 2  # the planted commits that touch a workflow or the belt


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
CANON_DIR = BELT.parent
CANON = "monumental-archive/.github"
REUSABLE = f"{CANON}/.github/workflows/ci.yml"
STUB = "workflow-templates/ci.yml"
# The planted history's clock: commit n is dated T0 + n days.
T0 = 1_700_000_000
DAY = 86400
TAIL = [
    "  a repo standing up from the templates would not get these —",
    "  bump the template pins to current canon (see #110, #111).",
]


def template(*shas: str) -> str:
    """Write a template pinning the canon at some SHAs, beside a foreign pin.

    Returns:
        The template's text.

    """
    lines = [f"      - uses: {REUSABLE}@{sha} # v1.0.0\n" for sha in shas]
    foreign = "      - uses: actions/checkout@" + "a" * 40 + " # v5\n"
    return "jobs:\n  a:\n    steps:\n" + foreign + "".join(lines)


def window(pin_tag: str, age_hours: int, since: str) -> list[str]:
    """Build the post-release window report.

    Returns:
        Its lines.

    """
    return [
        (
            f"audit:template-pins: post-release window — pin at {pin_tag},"
            f" stale for {age_hours}h (since {since})"
        ),
        "  the lag is structural (#227); Renovate's chore(canon) bump",
        "  closes it. Red only past the 24h grace (#290, #310).",
    ]


class Planted:
    """Planted templates in a tree of dated commits."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Plant a tree whose first commit, day 0, touches mise/."""
        self.task_run = task_run
        self.make_env = env
        self.tree = tmp_path
        self.env = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_BELT_DIR=str(BELT),
            ORG_CANON_DIR=str(CANON_DIR),
            ORG_PYTHON=sys.executable,
        )
        self.day = 0
        self.git("init", "-q")
        self.pin = self.commit("mise/a.sh")
        (self.tree / "workflow-templates").mkdir()

    def git(self, *args: str, day: int = 0) -> str:
        """Run git in the planted tree, unsigned, its clock at a day.

        Returns:
            Its standard output.

        """
        unsigned = ("-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false")
        stamp = f"@{T0 + day * DAY} +0000"
        return subprocess.run(
            ["git", *unsigned, *args],
            cwd=self.tree,
            env=self.env | {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit(self, path: str, tag: str = "") -> str:
        """Commit a change to one file on the next day, tagged when asked.

        Returns:
            Its SHA.

        """
        target = self.tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as out:
            out.write(f"{self.day}\n")
        self.git("add", "--", path, day=self.day)
        self.git("commit", "-q", "-m", f"change {path} on day {self.day}", day=self.day)
        if tag:
            self.git("tag", tag, day=self.day)
        self.day += 1
        return self.git("rev-parse", "HEAD").strip()

    def plant(self, text: str | bytes) -> str:
        """Write the one template.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / STUB
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        self.git("add", "--", STUB)
        return STUB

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
        as_mise = self.task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )

    def log(self, since: str) -> list[str]:
        """List the commits since a SHA touching the workflows or the belt.

        Returns:
            Each as `git log --oneline` prints it, indented.

        """
        paths = template_drift.PATHS
        span = f"{since}..HEAD"
        out = self.git("log", "--no-decorate", "--oneline", span, "--", *paths)
        return [f"  {line}" for line in out.splitlines()]


@fixture
def planted(tmp_path: Path, env: support.Env, task_run: support.TaskRunner) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, task_run=task_run)


@pytest.mark.belt_child
def test_no_templates_is_skipped_by_name(planted: Planted) -> None:
    """No workflow-templates/: the task says it skipped."""
    shutil.rmtree(planted.tree / "workflow-templates")
    done = planted.task()
    assert done.returncode == 0, done.stderr
    skipped = ["audit:template-pins: no workflow-templates/, skipped"]
    assert done.stdout.splitlines() == skipped


@pytest.mark.belt_child
def test_clean_pin_through_the_task(planted: Planted) -> None:
    """The body hands the helper the canon and the templates; no drift is ok."""
    planted.commit("docs/a.md")
    planted.plant(template(planted.pin))
    done = planted.task()
    assert done.returncode == 0, done.stderr
    ok = (
        f"audit:template-pins: pin {planted.pin[:8]} carries all shipped"
        " workflow and belt changes"
    )
    assert done.stdout.splitlines() == [ok]


def test_clean_pin_is_ok(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No commit since the pin touching either path: the line, exit 0."""
    planted.commit("docs/a.md")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    ok = (
        f"audit:template-pins: pin {planted.pin[:8]} carries all shipped"
        " workflow and belt changes"
    )
    assert out.splitlines() == [ok]


def test_no_org_pin_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Templates that pin no canon SHA: skipped, by name."""
    rel = planted.plant(template())
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    out, err = capfd.readouterr()
    assert status == 0, err
    skipped = ["audit:template-pins: no org pins in templates, skipped"]
    assert out.splitlines() == skipped


def test_a_short_pin_is_no_pin(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pin that is not 40 hex is not read as one."""
    rel = planted.plant(template(planted.pin[:12]))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    out, err = capfd.readouterr()
    assert status == 0, err
    skipped = ["audit:template-pins: no org pins in templates, skipped"]
    assert out.splitlines() == skipped


def test_two_shas_are_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two distinct pinned SHAs: red, naming the lint that missed it."""
    other = planted.commit("mise/b.sh")
    rel = planted.plant(template(planted.pin, other, planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    expected = [
        (
            "audit:template-pins: templates pin more than one SHA"
            " (lint:template-pins should have failed)"
        )
    ]
    assert err.splitlines() == expected


def test_a_sha_not_in_the_clone_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pin the clone lacks: red, naming a shallow clone."""
    absent = "b" * 40
    rel = planted.plant(template(absent))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    expected = [
        (
            "audit:template-pins: pinned SHA bbbbbbbb not in local history"
            " (shallow clone?)"
        )
    ]
    assert err.splitlines() == expected


def test_drift_with_an_untagged_pin_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commits since an untagged pin touching either path: red, listed."""
    planted.commit("docs/a.md")
    planted.commit(".github/workflows/ci.yml")
    planted.commit("mise/b.sh")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin), *TAIL]
    assert len(planted.log(planted.pin)) == TOUCHING


def test_inside_the_window_from_the_next_tag(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drift within 24h of the next tag in VERSION order: reported, ok."""
    planted.git("tag", "v1.9.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.10.0")
    planted.commit("mise/c.sh", tag="v1.11.0")
    rel = planted.plant(template(planted.pin))
    now = T0 + DAY + 5 * 3600 + 59
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], now)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.9.0", 5, "v1.10.0")


def test_past_the_window_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drift a full day after the next tag: red, every commit listed."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0 + 2 * DAY)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin), *TAIL]


def test_the_clock_dates_the_window(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `now` handed: the clock, years past the planted tag, is red."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel])
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin), *TAIL]


def test_a_decorating_config_lists_the_commits_bare(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`log.decorate` set in the clone: the list still names no tag."""
    planted.git("config", "log.decorate", "short")
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0 + 2 * DAY)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_RED
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin), *TAIL]
    assert "tag: v1.1.0" not in err, err


def test_tags_that_are_not_releases_are_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mark on the pin and a later one: the window runs from the release."""
    planted.git("tag", "a-mark", planted.pin)
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="w-mark")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0 + 3 * 3600)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.0.0", 3, "v1.0.0")


def test_newest_tag_measures_from_its_own(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pin on the newest tag, with drift after it: the pin's own tag dates it."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0 + 3 * 3600)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.0.0", 3, "v1.0.0")


def test_a_negative_age_truncates_toward_zero(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tag dated after `now`: its hours truncate as bash's `/` does."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    rel = planted.plant(template(planted.pin))
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0 + DAY - 5400)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.0.0", -1, "v1.1.0")


def test_a_failed_git_call_is_an_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEAD unborn: the diff fails, and that is no empty drift."""
    rel = planted.plant(template(planted.pin))
    planted.git("checkout", "-q", "--orphan", "unborn")
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_ERROR
    assert err.startswith(
        f"audit:template-pins: git diff --name-only {planted.pin}..HEAD --"
        " .github/workflows/ mise/ failed (128):"
    ), err


def test_not_utf8_is_an_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A template that is not UTF-8 is refused by name, exit 2."""
    rel = planted.plant(b"jobs: \xff\n")
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, rel], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_ERROR
    assert err.startswith(f"audit:template-pins: {rel}: cannot be read as UTF-8:"), err


def test_every_unreadable_template_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two templates that are not UTF-8 are both refused, exit 2 once."""
    first = planted.plant(b"jobs: \xff\n")
    second = "workflow-templates/release.yml"
    (planted.tree / second).write_bytes(b"jobs: \xfe\n")
    planted.enter(monkeypatch)
    status = template_drift.main([CANON, first, second], T0)
    _out, err = capfd.readouterr()
    assert status == template_drift.EXIT_ERROR
    assert f"audit:template-pins: {first}: cannot be read as UTF-8:" in err, err
    assert f"audit:template-pins: {second}: cannot be read as UTF-8:" in err, err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            (
                "belt template-drift: error: the following arguments are required: "
                "OWNER/REPO, TEMPLATE"
            ),
            id="nothing",
        ),
        pytest.param(
            [CANON],
            (
                "belt template-drift: error: the following arguments are required: "
                "TEMPLATE"
            ),
            id="[CANON]",
        ),
        pytest.param(
            ["/repo", STUB],
            (
                "belt template-drift: error: argument OWNER/REPO: '/repo' is not "
                "OWNER/REPO"
            ),
            id='["/repo", STUB]',
        ),
        pytest.param(
            ["owner/", STUB],
            (
                "belt template-drift: error: argument OWNER/REPO: 'owner/' is not "
                "OWNER/REPO"
            ),
            id='["owner/", STUB]',
        ),
    ],
)
def test_a_bad_call_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No canon, half a canon, or no template: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        template_drift.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt template-drift "), err
    assert err.splitlines()[-1] == error


def test_the_help_says_the_command_and_its_arguments(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help: the description and each argument, by name."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        template_drift.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:7] == [
        "usage: belt template-drift [-h] OWNER/REPO TEMPLATE [TEMPLATE ...]",
        "",
        "Audit the templates' canon pin",
        "",
        "positional arguments:",
        "  OWNER/REPO",
        "  TEMPLATE",
    ]
