"""Planted rows for the decoy the canon's `test` task runs under (#1463).

The first rows run the `test` task's own body, decoded from the canon's
`mise.toml`, over a planted tree: the belt, and in `tests/` a passing
test and one that runs `git add` with whatever environment it was
given. The body runs with `GIT_DIR` at a throwaway repository, the
environment git hands a pre-push hook in a linked worktree (#857). The
throwaway stands in for the real repository: its index must come out
byte-identical, and the leak must be red by name.

The later rows drive the helper directly, one per kind of change a leak
can make, each asserting the MESSAGE as well as the status.

Every git call in this file passes a scrubbed `env=`: the rows run under
the very hook they are about.
"""

import os
import pathlib
import subprocess
import tempfile
from pathlib import Path

import pytest

from belt import git_decoy as gd
from belt.testing.typed_pytest import fixture
from tests import support

# A status the child exits with, for the run to pass back.
CHILD_STATUS = 3

_HERE = support.MISE

IDENTITY = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
# The helper removes every GIT_*, identity included, so a planted commit
# brings its own; HOME is the scratch directory, so no machine config.
COMMIT = (
    "git -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit"
)
PASSING = """\
def test_ok():
    pass
"""

# The planted fault: `git add` in a fresh directory, with the environment
# the test was handed. `env=` is the one thing a careful harness adds.
LEAKY = """\
import os
import pathlib
import subprocess

ENV = {ENV}


def test_stage_a_fixture(tmp_path):
    if ENV is not None:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=ENV, check=True)
    pathlib.Path(tmp_path, "leak.txt").write_text("x\\n")
    subprocess.run(["git", "add", "leak.txt"], cwd=tmp_path, env=ENV, check=True)
"""

# The careful harness's environment, planted as code into a module that
# cannot import support.py: what git needs and nothing of git's own.
SCRUB = '{"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}'


def throwaway(root: pathlib.Path, *, env: support.Env) -> pathlib.Path:
    """Make a repository standing in for the real one.

    Returns:
        Its path.

    """
    root.mkdir()
    environ = {**env(), **IDENTITY}
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "real"]):
        subprocess.run(["git", "-C", str(root), *args], env=environ, check=True)
    return root


def snapshot(repo: pathlib.Path, *, env: support.Env) -> tuple[bytes, str]:
    """Read what a leak would change in a repository.

    Returns:
        The index file's bytes and the refs.

    """
    refs = subprocess.run(
        ["git", "-C", str(repo), "for-each-ref"],
        env={**env(), **IDENTITY},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return (repo / ".git" / "index").read_bytes(), refs


class Task:
    """The `test` task's body, run over a planted tree."""

    def __init__(self, tmp_path: Path, *, belt: support.Belt, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.plant_belt = belt
        self.make_env = env
        self.tmp = tmp_path

    def plant(self, *, scrubbed: bool) -> tuple[pathlib.Path, pathlib.Path]:
        """Build a tree holding one test per root and the git-running one.

        Returns:
            The tree, and the throwaway repository GIT_DIR names.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        base = pathlib.Path(tmp)
        tree = base / "tree"
        # The runner and all it reads, as the tree's own: the whole belt,
        # and in `tests/`, the one root the body names, the planted tests.
        self.plant_belt(tree)
        (tree / "tests").mkdir()
        (tree / "tests" / "test_ok.py").write_text(PASSING)
        leaky = LEAKY.replace("{ENV}", SCRUB if scrubbed else "None")
        (tree / "tests" / "test_leaky.py").write_text(leaky)
        return tree, throwaway(base / "real", env=self.make_env)


@fixture
def task(tmp_path: Path, belt: support.Belt, env: support.Env) -> Task:
    """Give each row its own Task.

    Returns:
        The row's Task.

    """
    return Task(tmp_path, belt=belt, env=env)


def run_body(
    tree: pathlib.Path, real: pathlib.Path, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run the test task's file as a pre-push hook in a linked worktree would.

    Returns:
        The finished process.

    """
    return subprocess.run(
        ["bash", str(_HERE.parent / "mise-tasks" / "test")],
        cwd=tree,
        env={**env(), "GIT_DIR": str(real / ".git")},
        capture_output=True,
        text=True,
    )


@pytest.mark.belt_child
def test_a_leaking_test_is_red_and_never_reaches_the_repository(
    task: Task, env: support.Env
) -> None:
    """A bare `git add` reds the task by path, and the real index holds.

    The row that fails before #1463: the body exited 0 and the
    throwaway repository's index gained `leak.txt`.
    """
    tree, real = task.plant(scrubbed=False)
    before = snapshot(real, env=env)
    r = run_body(tree, real, env=env)
    assert snapshot(real, env=env) == before, "the leak reached the repository"
    assert r.returncode == 1, r.stderr
    assert gd.MESSAGE in r.stderr
    assert "staged: A\tleak.txt" in r.stderr


@pytest.mark.belt_child
def test_a_scrubbed_test_is_green(task: Task, env: support.Env) -> None:
    """The same tree, with the scrub its neighbours carry, passes."""
    tree, real = task.plant(scrubbed=True)
    before = snapshot(real, env=env)
    r = run_body(tree, real, env=env)
    assert r.returncode == 0, r.stderr
    assert gd.MESSAGE not in r.stderr
    assert snapshot(real, env=env) == before


class Helper:
    """`run` names each kind of change a leak can make."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a decoy in a scratch directory."""
        self.make_env = env
        self.decoy = pathlib.Path(str(tmp_path)) / "decoy"
        self.decoy.mkdir()
        gd.plant(self.decoy)
        self.work = pathlib.Path(str(tmp_path)) / "work"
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


@fixture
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


def test_help_names_each_verb(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the description, and what each verb does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        gd.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt git-decoy [-h] {plant,run} ...", said[0]
    assert "Run a test suite with git pointed at a decoy repository (#1463)." in said
    assert "plant make the decoy repository in DIR" in said
    assert "run run CMD with git aimed at the decoy" in said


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
    """A DIR git cannot enter ends the task in git's own failure."""
    for name, value in (helper.leak_env()).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(helper.work)
    blocked = helper.work / "a-file"
    blocked.write_text("")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        gd.main(["plant", str(blocked)])
    assert failed.value.returncode == support.GIT_FATAL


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
