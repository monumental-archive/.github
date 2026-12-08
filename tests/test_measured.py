"""Rows for `measured`, the belt command a test task runs through (#1667).

Each row calls `measured.main` in this process, in a planted tree, with
`os.execvpe` replaced by a recorder: the row reads the command and the
environment the command would have been run with. What exec itself
guarantees (the launched process is the command, its status and its
signal, and a call beside another in one run) is read from the
launcher run in a child, the one way a task starts it.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest

from belt import (
    coverage_js_runner,
    coverage_merge,
    coverage_owner,
    decoded,
    findings,
    gate_cache_key,
    launcher,
    measured,
    pytest_env,
    shard_runner,
)
from belt.testing.typed_pytest import fixture
from belt.tree import MISE, ROOT
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# A status the command exits with, for measured to pass back.
CHILD_STATUS = 7
# A pytest run makes this many calls; each asks for the environment.
CALLS = 2
# A shell's status for a command it cannot find.
NOT_FOUND = 127
# A shell's status for a command it finds and cannot run.
NOT_EXECUTABLE = 126

TASK = "test"
# The belt's Python running the belt: the one way a task starts it.
LAUNCHER = [sys.executable, "-I", str(support.CANON / "belt"), "measured"]
# The environment's interpreter the stand-in answers.
VENV = "/venv/bin/python"
# A test file in a repository that is not the canon, importing the
# belt's typed fixture and nothing else of the belt's (#2401).
TYPED_TESTS = """import pytest

from belt.testing.typed_pytest import fixture


@fixture
def word() -> str:
    return "a"


{mark}def test_the_fixture_is_typed(word: str) -> None:
    assert word == "a"
"""


def belt_arguments() -> list[str]:
    """Name the arguments every belt pytest run carries, here.

    Returns:
        `-c` the belt's config, `--rootdir` the working directory and
        `-o pythonpath=` the canon's tree.

    """
    return [
        *("-c", str(MISE / "pytest.toml")),
        *("--rootdir", str(Path.cwd())),
        *("-o", f"pythonpath={ROOT}"),
    ]


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the test task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class ExecdError(Exception):
    """The command `measured` would have become, and its environment."""

    def __init__(self, path: str, args: list[str], env: Mapping[str, str]) -> None:
        """Hold what exec was handed."""
        super().__init__(args)
        self.path = path
        self.argv = list(args)
        self.env = dict(env)


def recorded(path: str, args: list[str], env: Mapping[str, str]) -> NoReturn:
    """Stand in for `os.execvpe`: raise what it was handed.

    Raises:
        ExecdError: always.

    """
    raise ExecdError(path, args, env)


class Measured:
    """One planted tree per row, `measured` called in it."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold the row's scratch; exec is recorded, not done."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.tree = tmp_path / "tree"
        self.run_dir = tmp_path / "run"
        self.checked: list[str] = []
        monkeypatch.setattr(os, "execvpe", recorded)

    def plant(
        self, tracked: Mapping[str, str] | None = None, *, floor: bool = True
    ) -> Path:
        """Make the git tree, with or without a `.coverage-floor`, and go in.

        `tracked` names the files git tracks, and their text: `measured`
        asks git (#2013).

        Returns:
            The tree, resolved as git names it.

        """
        self.tree.mkdir()
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True)
        if floor:
            (self.tree / ".coverage-floor").write_text("python 50.0\n")
        for name, text in (tracked or {}).items():
            (self.tree / name).write_text(text)
        if tracked:
            subprocess.run(["git", "add", *tracked], cwd=self.tree, check=True)
        self.monkeypatch.chdir(self.tree)
        return self.tree.resolve()

    def in_run(self, run: Path | None = None) -> None:
        """Name the run's directory, as the belt's `[env]` does."""
        self.monkeypatch.setenv("ORG_COVERAGE_RUN", str(run or self.run_dir))

    def venv(self, refusal: str | None = None) -> None:
        """Stand in for the environment: its interpreter, or its refusal."""

        def python(label: str) -> str:
            self.checked.append(label)
            if refusal is None:
                return VENV
            raise findings.RefusedError(refusal)

        self.monkeypatch.setattr(pytest_env, "python", python)


def reached(argv: list[str]) -> ExecdError:
    """Call `measured`, which must reach exec.

    Returns:
        What exec was handed.

    """
    with pytest.raises(ExecdError) as caught:
        measured.main(argv)
    return caught.value


@fixture
def row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Measured:
    """Give each row its own tree.

    Returns:
        The row's Measured.

    """
    return Measured(tmp_path, monkeypatch)


