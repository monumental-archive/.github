"""Table tests for audit:template-pins, belt/template_drift.py (#1911, #2706).

Each row plants workflow templates in a git tree of dated, tagged
commits and asserts the exit status and every line of the report: no
pin, two pins, a pin the clone lacks, a clone with no release tag, a
pin the newest release does not outrun, a pin on the newest release with
unreleased commits after it (#2871), drift with the pin untagged, drift
inside and past the post-release window (from the next tag in version
order, tags that are no release never read), a list a decorating config
leaves bare, a negative age, a failed git call, a
template that is not UTF-8, two that are not (each named, one exit), a
call with no canon or no template, and the help. Two rows run the
task's own file: the skip when there are no templates, and a clean pin
end to end; the rest call the helper's `main` in this process, in the
planted tree, at a `now` of the row's, or on the clock where the row
says so.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, identity, launcher, template_drift
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:template-pins"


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

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant a tree whose first commit, day 0, touches mise/."""
        self.tree = tree
        self.env = env()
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

    def log(self, since: str, release: str) -> list[str]:
        """List the commits a release adds to a SHA in the workflows or the belt.

        Returns:
            Each as `git log --oneline` prints it, indented.

        """
        paths = template_drift.PATHS
        span = f"{since}..{release}"
        out = self.git("log", "--no-decorate", "--oneline", span, "--", *paths)
        return [f"  {line}" for line in out.splitlines()]


@pytest.fixture
def planted(
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Planted:
    """Give a row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The row's Planted.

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
    return Planted(tree, env)


def test_no_templates_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked workflow template: the task's skip line, 0 (#2706)."""
    assert planted.pin
    assert template_drift.main([], T0) == 0
    assert capfd.readouterr() == (
        "audit:template-pins: no workflow-templates/, skipped\n",
        "",
    )


def test_clean_pin_is_ok(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """The newest release touches neither path: the line, exit 0."""
    planted.commit("docs/a.md", tag="v1.0.0")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    ok = (
        f"audit:template-pins: pin {planted.pin[:8]} carries all shipped"
        " workflow and belt changes"
    )
    assert out.splitlines() == [ok]


def test_no_org_pin_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Templates that pin no canon SHA: skipped, by name."""
    planted.plant(template())
    status = template_drift.main([], T0)
    out, err = capfd.readouterr()
    assert status == 0, err
    skipped = ["audit:template-pins: no org pins in templates, skipped"]
    assert out.splitlines() == skipped


def test_a_short_pin_is_no_pin(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pin that is not 40 hex is not read as one."""
    planted.plant(template(planted.pin[:12]))
    status = template_drift.main([], T0)
    out, err = capfd.readouterr()
    assert status == 0, err
    skipped = ["audit:template-pins: no org pins in templates, skipped"]
    assert out.splitlines() == skipped


def test_two_shas_are_red(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """Two distinct pinned SHAs: red, naming the lint that missed it."""
    other = planted.commit("mise/b.sh")
    planted.plant(template(planted.pin, other, planted.pin))
    status = template_drift.main([], T0)
    _out, err = capfd.readouterr()
    assert status == 1
    expected = [
        (
            "audit:template-pins: templates pin more than one SHA"
            " (lint:template-pins should have failed)"
        )
    ]
    assert err.splitlines() == expected


def test_a_sha_not_in_the_clone_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pin the clone lacks: red, naming a shallow clone."""
    absent = "b" * 40
    planted.plant(template(absent))
    status = template_drift.main([], T0)
    _out, err = capfd.readouterr()
    assert status == 1
    expected = [
        (
            "audit:template-pins: pinned SHA bbbbbbbb not in local history"
            " (shallow clone?)"
        )
    ]
    assert err.splitlines() == expected


def test_a_clone_with_no_release_tag_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No release to judge against, a mark aside: red, never a clean pin."""
    planted.git("tag", "w-mark", planted.pin)
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0)
    _out, err = capfd.readouterr()
    assert status == 1
    expected = [
        "audit:template-pins: no release tag in local history (tags not fetched?)"
    ]
    assert err.splitlines() == expected


def test_drift_with_an_untagged_pin_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Commits since an untagged pin touching either path: red, listed."""
    planted.commit("docs/a.md")
    planted.commit(".github/workflows/ci.yml")
    planted.commit("mise/b.sh", tag="v1.0.0")
    planted.commit("mise/unreleased.sh")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0)
    _out, err = capfd.readouterr()
    assert status == 1
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    released = planted.log(planted.pin, "v1.0.0")
    assert err.splitlines() == [head, *released, *TAIL]
    assert len(released) == 2


def test_inside_the_window_from_the_next_tag(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Drift within 24h of the next tag in VERSION order: reported, ok."""
    planted.git("tag", "v1.9.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.10.0")
    planted.commit("mise/c.sh", tag="v1.11.0")
    planted.plant(template(planted.pin))
    now = T0 + DAY + 5 * 3600 + 59
    status = template_drift.main([], now)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.9.0", 5, "v1.10.0")


def test_past_the_window_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Drift a full day after the next tag: red, every commit listed."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0 + 2 * DAY)
    _out, err = capfd.readouterr()
    assert status == 1
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin, "v1.1.0"), *TAIL]


