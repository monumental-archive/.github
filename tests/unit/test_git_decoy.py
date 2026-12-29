"""Rows for the decoy the canon's `test` task runs under (#1463).

The rows drive the helper directly, one per kind of change a leak can
make, each asserting the MESSAGE as well as the status. The rows that
run the `test` task's own file over a planted tree are
tests/repo/test_git_decoy.py's.

Every git call in this file passes a scrubbed `env=`: the rows run under
the very hook they are about.
"""

from pathlib import Path

import pytest

from belt import git_decoy as gd
from belt import launcher, tracked
from tests.support import shared as support
from tests.support.git_decoy import made, snapshot, throwaway

# A status the child exits with, for the run to pass back.
CHILD_STATUS = 3

# The helper removes every GIT_*, identity included, so a planted commit
# brings its own; HOME is the scratch directory, so no machine config.
COMMIT = (
    "git -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit"
)


class Helper:
    """`run` names each kind of change a leak can make."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a decoy in a scratch directory."""
        self.make_env = env
        self.decoy = Path(str(tmp_path)) / "decoy"
        self.decoy.mkdir()
        gd.plant(self.decoy)
        self.work = Path(str(tmp_path)) / "work"
        self.work.mkdir()

    def leak_env(self) -> dict[str, str]:
        """Build the environment a root's test run gets under the decoy.

        Returns:
            The environment.

        """
        return {
            **self.make_env(),
            "HOME": str(self.work),
            "XDG_CONFIG_HOME": str(self.work),
        }

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Set the world the helper runs a script under the decoy in (#1697)."""
        for name, value in (self.leak_env()).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(self.work)

    def branch(self) -> str:
        """Name the branch the decoy was planted on, as this git names it.

        Returns:
            The branch's name.

        """
        head = (self.decoy / ".git" / "HEAD").read_text().strip()
        return head.removeprefix("ref: refs/heads/")


@pytest.fixture
def helper(tmp_path: Path, env: support.Env) -> Helper:
    """Give each row its own Helper.

    Returns:
        The row's Helper.

    """
    return Helper(tmp_path, env=env)


# The task the helper rows' findings are written under.
TASK = "test"
# The line every leak's finding ends with.
SCRUB_HINT = "every git call in a test passes a scrubbed env= (#857)"


def test_no_verb_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """A verb is required: argparse's exit 2, naming it."""
    with pytest.raises(SystemExit) as ended:
        gd.main([])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.endswith("error: the following arguments are required: verb\n"), err


def test_plant_makes_the_decoy_under_a_hooks_git(
    helper: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
) -> None:
    """`plant DIR` makes a repository there, whatever GIT_* it inherits.

    The task's first call runs under the hook it protects against:
    GIT_DIR and GIT_INDEX_FILE name the real repository, which must come
    out untouched.
    """
    real = throwaway(helper.work / "real", env=env)
    before = snapshot(real, env=env)
    fresh = helper.work / "fresh"
    fresh.mkdir()
    for name, value in (helper.leak_env()).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("GIT_DIR", str(real / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(real / ".git" / "index"))
    monkeypatch.chdir(helper.work)
    status = gd.main(["plant", str(fresh)])
    _out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert gd.git(fresh, "log", "--format=%s") == "decoy\n"
    assert snapshot(real, env=env) == before


def test_plant_where_git_cannot_is_gits_error(
    helper: Helper, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A DIR git cannot enter ends in git's own words; no traceback."""
    for name, value in (helper.leak_env()).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(helper.work)
    blocked = helper.work / "a-file"
    blocked.write_text("")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git init failed on the decoy"
            rf" \(exit {support.GIT_FATAL}\): fatal: .*\S$"
        ),
    ):
        gd.main(["plant", str(blocked)])


def test_no_git_to_start_is_refused(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One line naming git, and the shell's 127; no traceback."""
    helper.enter(monkeypatch)
    monkeypatch.setenv("PATH", str(helper.work))
    status = launcher.ended(lambda: gd.main(["plant", str(helper.work)]))
    assert (status, capfd.readouterr().err) == (
        127,
        f"{TASK}: git: No such file or directory\n",
    )


def test_run_with_no_command_is_a_usage_error(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`run DIR` and nothing to run is argparse's exit 2, by name."""
    helper.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        gd.main(["run", str(helper.decoy), "--"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.endswith(": error: run: no command after the decoy\n"), err


@pytest.mark.parametrize(
    ("script", "wanted"),
    [
        pytest.param(
            f"{COMMIT} -q --allow-empty -m leaked",
            [
                "new commit: leaked",
                "new or moved ref: refs/heads/{branch}",
                "lost ref: refs/heads/{branch}",
            ],
            id="commit",
        ),
        pytest.param(
            "git branch topic", ["new or moved ref: refs/heads/topic"], id="branch"
        ),
        pytest.param(
            "git checkout -q -b topic",
            [
                "HEAD moved: ref: refs/heads/{branch} -> ref: refs/heads/topic",
                "new or moved ref: refs/heads/topic",
            ],
            id="switch",
        ),
        pytest.param(
            "git branch -m renamed",
            [
                "HEAD moved: ref: refs/heads/{branch} -> ref: refs/heads/renamed",
                "new or moved ref: refs/heads/renamed",
                "lost ref: refs/heads/{branch}",
            ],
            id="rename",
        ),
        pytest.param(
            "echo x > a.txt && git add a.txt",
            ["staged: A\ta.txt", "status: AD a.txt"],
            id="stage",
        ),
        pytest.param(
            'mkdir "$GIT_DIR/../new" && echo x > "$GIT_DIR/../new/a.txt"',
            ["status: ?? new/a.txt"],
            id="untracked",
        ),
        pytest.param(
            "git update-index --index-version 4", ["index rewritten"], id="index"
        ),
        pytest.param("git config user.name leaked", ["config rewritten"], id="config"),
        pytest.param("git init -q --bare", ["config rewritten"], id="bare"),
        pytest.param(
            "git config core.worktree /nonexistent", ["config rewritten"], id="worktree"
        ),
        pytest.param(
            "git symbolic-ref HEAD refs/heads/topic",
            ["HEAD moved: ref: refs/heads/{branch} -> ref: refs/heads/topic"],
            id="unborn",
        ),
        pytest.param(
            "git update-ref -d HEAD", ["lost ref: refs/heads/{branch}"], id="deleted"
        ),
        pytest.param(
            "git update-ref \"refs/heads/$(printf 'a\\302\\240b')\" HEAD",
            ["new or moved ref: refs/heads/a\u00a0b"],
            id="a space that is not ASCII",
        ),
        pytest.param(
            "printf 'ref: refs/heads/a\\377\\302\\240\\n' > \"$GIT_DIR/HEAD\"",
            ["HEAD moved: ref: refs/heads/{branch} -> ref: refs/heads/a\\udcff\u00a0"],
            id="a branch that is not UTF-8",
        ),
    ],
)
def test_each_change_is_named(
    helper: Helper,
    script: str,
    wanted: list[str],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each kind of change reds with exactly what changed, and the fix."""
    helper.enter(monkeypatch)
    detail = [line.format(branch=helper.branch()) for line in wanted]
    status = gd.main(["run", str(helper.decoy), "--", "bash", "-c", script])
    err = capfd.readouterr().err
    assert (status, err.splitlines()) == (
        1,
        [
            f"{TASK}: {gd.MESSAGE}, running: bash -c {script}",
            *(f"  {line}" for line in [*detail, SCRUB_HINT]),
        ],
    )


@pytest.mark.parametrize(
    ("subject", "said"),
    [
        pytest.param("a\\015b", "a\\rb", id="a carriage return"),
        pytest.param("a\\014b", "a\fb", id="a form feed"),
        pytest.param("a\\377b", "a\\udcffb", id="a byte that is no text"),
    ],
)
def test_a_subject_is_one_line_whatever_it_holds(
    helper: Helper,
    subject: str,
    said: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A commit is named once: only a newline ends a line of git's."""
    helper.enter(monkeypatch)
    script = made(f"printf '{subject}'")
    status = gd.main(["run", str(helper.decoy), "--", "bash", "-c", script])
    err = capfd.readouterr().err
    assert status == 1
    assert [line for line in err.split("\n") if "new commit" in line] == [
        f"  new commit: {said}"
    ]


@pytest.mark.parametrize(
    ("script", "asked"),
    [
        pytest.param('echo "[core" > "$GIT_DIR/config"', "rev-list", id="config"),
        pytest.param('rm -rf "$GIT_DIR"', "rev-list", id="no repository"),
        pytest.param('echo x > "$GIT_INDEX_FILE"', "status", id="index"),
    ],
)
def test_a_decoy_git_cannot_read_is_one_finding(
    helper: Helper,
    script: str,
    asked: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A leak that breaks the decoy is red in git's words; no traceback."""
    helper.enter(monkeypatch)
    command = ["run", str(helper.decoy), "--", "bash", "-c", script]
    status = launcher.ended(lambda: gd.main(command))
    (line,) = capfd.readouterr().err.splitlines()
    assert status == 1
    assert line.startswith(
        f"{TASK}: git {asked} failed on the decoy (exit {support.GIT_FATAL}): fatal: "
    )


def test_the_decoy_is_read_whatever_git_inherits(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hook's own index is not the decoy's: what a leak staged is still named."""
    helper.enter(monkeypatch)
    monkeypatch.setenv("GIT_INDEX_FILE", str(helper.work / "index"))
    script = "echo x > a.txt && git add a.txt"
    status = gd.main(["run", str(helper.decoy), "--", "bash", "-c", script])
    err = capfd.readouterr().err
    assert (status, err.splitlines()[1:]) == (
        1,
        ["  staged: A\ta.txt", "  status: AD a.txt", f"  {SCRUB_HINT}"],
    )


def test_no_git_passes_the_status_through(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that leaves the decoy alone answers with its own status."""
    helper.enter(monkeypatch)
    status = gd.main(["run", str(helper.decoy), "--", "bash", "-c", "exit 0"])
    _out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    helper.enter(monkeypatch)
    status = gd.main([
        "run",
        str(helper.decoy),
        "--",
        "bash",
        "-c",
        f"exit {CHILD_STATUS}",
    ])
    err = capfd.readouterr().err
    assert status == CHILD_STATUS
    assert gd.MESSAGE not in err


def test_a_command_a_signal_ends_is_128_and_its_number(
    helper: Helper, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the shell reads it, and as every tool the belt starts is read."""
    helper.enter(monkeypatch)
    killed = ["bash", "-c", "kill -TERM $$"]
    assert gd.main(["run", str(helper.decoy), "--", *killed]) == 128 + 15


def test_a_command_that_cannot_be_started_is_refused(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One line naming it, and the shell's 127; no traceback."""
    helper.enter(monkeypatch)
    absent = str(helper.work / "no-such-command")
    status = launcher.ended(
        lambda: gd.main(["run", str(helper.decoy), "--", absent, "x"])
    )
    assert (status, capfd.readouterr().err) == (
        127,
        f"{TASK}: {absent}: No such file or directory\n",
    )


def test_the_child_sees_the_decoy_and_no_other_git(
    helper: Helper, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GIT_DIR and GIT_INDEX_FILE name the decoy; no other GIT_* is inherited."""
    script = (
        'test "$GIT_DIR" = "$D/.git" '
        '&& test "$GIT_INDEX_FILE" = "$D/.git/index" '
        '&& test -z "${GIT_WORK_TREE+set}" '
        '&& test -z "${GIT_PREFIX+set}" '
        '|| { echo "env: $(env | grep ^GIT_)" >&2; exit 9; }'
    )
    helper.enter(monkeypatch)
    monkeypatch.setenv("GIT_DIR", str(helper.work))
    monkeypatch.setenv("GIT_INDEX_FILE", str(helper.work / "index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(helper.work))
    monkeypatch.setenv("GIT_PREFIX", "sub/")
    status = gd.main([
        "run",
        str(helper.decoy),
        "--",
        "bash",
        "-c",
        script.replace("$D", str(helper.decoy.resolve())),
    ])
    err = capfd.readouterr().err
    assert (status, err) == (0, "")