# Without a floor, or outside a measured run, `measured` is exec alone.
def test_no_floor_leaves_the_environment_unchanged(
    row: Measured, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run directory but no floor: the command gets exactly what was passed."""
    row.plant(floor=False)
    row.in_run()
    monkeypatch.setenv("PYTHONPATH", "src")
    seen = reached(["true", "x"])
    assert (seen.path, seen.argv) == ("true", ["true", "x"])
    assert seen.env == os.environ
    assert not row.run_dir.exists()


def test_no_run_directory_leaves_the_environment_unchanged(row: Measured) -> None:
    """A floor but no run directory (outside mise): nothing is added."""
    row.plant()
    seen = reached(["true"])
    assert seen.env == os.environ


def test_outside_a_repository_the_command_runs_unchanged(row: Measured) -> None:
    """No git root to find a floor at: nothing is added."""
    row.tmp.joinpath("bare").mkdir()
    row.monkeypatch.chdir(row.tmp / "bare")
    row.monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(row.tmp))
    row.in_run()
    seen = reached(["true"])
    assert seen.env == os.environ


def test_no_command_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """`measured` with nothing to run says how it is used."""
    assert launcher.ended(lambda: measured.main([])) == support.USAGE
    assert capsys.readouterr().err == measured.USAGE
    assert measured.USAGE.startswith("measured: no command — usage: ")


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        measured.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = out.splitlines()
    assert said[:5] == [
        "usage: belt measured [-h] ...",
        "",
        "Run a repository's test command, measured where it runs (#1667).",
        "",
        "positional arguments:",
    ]
    assert said[5].split() == ["command", "the", "test", "command"]


def test_a_command_not_found_is_a_shells_127(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No such command on PATH: 127, as a shell's `exec`, with the reason."""
    assert launcher.ended(lambda: measured.main(["no-such-command"])) == NOT_FOUND
    assert capsys.readouterr().err == (
        "measured: no-such-command: No such file or directory\n"
    )


def test_a_command_on_path_that_cannot_run_is_a_shells_126(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Found on PATH without its exec bit: 126, as a shell's `exec`."""
    (tmp_path / "suite").write_text("#!/bin/sh\n")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert launcher.ended(lambda: measured.main(["suite"])) == NOT_EXECUTABLE
    assert capsys.readouterr().err == "measured: suite: Permission denied\n"


@pytest.mark.belt_child
def test_a_command_is_found_on_its_environments_path(row: Measured) -> None:
    """Run as its own: the program is the one the command's PATH names."""
    tree = row.plant(floor=False)
    bins = row.tmp / "bin"
    bins.mkdir()
    (bins / "suite").write_text("#!/bin/sh\necho the suite\n")
    (bins / "suite").chmod(0o755)
    done = launched(tree, ["suite"], PATH=f"{bins}{os.pathsep}{os.environ['PATH']}")
    assert (done.returncode, done.stdout) == (0, "the suite\n"), done.stderr


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (FileNotFoundError(2, "No such file or directory"), 127),
        (PermissionError(13, "Permission denied"), 126),
    ],
    ids=["missing", "not executable"],
)
def test_a_command_exec_refuses_is_a_shells_status(
    error: OSError,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exec refused: 127 or 126, as a shell's `exec`, with the reason."""

    def refused(*_args: object) -> NoReturn:
        raise error

    monkeypatch.setattr(os, "execvpe", refused)
    assert launcher.ended(lambda: measured.main(["/gone/command"])) == status
    assert capsys.readouterr().err == f"measured: /gone/command: {error.strerror}\n"


def launched(
    tree: Path, argv: list[str], **env: str
) -> subprocess.CompletedProcess[str]:
    """Run the launcher in a child, in `tree`.

    Returns:
        The finished process, text mode.

    """
    return subprocess.run(
        [*LAUNCHER, *argv],
        cwd=tree,
        env=support.environment(**env),
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.belt_child
def test_the_exit_status_is_the_commands(row: Measured) -> None:
    """Run as its own: the status comes back unchanged."""
    tree = row.plant(floor=False)
    done = launched(tree, ["sh", "-c", f"exit {CHILD_STATUS}"])
    assert done.returncode == CHILD_STATUS, done.stderr


@pytest.mark.belt_child
def test_a_signal_is_the_commands(row: Measured) -> None:
    """A command killed by a signal is reported killed by that signal."""
    tree = row.plant(floor=False)
    done = launched(tree, ["sh", "-c", "kill -TERM $$"])
    assert done.returncode == -signal.SIGTERM, done.stderr


@pytest.mark.belt_child
def test_the_launched_process_is_the_command(row: Measured) -> None:
    """Exec, not a child: the pid the command prints is the launcher's."""
    tree = row.plant(floor=False)
    call = subprocess.Popen(
        [*LAUNCHER, "sh", "-c", "echo $$"],
        cwd=tree,
        env=support.environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = call.communicate(timeout=60)
    assert (call.returncode, out) == (0, f"{call.pid}\n"), err


@pytest.mark.belt_child
def test_it_starts_from_an_sh_line(row: Measured) -> None:
    """Named from an `sh -c` line, as a task with `shell = "sh -c"` does."""
    tree = row.plant()
    line = (
        " ".join(f"'{word}'" for word in LAUNCHER)
        + " sh -c 'printf %s \"$PYTHONPATH\"'"
    )
    done = subprocess.run(
        ["sh", "-c", line],
        cwd=tree,
        env=support.environment(ORG_COVERAGE_RUN=str(row.run_dir), PYTHONPATH="src"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (done.returncode, done.stdout) == (0, "src"), done.stderr


# A shard first (#2160): the runner is handed its share.
def test_a_shard_hands_the_runner_its_share(row: Measured) -> None:
    """ORG_SHARD other than 1/1: the command and environment are the share's."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "2/3")
    shares: list[tuple[list[str], int, int]] = []

    def share(command: list[str], k: int, n: int) -> shard_runner.Handed:
        shares.append((list(command), k, n))
        return shard_runner.Handed(
            ["vitest", "run", "--shard=2/3"], {"ORG_SHARD_SHARE": "share.json"}
        )

    row.monkeypatch.setattr(shard_runner, "share", share)
    seen = reached(["vitest", "run"])
    assert shares == [(["vitest", "run"], 2, 3)]
    assert seen.argv == ["vitest", "run", "--shard=2/3"]
    assert seen.env.pop("ORG_SHARD_SHARE") == "share.json"
    assert seen.env == os.environ


def test_a_sharded_pytest_run_is_listed_on_the_environment(row: Measured) -> None:
    """The shard is handed the environment's pytest; the belt's arguments follow."""
    row.plant(floor=False)
    row.venv()
    row.monkeypatch.setenv("ORG_SHARD", "2/3")
    shares: list[list[str]] = []

    def share(command: list[str], _k: int, _n: int) -> shard_runner.Handed:
        shares.append(list(command))
        return shard_runner.Handed([*command[:3], "tests/test_b.py"])

    row.monkeypatch.setattr(shard_runner, "share", share)
    seen = reached(["pytest", "-q", "tests"])
    assert shares == [[VENV, "-m", "pytest", "-q", "tests"]]
    assert seen.argv == [VENV, "-m", "pytest", "tests/test_b.py", *belt_arguments()]


def test_a_share_that_cannot_be_listed_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """The runner's listing failed: red by name, nothing exec'd."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "1/2")

    def share(_command: list[str], _k: int, _n: int) -> shard_runner.Handed:
        msg = "`vitest list` failed (exit 1), so the share cannot be listed"
        raise shard_runner.NoAdapterError(msg)

    row.monkeypatch.setattr(shard_runner, "share", share)
    assert launcher.ended(lambda: measured.main(["vitest", "run"])) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: `vitest list` failed (exit 1), so the share cannot be listed\n"
    )


def test_the_whole_run_is_no_share(row: Measured) -> None:
    """ORG_SHARD=1/1 is the whole suite: the command goes as given."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "1/1")
    assert reached(["vitest", "run"]).argv == ["vitest", "run"]


# python: a pytest run runs under coverage (#2177).
def rewritten(run: Path, *rest: str) -> list[str]:
    """Name the argv a pytest run is exec'd as, under coverage.

    Returns:
        The venv's interpreter running coverage over pytest and `rest`.

    """
    rc = f"--rcfile={run / 'coverage.rc'}"
    return [VENV, "-m", "coverage", "run", rc, "-m", "pytest", *rest, *belt_arguments()]


@pytest.mark.parametrize(
    "argv",
    [
        ["pytest", "-q", "tests"],
        ["/venv/bin/pytest", "-q", "tests"],
        ["python3", "-m", "pytest", "-q", "tests"],
        ["python", "-m", "pytest", "-q", "tests"],
        ["/usr/bin/python3.13", "-m", "pytest", "-q", "tests"],
    ],
    ids=["pytest", "a path to pytest", "python3 -m", "python -m", "python3.N -m"],
)
def test_a_pytest_run_runs_under_coverage(row: Measured, argv: list[str]) -> None:
    """`pytest …` or `<python> -m pytest …`: the environment's coverage runs it."""
    row.plant()
    row.in_run()
    row.venv()
    seen = reached(argv)
    assert seen.argv == rewritten(row.run_dir, "-q", "tests")
    assert row.checked == ["measured"]


@pytest.mark.parametrize(
    "argv",
    [
        ["pytest", "-q", "tests"],
        ["/usr/bin/python3.13", "-m", "pytest", "-q", "tests"],
    ],
    ids=["pytest", "python3.N -m"],
)
def test_a_pytest_run_with_no_floor_runs_on_the_environment(
    row: Measured, argv: list[str]
) -> None:
    """No floor: no coverage; the environment's pytest, the belt's arguments last."""
    row.plant(floor=False)
    row.in_run()
    row.venv()
    seen = reached(argv)
    assert seen.argv == [VENV, "-m", "pytest", "-q", "tests", *belt_arguments()]
    assert row.checked == ["measured"]


def test_a_command_naming_its_own_config_is_given_the_belts_last(
    row: Measured,
) -> None:
    """A `-c` of the command's stays, read neither nor refused: the belt's is last."""
    row.plant(floor=False)
    row.venv()
    own = ["-c", "own.toml", "--rootdir", ".", "tests"]
    argv = ["python3", "-m", "pytest", *own]
    assert reached(argv).argv == [VENV, "-m", "pytest", *own, *belt_arguments()]


@pytest.mark.belt_child
@pytest.mark.parametrize(
    ("mark", "status", "said"),
    [
        ("", 0, "1 passed"),
        (
            "@pytest.mark.unregistered\n",
            support.USAGE,
            "'unregistered' not found in `markers` configuration option",
        ),
    ],
    ids=["green", "an unregistered marker"],
)
def test_a_repository_that_is_not_the_canon_imports_the_typed_fixture(
    row: Measured, mark: str, status: int, said: str
) -> None:
    """The real pytest, no `-c` named: the fixture imports, the belt's config reads.

    The belt's `pytest.toml` registers no marker and is strict, so an
    unregistered one is pytest's usage error (exit 2): the config read
    is the belt's.
    """
    tree = row.plant(floor=False)
    (tree / "tests").mkdir()
    (tree / "tests" / "test_typed.py").write_text(TYPED_TESTS.format(mark=mark))
    done = launched(tree, ["pytest", "tests"])
    assert done.returncode == status, done.stdout + done.stderr
    assert said in done.stdout


@pytest.mark.parametrize(
    "argv",
    [
        ["sh", "-c", "pytest"],
        ["python3", "-m", "pip", "install"],
        ["python3", "-c", "pytest"],
        ["pythonista", "-m", "pytest"],
    ],
    ids=["sh", "another module", "no -m", "not a python"],
)
def test_any_other_command_measures_no_python(row: Measured, argv: list[str]) -> None:
    """Exec'd as it is, the environment never asked, no rc file written."""
    row.plant()
    row.in_run()
    row.venv()
    assert reached(argv).argv == argv
    assert row.checked == []
    assert not (row.run_dir / "coverage.rc").exists()


def test_the_rc_file_names_the_run_and_the_root(row: Measured) -> None:
    """The run's rc file, whole: its data file in the run, the tree as source."""
    tree = row.plant()
    row.in_run()
    row.venv()
    reached(["pytest"])
    rc = (row.run_dir / "coverage.rc").read_text()
    assert rc == measured.RC.format(root=tree, run=row.run_dir)
    assert f"source = {tree}\n" in rc
    assert f"data_file = {row.run_dir / 'python'}/.coverage\n" in rc
    assert "branch = true\n" in rc
    assert "omit =\n    */test_*.py\n    */prop_*.py\n" in rc
    assert (row.run_dir / "python").is_dir()
    assert [
        p.name for p in row.run_dir.iterdir() if p.name.startswith("coverage.rc")
    ] == ["coverage.rc"]


def test_the_rc_file_is_written_once_per_run(row: Measured) -> None:
    """A second call in the run reads the first one's file, never rewrites it."""
    row.plant()
    row.in_run()
    row.venv()
    reached(["pytest"])
    rc = row.run_dir / "coverage.rc"
    rc.write_text(rc.read_text() + "# the first call's\n")
    reached(["pytest"])
    assert rc.read_text().endswith("# the first call's\n")
    assert len(row.checked) == CALLS


def test_a_call_beside_the_first_writes_the_rc_file_too(row: Measured) -> None:
    """The run's python directory made, the rc file not yet: written whole."""
    tree = row.plant()
    row.in_run()
    row.venv()
    (row.run_dir / "python").mkdir(parents=True)
    reached(["pytest"])
    rc = (row.run_dir / "coverage.rc").read_text()
    assert rc == measured.RC.format(root=tree, run=row.run_dir)


def test_a_run_directory_is_made_with_its_parents(row: Measured) -> None:
    """A run named under a directory not yet made: both are made."""
    row.plant()
    run = row.tmp / "runs" / "run"
    row.in_run(run)
    row.venv()
    assert reached(["pytest"]).argv == rewritten(run)
    assert (run / "python").is_dir()


def test_a_refused_venv_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """The environment is refused: 1 with its words, and no suite."""
    row.plant()
    row.in_run()
    refused = "the pytest environment cannot be built from its lock:"
    row.venv(refused)
    assert launcher.ended(lambda: measured.main(["pytest"])) == 1
    assert capsys.readouterr() == ("", f"test: {refused}\n")


def test_a_refused_environment_with_no_floor_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """No floor, the environment refused: 1 with its words, and no suite."""
    row.plant(floor=False)
    refused = "uv missing"
    row.venv(refused)
    assert launcher.ended(lambda: measured.main(["pytest"])) == 1
    assert capsys.readouterr() == ("", f"test: {refused}\n")


# plpgsql: the reports land in the run's directory (#2163).
def test_a_task_plpgsql_report_is_kept(row: Measured) -> None:
    """An ORG_PLPGSQL_COVERAGE the task set is not replaced."""
    row.plant()
    row.in_run()
    row.monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", "/own/reports")
    assert reached(["true"]).env["ORG_PLPGSQL_COVERAGE"] == "/own/reports"


@pytest.mark.parametrize("given", [None, ""], ids=["unset", "empty"])
def test_the_plpgsql_reports_land_in_the_run_directory(
    row: Measured, given: str | None
) -> None:
    """Unset or empty in the task, the reports directory is the run's."""
    row.plant()
    row.in_run()
    if given is not None:
        row.monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", given)
    seen = reached(["true"])
    assert str(row.run_dir / "plpgsql-coverage") == seen.env["ORG_PLPGSQL_COVERAGE"]
    # Created by the teardown's collect, never by measured: a run that
    # collected nothing leaves no directory to read.
    assert not (row.run_dir / "plpgsql-coverage").exists()


def dead_pid() -> int:
    """Start a process and wait for it to end.

    Returns:
        A pid no process holds any more.

    """
    done = subprocess.run(
        ["sh", "-c", "echo $$"], capture_output=True, text=True, check=True
    )
    return int(done.stdout)


# The first call in a run removes run directories whose mise is gone.
def test_a_dead_run_is_removed_and_a_live_one_kept(row: Measured) -> None:
    """A sibling for a dead pid goes; one for a live pid stays."""
    row.plant()
    dead = row.tmp / f"org-coverage-{dead_pid()}"
    live = row.tmp / f"org-coverage-{os.getpid()}"
    for old in (dead, live):
        (old / "python").mkdir(parents=True)
    this = row.tmp / f"org-coverage-{dead_pid()}"
    row.in_run(this)
    reached(["true"])
    assert not dead.exists(), "a dead run's directory was left"
    assert live.exists(), "a live run's directory was removed"
    assert this.is_dir(), "this run's directory was not made"


def test_a_later_call_in_the_run_sweeps_nothing(row: Measured) -> None:
    """The run's directory exists: no earlier run is touched."""
    row.plant()
    dead = row.tmp / f"org-coverage-{dead_pid()}"
    dead.mkdir()
    this = row.tmp / f"org-coverage-{dead_pid()}"
    this.mkdir()
    row.in_run(this)
    reached(["true"])
    assert dead.exists()


# go: the cover flags join the command's GOFLAGS (#1651).
def go_cover() -> str:
    """Name the flags measured appends, the program's words quoted.

    Returns:
        The flags.

    """
    program = f"\"-exec='{sys.executable}' -I '{measured.BELT}' go-test-exec\""
    return f"-cover -coverpkg=./... -covermode=atomic {program}"


GO_TREE = {"go.mod": "module example.com/x\n"}
GO_REFUSAL = (
    "which would measure Go a second way or replace the measurement's own"
    " (#1651)\n"
    "  drop it: the go leg measures every go test with -cover"
    " -coverpkg=./... -covermode=atomic into the run\n"
)


@pytest.mark.parametrize(
    ("given", "want"),
    [("-trimpath", "-trimpath "), ("", ""), (None, "")],
    ids=["the task's own", "empty", "unset"],
)
def test_the_tasks_own_goflags_are_kept_in_front(
    row: Measured, given: str | None, want: str
) -> None:
    """The task's -trimpath stays; the cover flags and the program follow."""
    row.plant(GO_TREE)
    row.in_run()
    if given is not None:
        row.monkeypatch.setenv("GOFLAGS", given)
    seen = reached(["go", "test", "./..."])
    assert want + go_cover() == seen.env["GOFLAGS"]
    assert str(row.run_dir / "go") == seen.env["GOCOVERDIR"]
    assert (row.run_dir / "go").is_dir()


def test_two_go_calls_in_one_run_share_its_directory(row: Measured) -> None:
    """The second `go test` of a run writes its counters beside the first's."""
    row.plant(GO_TREE)
    row.in_run()
    reached(["go", "test", "./..."])
    seen = reached(["go", "test", "./..."])
    assert str(row.run_dir / "go") == seen.env["GOCOVERDIR"]


def test_a_go_tree_is_read_from_the_root(row: Measured) -> None:
    """Called from a subdirectory, go.mod is the root's."""
    tree = row.plant(GO_TREE)
    (tree / "cmd").mkdir()
    row.monkeypatch.chdir(tree / "cmd")
    row.in_run()
    assert reached(["go", "test", "./..."]).env["GOFLAGS"] == go_cover()


def test_no_go_mod_leaves_goflags_alone(row: Measured) -> None:
    """A tree that is not Go is handed no Go flag."""
    row.plant()
    row.in_run()
    row.monkeypatch.setenv("GOFLAGS", "-x")
    seen = reached(["true"])
    assert seen.env["GOFLAGS"] == "-x"
    assert "GOCOVERDIR" not in seen.env


def test_an_untracked_go_mod_is_no_go_tree(row: Measured) -> None:
    """go.mod on disk that git does not track is no answer (#2013)."""
    tree = row.plant()
    (tree / "go.mod").write_text("module example.com/x\n")
    row.in_run()
    assert "GOCOVERDIR" not in reached(["true"]).env


@pytest.mark.parametrize(
    ("argv", "given", "named"),
    [
        (
            ["go", "test", "./...", "-coverprofile=x.out"],
            {},
            "-coverprofile=x.out on its go test",
        ),
        (["sh", "-c", "go test --cover ./..."], {}, "--cover on its go test"),
        (
            ["sh", "-c", "go vet ./... && /usr/local/go/bin/go test -exec=x ./..."],
            {},
            "-exec=x on its go test",
        ),
        (["go", "test", "-coverpkg", "./..."], {}, "-coverpkg on its go test"),
        (
            ["go", "test", "./..."],
            {"GOFLAGS": "-covermode=set"},
            "-covermode=set is in GOFLAGS",
        ),
        (
            ["go", "test", "./..."],
            {"GOCOVERDIR": "/elsewhere"},
            "the environment's GOCOVERDIR is set (GOCOVERDIR=/elsewhere)",
        ),
    ],
)
def test_a_measuring_flag_of_the_tasks_own_is_refused(
    row: Measured,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    given: dict[str, str],
    named: str,
) -> None:
    """On its `go test`, in either spelling, or already in GOFLAGS."""
    row.plant(GO_TREE)
    row.in_run()
    for name, value in given.items():
        row.monkeypatch.setenv(name, value)
    assert launcher.ended(lambda: measured.main(argv)) == 1
    assert capsys.readouterr().err == f"{TASK}: {named}, {GO_REFUSAL}"
    assert not (row.run_dir / "go").exists()


@pytest.mark.parametrize(
    "line",
    [
        "find . -name go.mod -exec true \\; ; printf ok",
        "printf ok; exit 0; go test ./... -args -cover",
        "go test ./...; printf -cover",
        "go test ./... | tee -cover",
        "test -cover",
        "go build -cover && true",
    ],
)
def test_words_outside_a_go_test_are_not_go_flags(row: Measured, line: str) -> None:
    """`find -exec`, an `-args` tail, a later command: the command's, not go's."""
    row.plant(GO_TREE)
    row.in_run()
    assert reached(["sh", "-c", line]).argv == ["sh", "-c", line]


def test_a_command_that_is_test_is_no_go_test(row: Measured) -> None:
    """The shell's `test` as the command's first word: no go started it."""
    row.plant(GO_TREE)
    row.in_run()
    assert reached(["test", "-cover"]).argv == ["test", "-cover"]


@pytest.mark.parametrize("belt", ["/it's/belt", '/say "belt"'])
def test_a_quote_in_the_program_is_refused(
    row: Measured, capsys: pytest.CaptureFixture[str], belt: str
) -> None:
    """GOFLAGS carries the program's words quoted, so not a quote in one."""
    row.plant(GO_TREE)
    row.in_run()
    row.monkeypatch.setattr(measured, "BELT", Path(belt))
    assert launcher.ended(lambda: measured.main(["go", "test"])) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: '{belt}' holds a quote, which GOFLAGS cannot carry\n"
    )


# A stand-in cargo, enough to follow the Rust mechanism (#1653): it logs
# each call with the CARGO_TARGET_DIR it was started with, answers `cargo
# metadata` with the planted tree's target directory, and `llvm-cov
# show-env` as cargo-llvm-cov 0.9.1 does: the profile path is under the
# CARGO_TARGET_DIR it is given, or under `target/` without one (probed on
# release-lab). STUB_NO_TARGET answers a metadata with an empty target
# directory; STUB_CLEAN_SECONDS makes `llvm-cov clean` take that long and
# log its end.
CARGO = """#!/usr/bin/env bash
echo "$* | CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-}" >> "${STUB_LOG}"
case "$1 ${2:-}" in
  "metadata --no-deps")
    if [[ -n ${STUB_NO_TARGET:-} ]]; then
      echo '{"packages": [], "target_directory": ""}'
    else
      printf '{"target_directory": "%s/target"}\\n' "${PWD}"
    fi
    ;;
  "llvm-cov show-env")
    dir=${CARGO_TARGET_DIR:-${PWD}/target}
    echo "export LLVM_PROFILE_FILE='${dir}/tree-%p-%8m.profraw'"
    echo "export RUSTC_WRAPPER=/stub/cargo-llvm-cov"
    echo "export CARGO_LLVM_COV_TARGET_DIR=${dir}"
    ;;
  "llvm-cov clean")
    # cargo refuses an untagged directory; cargo-llvm-cov says so as a
    # warning and exits 0 (#2070).
    if [[ -n ${STUB_REFUSE_UNTAGGED:-} && ! -f ${CARGO_TARGET_DIR}/CACHEDIR.TAG ]]; then
      echo "warning: process didn't exit successfully:" \\
        "\\`cargo clean\\` (exit status: 101)" >&2
    fi
    if [[ -n ${STUB_CLEAN_SECONDS:-} ]]; then
      sleep "${STUB_CLEAN_SECONDS}"
      echo "clean ended" >> "${STUB_LOG}"
    fi
    ;;
  *) ;;
esac
"""
# The directory digest of the stand-in `rustc` the rows run beside
# (#1877), under the `stable` toolchain they set.
STABLE = gate_cache_key.directory_digest(support.rustc_verbose("stable"))

# What a row expects when the stand-in cargo was never called.
NO_CALLS: list[str] = []
RUST_REFUSAL = (
    "which would measure Rust a second way or replace the measurement's own"
    " (#1653)\n"
    "  drop it: the rust leg measures every cargo the test command starts,"
    " instrumented into a target directory of its own\n"
)


class Rust:
    """A floored Rust tree beside a stand-in cargo and rustc (#1653)."""

    def __init__(self, row: Measured, rustc: support.Rustc) -> None:
        """Plant the tree and the stubs, the stubs first on PATH."""
        self.row = row
        self.tree = row.plant({"Cargo.toml": "[workspace]\n"})
        stubs = row.tmp / "stubs"
        stubs.mkdir()
        (stubs / "cargo").write_text(CARGO)
        (stubs / "cargo").chmod(0o755)
        rustc(stubs)
        self.stubs = stubs
        self.log = row.tmp / "cargo.log"
        self.target = self.tree / "target" / f"llvm-cov-target-{STABLE}"
        row.monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
        row.monkeypatch.setenv("STUB_LOG", str(self.log))
        row.monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")

    def calls(self) -> list[str]:
        """Read cargo's log of calls.

        Returns:
            One line per call, empty when cargo was never called.

        """
        return self.log.read_text().splitlines() if self.log.exists() else []

    def call(self, argv: list[str], run: str = "run") -> ExecdError:
        """Call `measured` in the run named `run`.

        Returns:
            What exec was handed.

        """
        self.row.in_run(self.row.tmp / run)
        return reached(argv)

    def refused(self, argv: list[str], run: str = "run") -> int:
        """Call `measured` in the run named `run`, expecting no exec.

        Returns:
            Its status.

        """
        self.row.in_run(self.row.tmp / run)
        return launcher.ended(lambda: measured.main(argv))


@fixture
def rust(row: Measured, rustc: support.Rustc) -> Rust:
    """Give each Rust row its tree and stubs.

    Returns:
        The row's Rust.

    """
    return Rust(row, rustc)


def test_the_target_directory_is_set_before_show_env_is_asked(rust: Rust) -> None:
    """`<target>/llvm-cov-target-<digest>`, set, then show-env under it."""
    seen = rust.call(["true"]).env
    target = str(rust.target)
    assert target == seen["CARGO_TARGET_DIR"]
    assert f"{target}/tree-%p-%8m.profraw" == seen["LLVM_PROFILE_FILE"]
    assert seen["RUSTC_WRAPPER"] == "/stub/cargo-llvm-cov"
    assert f"llvm-cov show-env --sh | CARGO_TARGET_DIR={target}" in rust.calls()


def test_old_profiles_are_cleaned_once_per_run(rust: Rust) -> None:
    """Two calls in one run clean once; the next run cleans again.

    The first run has ended before the next starts: its directory is
    gone, so its claim on the build directory has lapsed (#2062).
    """
    for run_name in ("run", "run", "next"):
        if run_name == "next":
            shutil.rmtree(rust.row.tmp / "run")
        rust.call(["true"], run_name)
    cleaned = [c for c in rust.calls() if c.startswith("llvm-cov clean")]
    twice: list[str] = [
        f"llvm-cov clean --workspace | CARGO_TARGET_DIR={rust.target}"
    ] * 2
    assert twice == cleaned


def test_the_build_directory_is_claimed_for_this_run(rust: Rust) -> None:
    """The claim names the run that measures into the directory (#2062)."""
    rust.call(["true"])
    owner = rust.target / ".org-coverage-owner"
    assert owner.read_text() == f"{rust.row.tmp / 'run'}\n"


def test_a_rust_tree_is_read_from_the_root(rust: Rust) -> None:
    """Called from a subdirectory, Cargo.toml is the root's."""
    (rust.tree / "crate").mkdir()
    rust.row.monkeypatch.chdir(rust.tree / "crate")
    assert "CARGO_TARGET_DIR" in rust.call(["true"]).env


def test_a_directory_another_live_run_holds_is_refused(
    rust: Rust, capsys: pytest.CaptureFixture[str]
) -> None:
    """The planted row (#2062): another live run's claim ends the call."""
    rust.call(["true"])
    other = rust.row.tmp.resolve() / f"org-coverage-{os.getpid()}"
    other.mkdir()
    (rust.target / ".org-coverage-owner").write_text(f"{other}\n")
    rust.log.unlink()
    capsys.readouterr()
    assert rust.refused(["cargo", "test"], "next") == 1
    assert capsys.readouterr().err == (
        f"{TASK}: {rust.target} is being measured by another run ({other});"
        " wait for it to finish\n"
    )
    started = [c for c in rust.calls() if c.startswith(("llvm-cov clean", "test"))]
    assert started == NO_CALLS
    assert f"{other}\n" == (rust.target / ".org-coverage-owner").read_text()


def test_the_build_directory_is_tagged_before_its_clean(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The planted row (#2070): cargo cleans only a tagged directory."""
    monkeypatch.setenv("STUB_REFUSE_UNTAGGED", "1")
    rust.call(["cargo", "test"])
    assert (rust.target / "CACHEDIR.TAG").is_file()


def test_a_refused_clean_ends_the_call(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A clean cargo refused is red by name, and nothing is exec'd.

    Cargo is a child, so its words are read from the descriptor.
    """
    monkeypatch.setenv("STUB_REFUSE_UNTAGGED", "1")
    stub = rust.stubs / "cargo"
    stub.write_text(
        stub.read_text().replace("! -f ${CARGO_TARGET_DIR}", "-n x || ! -f x")
    )
    assert rust.refused(["cargo", "test"]) == 1
    err = capfd.readouterr().err
    assert f"the workspace clean of {rust.target} did not happen" in err
    assert not (rust.row.tmp / "run" / "rust").exists()


def test_the_clean_runs_in_this_process(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clean is coverage_owner's, called here with the target (#2191)."""
    seen: list[tuple[Path, str]] = []

    def clean(target: Path, env: Mapping[str, str]) -> int:
        seen.append((target, env["CARGO_TARGET_DIR"]))
        return 0

    monkeypatch.setattr(coverage_owner, "clean", clean)
    rust.call(["cargo", "test"])
    assert seen == [(rust.target, str(rust.target))]
    assert not [c for c in rust.calls() if c.startswith("llvm-cov clean")]
    assert (rust.row.tmp / "run" / "rust").is_dir()


@pytest.mark.belt_child
def test_a_call_beside_the_first_waits_for_its_clean(rust: Rust) -> None:
    """Two calls in one run, side by side: both build after the clean (#2061).

    Two processes, as two test commands of one run are: the launcher in
    each, the second waiting on the first one's lock.
    """
    environ = support.environment(
        ORG_COVERAGE_RUN=str(rust.row.tmp / "run"),
        PATH=os.environ["PATH"],
        STUB_LOG=str(rust.log),
        STUB_CLEAN_SECONDS="1",
        RUSTUP_TOOLCHAIN="stable",
    )
    calls = [
        subprocess.Popen(
            [*LAUNCHER, "sh", "-c", f"cargo test --{name}"],
            cwd=rust.tree,
            env=environ,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        for name in ("first", "second")
    ]
    for call in calls:
        _, err = call.communicate(timeout=60)
        assert call.wait() == 0, err
    lines = [ln.split(" | ")[0] for ln in rust.calls()]
    cleans = [ln for ln in lines if ln.startswith("llvm-cov clean")]
    assert len(cleans) == 1, lines
    ended = lines.index("clean ended")
    for name in ("first", "second"):
        assert lines.index(f"test --{name}") > ended, lines


def test_two_compilers_measure_into_two_directories(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two `rustc` differing only in `release:`: two directories (#1877)."""
    seen = []
    for release in ("1.97.1", "1.100.0"):
        monkeypatch.setenv("RUSTUP_TOOLCHAIN", release)
        target = rust.call(["true"], release).env["CARGO_TARGET_DIR"]
        digest = gate_cache_key.directory_digest(support.rustc_verbose(release))
        assert f"{rust.tree}/target/llvm-cov-target-{digest}" == target
        seen.append(target)
    assert seen[0] != seen[1]


def test_no_cargo_toml_is_handed_no_rust_environment(row: Measured) -> None:
    """A floored tree that is not Rust: no cargo is asked anything."""
    row.plant()
    row.in_run()
    seen = reached(["true"]).env
    assert "CARGO_TARGET_DIR" not in seen
    assert "LLVM_PROFILE_FILE" not in seen


def test_a_metadata_with_no_target_directory_is_refused(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nowhere to measure into: refused by name, under the task's name."""
    monkeypatch.setenv("STUB_NO_TARGET", "1")
    assert rust.refused(["true"]) == 1
    assert capsys.readouterr() == (
        "",
        (
            f"{TASK}: cargo metadata named no target_directory — nowhere to"
            " measure Rust into\n"
        ),
    )
    assert os.environ["MISE_TASK_NAME"] == TASK
    assert "show-env" not in "\n".join(rust.calls())


@pytest.mark.parametrize(
    ("argv", "given", "named"),
    [
        (
            ["true"],
            {"CARGO_TARGET_DIR": "/own"},
            "the environment's CARGO_TARGET_DIR is set (CARGO_TARGET_DIR=/own)",
        ),
        (
            ["true"],
            {"RUSTC_WRAPPER": "sccache"},
            "the environment's RUSTC_WRAPPER is set (RUSTC_WRAPPER=sccache)",
        ),
        (
            ["true"],
            {"LLVM_PROFILE_FILE": "/own/%p.profraw"},
            (
                "the environment's LLVM_PROFILE_FILE is set"
                " (LLVM_PROFILE_FILE=/own/%p.profraw)"
            ),
        ),
        (
            ["sh", "-c", "cargo test && cargo llvm-cov --lcov"],
            {},
            "cargo llvm-cov is in the test command",
        ),
        (
            ["/usr/bin/cargo", "+nightly", "llvm-cov", "test"],
            {},
            "cargo llvm-cov is in the test command",
        ),
        (
            ["/opt/bin/cargo-llvm-cov", "llvm-cov", "test"],
            {},
            "/opt/bin/cargo-llvm-cov is in the test command",
        ),
    ],
)
def test_a_task_that_measures_itself_is_refused(
    rust: Rust,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    given: dict[str, str],
    named: str,
) -> None:
    """Item 10's four, by message, before cargo is asked anything."""
    for name, value in given.items():
        rust.row.monkeypatch.setenv(name, value)
    assert rust.refused(argv) == 1
    assert capsys.readouterr().err == f"{TASK}: {named}, {RUST_REFUSAL}"
    assert rust.calls() == NO_CALLS


@pytest.mark.parametrize(
    "line", ["echo llvm-cov", "cargo +nightly build; echo llvm-cov", "llvm-cov"]
)
def test_llvm_cov_outside_a_cargo_is_not_refused(rust: Rust, line: str) -> None:
    """A word `llvm-cov` no cargo starts is the command's own."""
    assert rust.call(["sh", "-c", line]).argv == ["sh", "-c", line]


def test_a_command_that_is_llvm_cov_is_not_refused(rust: Rust) -> None:
    """LLVM's own tool as the command's first word: no cargo started it."""
    assert rust.call(["llvm-cov", "report"]).argv == ["llvm-cov", "report"]


# typescript: the vitest run carries the coverage flags (#2105).
LOCK = (
    "lockfileVersion: '9.0'\npackages:\n"
    "  vitest@4.1.12:\n    resolution: {integrity: stub}\n"
    "  '@vitest/coverage-v8@4.1.12':\n    resolution: {integrity: stub}\n"
)
VITEST_RUN = ["pnpm", "exec", "vitest", "run"]


@fixture
def vitest_tree(row: Measured) -> Measured:
    """Plant a floored pnpm vitest tree, in a run.

    Returns:
        The row.

    """
    row.plant({"package.json": "{}", "pnpm-lock.yaml": LOCK})
    row.in_run()
    return row


def test_the_run_carries_the_flags_and_the_run_directory(vitest_tree: Measured) -> None:
    """`pnpm exec vitest run` gains the five flags, reports in the run."""
    run_dir = vitest_tree.run_dir
    want: list[str] = [
        *VITEST_RUN,
        "--coverage.enabled=true",
        "--coverage.provider=v8",
        "--coverage.reporter=json-summary",
        "--coverage.reporter=lcov",
        f"--coverage.reportsDirectory={run_dir}/typescript/{TASK}",
    ]
    assert want == reached(VITEST_RUN).argv
    assert (run_dir / "typescript" / TASK).is_dir()


@pytest.mark.parametrize(
    "argv", [["pnpm", "exec", "vitest", "list"], ["pnpm", "run", "lint"]]
)
def test_what_is_not_a_run_is_unchanged(vitest_tree: Measured, argv: list[str]) -> None:
    """`vitest list`, or a command with no vitest argument."""
    assert argv == reached(argv).argv
    assert not (vitest_tree.run_dir / "typescript").exists()


@pytest.mark.usefixtures("vitest_tree")
def test_a_coverage_flag_of_its_own_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--coverage.enabled`: refused by name, nothing run."""
    assert (
        launcher.ended(lambda: measured.main([*VITEST_RUN, "--coverage.enabled"])) == 1
    )
    assert capsys.readouterr().err.startswith(
        f"{TASK}: --coverage.enabled is on the vitest run, which would"
        " measure TypeScript a second way"
    )


# Two vitest tasks' tracefiles, as each run writes its own: different
# files, so the merged total is their sum.
TS_A = "SF:a.ts\nDA:1,1\nDA:2,1\nDA:3,0\nend_of_record\n"
TS_B = "SF:b.ts\nDA:1,1\nend_of_record\n"
TS_LINES = 4
TS_COVERED = 3


def reports_directory(argv: list[str]) -> Path:
    """Read the reports directory a measured vitest run was handed.

    Returns:
        The directory.

    """
    flag = "--coverage.reportsDirectory="
    return Path(next(a for a in argv if a.startswith(flag)).removeprefix(flag))


@pytest.mark.parametrize(
    ("task", "directory"), [("test:unit", "test%3Aunit"), ("test/unit", "test%2Funit")]
)
def test_a_task_is_one_directory_of_its_own(task: str, directory: str) -> None:
    """A colon or a slash is encoded: no task is a path, nor two tasks one."""
    assert measured.task_directory(task) == directory


def test_two_vitest_tasks_in_one_run_are_one_figure(
    vitest_tree: Measured, as_task: Callable[[str], None]
) -> None:
    """Each task's reports in its own directory, summed into one (#2407)."""
    typescript = vitest_tree.run_dir / "typescript"
    for task, text in (("test:a", TS_A), ("test:b", TS_B)):
        as_task(task)
        directory = reports_directory(reached(VITEST_RUN).argv)
        assert directory == typescript / measured.task_directory(task)
        assert directory.is_dir()
        (directory / "lcov.info").write_text(text)
    want: list[str] = ["test%3Aa", "test%3Ab"]
    assert want == sorted(p.name for p in typescript.iterdir())
    data = coverage_merge.merged_files(sorted(typescript.glob("*/lcov.info")))
    total = decoded.as_object(coverage_merge.summary(data).get("total"), "total")
    lines = decoded.as_object(total.get("lines"), "lines")
    assert lines.get("total") == TS_LINES
    assert lines.get("covered") == TS_COVERED


def test_a_second_run_in_one_task_is_refused(
    vitest_tree: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """One task is one suite: the second call is refused by name."""
    reached(VITEST_RUN)
    assert launcher.ended(lambda: measured.main(VITEST_RUN)) == 1
    directory = vitest_tree.run_dir / "typescript" / TASK
    assert capsys.readouterr().err == (
        f"{TASK}: a second vitest run in the task {TASK} ({directory}"
        " exists):\n"
        "  one task is one suite; make the second a task of its own or a"
        " vitest project\n"
    )


def test_a_vitest_run_no_task_names_is_refused(
    vitest_tree: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no task, its reports have no directory of their own."""
    vitest_tree.monkeypatch.delenv("MISE_TASK_NAME")
    # The launcher names the command in sys.argv, the finding's task.
    vitest_tree.monkeypatch.setattr(sys, "argv", ["measured"])
    assert launcher.ended(lambda: measured.main(VITEST_RUN)) == 1
    assert capsys.readouterr().err == (
        "measured: no task names this vitest run (MISE_TASK_NAME is unset):\n"
        "  its reports go to a directory of the task's own; run it in a task\n"
    )
    assert not (vitest_tree.run_dir / "typescript").exists()


def test_an_unreadable_manifest_runs_nothing(
    vitest_tree: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """A package.json that cannot be read is named, and nothing runs."""
    (vitest_tree.tree / "package.json").write_bytes(b"\xff")
    assert launcher.ended(lambda: measured.main(VITEST_RUN)) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: package.json: not UTF-8: byte 0 cannot be decoded\n"
    )


def test_a_lockfile_that_does_not_read_is_its_own_finding(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one finding names the lockfile, and the run is refused (#2667)."""
    tree = row.plant({"package.json": "{}", "package-lock.json": "{}"})
    (tree / "package-lock.json").unlink()
    (tree / "package-lock.json").mkdir()
    row.in_run()
    with pytest.raises(findings.RefusedError) as refused:
        measured.measure_typescript(VITEST_RUN, row.run_dir, str(tree), TASK)
    refused.value.write()
    assert capsys.readouterr().err == (
        f"{TASK}: package-lock.json: [Errno 21] Is a directory: 'package-lock.json'\n"
    )


def test_a_tree_with_no_lockfile_is_not_vitests(
    row: Measured, monkeypatch: pytest.MonkeyPatch
) -> None:
    """package.json alone: the runner is never asked."""
    row.plant({"package.json": "{}"})
    row.in_run()
    asked: list[list[str]] = []
    monkeypatch.setattr(coverage_js_runner, "runner", asked.append)
    assert reached(VITEST_RUN).argv == VITEST_RUN
    assert asked == []


def test_a_lockfile_with_no_manifest_is_not_vitests(row: Measured) -> None:
    """Lockfiles pinning vitest, no package.json: the command as given."""
    row.plant({"pnpm-lock.yaml": LOCK, "package-lock.json": "{}"})
    row.in_run()
    assert reached(VITEST_RUN).argv == VITEST_RUN


def test_the_vitest_tree_is_read_from_the_root(
    vitest_tree: Measured, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Called from a subdirectory, the tree's files are the root's."""
    (vitest_tree.tree / "pkg").mkdir()
    monkeypatch.chdir(vitest_tree.tree / "pkg")
    assert "--coverage.enabled=true" in reached(VITEST_RUN).argv
    assert Path.cwd() == vitest_tree.tree / "pkg"


# A SHARDED `go test`'s READER (#2664): `measured` starts it beside go and
# becomes go; go's output passes through it to `measured`'s own standard
# output. A stand-in `go` lists two packages and prints the output a real
# `go test` printed (tests/testdata/SOURCE.md), then, where STUB_WAIT is
# set, its pid, and waits to be signalled.
GO_OUTPUT = support.CANON / "tests" / "testdata" / "shard-times" / "go-1.27.4-test.txt"
GO = f"""#!{sys.executable}
import os, sys, time
args = sys.argv[1:]
if args[0] == "list":
    print("ex/a\\nex/b")
elif args[0] == "test":
    with open({str(GO_OUTPUT)!r}, "rb") as recorded:
        sys.stdout.buffer.write(recorded.read())
    sys.stdout.flush()
    if os.environ.get("STUB_WAIT"):
        print(f"pid {{os.getpid()}}", flush=True)
        time.sleep(60)
"""


def sharded_go(row: Measured) -> dict[str, str]:
    """Plant a tree and a stand-in `go`, as shard 1/2 of a recording row.

    Returns:
        The environment the launcher runs under.

    """
    row.plant(floor=False)
    stubs = row.tmp / "bin"
    stubs.mkdir()
    (stubs / "go").write_text(GO)
    (stubs / "go").chmod(0o755)
    return {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "ORG_SHARD": "1/2",
        "ORG_SHARD_TASK": "test:go",
        "ORG_SHARD_REPORTS": str(row.tmp / "reports"),
    }


def go_times(row: Measured) -> object:
    """Read the reader's file, beside the shard's report.

    Returns:
        Its document.

    """
    (path,) = (row.tmp / "reports").glob("*.go.json")
    return decoded.load_json(path.read_bytes())


@pytest.mark.belt_child
def test_a_sharded_go_tests_output_is_gos_byte_for_byte(row: Measured) -> None:
    """Through the reader, unchanged; its file names each summary line."""
    env = sharded_go(row)
    done = subprocess.run(
        [*LAUNCHER, "go", "test", "./..."],
        cwd=row.tree,
        env=support.environment(**env),
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == GO_OUTPUT.read_bytes()
    assert go_times(row) == {"ex/a": None, "ex/b": 0.552}


@pytest.mark.belt_child
def test_a_signal_reaches_go_test_not_the_reader(row: Measured) -> None:
    """SIGTERM to `measured`'s process: go dies of it; the reader reads on."""
    env = sharded_go(row) | {"STUB_WAIT": "1"}
    with subprocess.Popen(
        [*LAUNCHER, "go", "test", "./..."],
        cwd=row.tree,
        env=support.environment(**env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as call:
        assert call.stdout is not None
        said = b""
        while not said.endswith(f"pid {call.pid}\n".encode()):
            line = call.stdout.readline()
            assert line, said
            said += line
        call.send_signal(signal.SIGTERM)
        assert call.wait(timeout=60) == -signal.SIGTERM
        assert call.stdout.read() == b""
    assert said == GO_OUTPUT.read_bytes() + f"pid {call.pid}\n".encode()
    assert go_times(row) == {"ex/a": None, "ex/b": 0.552}