def test_the_clock_dates_the_window(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No `now` handed: the clock, years past the planted tag, is red."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    planted.plant(template(planted.pin))
    status = template_drift.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin, "v1.1.0"), *TAIL]


def test_a_decorating_config_lists_the_commits_bare(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`log.decorate` set in the clone: the list still names no tag."""
    planted.git("config", "log.decorate", "short")
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0 + 2 * DAY)
    _out, err = capfd.readouterr()
    assert status == 1
    head = f"audit:template-pins: pin {planted.pin[:8]} misses shipped canon changes:"
    assert err.splitlines() == [head, *planted.log(planted.pin, "v1.1.0"), *TAIL]
    assert "tag: v1.1.0" not in err, err


def test_tags_that_are_not_releases_are_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Marks on the pin, between and after: the window reads the releases."""
    planted.git("tag", "a-mark", planted.pin)
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v-mark")
    planted.commit("mise/c.sh", tag="v1.1.0")
    planted.commit("mise/d.sh", tag="w-mark")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0 + 2 * DAY + 3 * 3600)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.0.0", 3, "v1.1.0")


def test_unreleased_commits_are_not_drift(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pin on the newest release, long past the grace: ok (#2871)."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0 + 30 * DAY)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    ok = (
        f"audit:template-pins: pin {planted.pin[:8]} carries all shipped"
        " workflow and belt changes"
    )
    assert out.splitlines() == [ok]


def test_a_negative_age_truncates_toward_zero(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tag dated after `now`: its hours truncate as bash's `/` does."""
    planted.git("tag", "v1.0.0", planted.pin)
    planted.commit("mise/b.sh", tag="v1.1.0")
    planted.plant(template(planted.pin))
    status = template_drift.main([], T0 + DAY - 5400)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == window("v1.0.0", -1, "v1.1.0")


def test_a_failed_git_call_is_the_one_refusal(planted: Planted) -> None:
    """A git that exits non-zero: refused with its words, status 2 (#2706)."""
    assert planted.pin
    with pytest.raises(findings.RefusedError) as refused:
        template_drift.git("rev-parse", "--verify", "no-such-ref")
    assert str(refused.value) == (
        "git rev-parse --verify no-such-ref failed (128): fatal: Needed a single"
        " revision"
    )
    assert (refused.value.subject, refused.value.status) == ("", 2)


def test_a_failed_git_call_is_the_launchers_finding(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A release tag on no commit: the diff fails, and that is no empty drift."""
    planted.plant(template(planted.pin))
    planted.git("tag", "v1.0.0", f":{STUB}")
    assert launcher.ended(lambda: template_drift.main([], T0)) == 2
    err = capfd.readouterr().err
    assert err.startswith(
        f"audit:template-pins: git diff --name-only {planted.pin}..v1.0.0 --"
        " .github/workflows/ mise/ failed (129):"
    ), err


def test_not_utf8_is_the_one_refusal(planted: Planted) -> None:
    """A template that is not UTF-8: in a group, the file its subject, 2."""
    rel = planted.plant(b"jobs: \xff\n")
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError,
            match="^cannot be read as UTF-8: ",
            check=lambda refused: (refused.subject, refused.status) == (rel, 2),
        )
    ):
        template_drift.main([], T0)


def test_every_unreadable_template_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two templates that are not UTF-8 are both refused, exit 2 once."""
    first = planted.plant(b"jobs: \xff\n")
    second = "workflow-templates/release.yml"
    (planted.tree / second).write_bytes(b"jobs: \xfe\n")
    planted.git("add", "--", second)
    assert launcher.ended(lambda: template_drift.main([], T0)) == 2
    err = capfd.readouterr().err
    assert f"audit:template-pins: {first}: cannot be read as UTF-8:" in err, err
    assert f"audit:template-pins: {second}: cannot be read as UTF-8:" in err, err


def test_no_identity_is_the_launchers_finding(
    planted: Planted,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    planted.plant(template(planted.pin))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: template_drift.main([], T0)) == 1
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
        template_drift.main([STUB])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err.splitlines() == [
        "usage: belt template-drift [-h]",
        f"belt template-drift: error: unrecognized arguments: {STUB}",
    ]


def test_the_help_says_the_command(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help: the usage and the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        template_drift.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt template-drift [-h]",
        "",
        "Audit the templates' canon pin",
    ]
