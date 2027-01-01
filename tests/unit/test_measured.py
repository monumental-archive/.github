"""Rows for `measured`, the belt command a test task runs through (#1667).

Each row calls `measured.main` in this process, in a planted tree, with
`os.execvpe` replaced by a recorder: the row reads the command and the
environment the command would have been run with. What exec itself
guarantees (the launched process is the command, its status and its
signal, and a call beside another in one run) is read from the
launcher run in a child, the one way a task starts it, in
tests/repo/test_measured.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest

from belt import (
    coverage_merge,
    coverage_owner,
    coverage_run,
    decoded,
    findings,
    launcher,
    measured,
    pinned,
    shard,
    shard_runner,
    workflow_command,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from belt.no_repository import GIT_DIR, NO_REPOSITORY
from belt.tree import MISE, ROOT
from tests.support import shared as support
from tests.support import standins
from tests.support.measured import TASK, VENV, Measured, Rust, reached
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


# A shell's status for a command it finds and cannot run.
NOT_EXECUTABLE = 126


def belt_arguments() -> list[str]:
    """Name the arguments every belt pytest run carries, here.

    Returns:
        `-c` the belt's config and `--rootdir` the working directory.

    """
    return [*("-c", str(MISE / "pytest.toml")), *("--rootdir", str(Path.cwd()))]


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the test task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Measured:
    """Give each row its own tree, a go and a cargo pinned in it.

    Returns:
        The row's Measured.

    """
    pins = tmp_path / "pins"
    for name in ("go", "cargo", "npx"):
        store.toolchain(pins / name, "#!/bin/sh\n")
    monkeypatch.setenv("PATH", str(pins), prepend=os.pathsep)
    return Measured(tmp_path, monkeypatch)


# Without a floor, or outside a measured run, `measured` is exec alone.
def test_no_floor_adds_no_measurement(
    row: Measured, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run directory but no floor: the command gets no measurement."""
    row.plant(floor=False)
    row.in_run()
    monkeypatch.setenv("PYTHONPATH", "src")
    seen = reached(["true", "x"])
    assert (seen.path, seen.argv) == ("true", ["true", "x"])
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY
    assert not row.run_dir.exists()


@pytest.mark.parametrize("program", ["cargo", "go"])
def test_a_toolchains_command_is_the_pinned_one(row: Measured, program: str) -> None:
    """Run by the path mise gives, and not as the first on PATH (#3568)."""
    row.plant(floor=False)
    seen = reached([program, "test", "x"])
    path = str(row.tmp / "pins" / program)
    assert (seen.path, seen.argv) == (path, [path, "test", "x"])


@pytest.mark.parametrize("floor", [False, True], ids=["unmeasured", "measured"])
@pytest.mark.parametrize(
    ("before", "values"),
    [
        (["env", "A=1", "B=x=y", "C="], {"A": "1", "B": "x=y", "C": ""}),
        (["env", "A=1", "env", "A=2"], {"A": "2"}),
        (["env"], {}),
        (["/usr/bin/env", "A=1"], {"A": "1"}),
    ],
    ids=["values", "env behind env", "no value", "env by its path"],
)
@pytest.mark.parametrize("argv", [["true", "-x"], ["go", "test", "x"]])
def test_a_command_behind_env_is_the_command_alone_under_its_values(
    row: Measured,
    argv: list[str],
    before: list[str],
    values: dict[str, str],
    *,
    floor: bool,
) -> None:
    """Floor or none, a runner's or not: one way to start a command (#3620)."""
    row.plant(floor=floor)
    row.in_run()
    bare = reached(argv)
    seen = reached([*before, *argv])
    assert (seen.path, seen.argv) == (bare.path, bare.argv)
    assert seen.env == bare.env | values


def test_an_env_with_no_command_is_the_command(row: Measured) -> None:
    """It starts nothing it could keep a value from: run as it is."""
    row.plant(floor=False)
    assert reached(["env", "A=1"]).argv == ["env", "A=1"]


@pytest.mark.parametrize("floor", [False, True], ids=["unmeasured", "measured"])
@pytest.mark.parametrize(
    ("before", "option"),
    [
        (["env", "-u", "A"], "-u"),
        (["env", "-i"], "-i"),
        (["env", "A=1", "--chdir=a"], "--chdir=a"),
        (["env", "A=1", "env", "-i"], "-i"),
        (["/usr/bin/env", "-i"], "-i"),
    ],
)
def test_an_env_with_an_option_is_refused(
    row: Measured,
    capsys: pytest.CaptureFixture[str],
    before: list[str],
    option: str,
    *,
    floor: bool,
) -> None:
    """It decides more than values, which nothing here can read (#3620)."""
    row.plant(GO_TREE, floor=floor)
    row.in_run()
    argv = [*before, "go", "test", "./..."]
    assert launcher.ended(lambda: measured.main(argv)) == 1
    assert capsys.readouterr() == (
        "",
        (
            f"{TASK}: {option} is an option of the test command's env\n"
            "  `measured env` takes NAME=value words alone, then the command\n"
        ),
    )


def test_a_toolchain_nothing_pins_runs_no_suite(
    row: Measured, capsys: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """Refused as the task that wrote the command, and nothing becomes it."""
    row.plant(floor=False)
    store.plant(row.tmp / "pins" / "mise", standins.given("none@0"))
    assert launcher.ended(lambda: measured.main(["cargo", "test"])) == 1
    out, err = capsys.readouterr()
    assert (out, err.splitlines()[0]) == ("", f"{TASK}: {standins.unpinned('cargo')}")


def test_no_run_directory_adds_no_measurement(row: Measured) -> None:
    """A floor but no run directory (outside mise): no measurement."""
    row.monkeypatch.setattr(coverage_run, "outermost_mise", support.answers_none)
    row.plant()
    seen = reached(["true"])
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY


# One platform of a leg measures (#3952).
OTHER_PLATFORMS = ("linux-arm64", "macos-arm64", "windows-x64")


@pytest.mark.parametrize("platform", OTHER_PLATFORMS)
@pytest.mark.parametrize(
    "argv",
    [["cargo", "nextest", "run"], ["go", "test", "./..."], ["vitest", "run"]],
    ids=["nextest", "go test", "vitest"],
)
def test_another_platforms_row_runs_the_command_as_it_is_given(
    row: Measured, platform: str, argv: list[str]
) -> None:
    """A floor and a run, and not Linux x64: no measurement, no run directory."""
    row.plant(GO_TREE | {"Cargo.toml": "[workspace]\n", "pnpm-lock.yaml": LOCK})
    row.in_run()
    row.monkeypatch.setenv(coverage_run.PLATFORM, platform)
    seen = reached(argv)
    assert pinned.spelled(seen.argv) == " ".join(argv)
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY
    assert not row.run_dir.exists()


def test_another_platforms_pytest_run_is_not_under_coverage(row: Measured) -> None:
    """It runs on the belt's environment, as with no floor."""
    row.plant()
    row.in_run()
    row.venv()
    row.monkeypatch.setenv(coverage_run.PLATFORM, "windows-x64")
    seen = reached(["pytest", "tests"])
    assert seen.argv == [VENV, "-m", "pytest", "tests", *belt_arguments()]
    assert not row.run_dir.exists()


@pytest.mark.parametrize("platform", ["linux-x64", None], ids=["linux-x64", "none"])
def test_linux_x64_and_a_run_with_no_platform_measure(
    row: Measured, platform: str | None
) -> None:
    """The measured platform's row, and a clone's run, which names none."""
    row.plant(GO_TREE)
    row.in_run()
    row.monkeypatch.delenv(coverage_run.PLATFORM, raising=False)
    if platform is not None:
        row.monkeypatch.setenv(coverage_run.PLATFORM, platform)
    seen = reached(["go", "test", "./..."])
    assert measured.GO_COVER in seen.env["GOFLAGS"]
    assert seen.env["GOCOVERDIR"] == str(row.run_dir / "go")
    assert row.run_dir.is_dir()


def test_outside_a_repository_nothing_runs(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """No git root to find a floor at: git's one finding, never no floor (#3063)."""
    row.tmp.joinpath("bare").mkdir()
    row.monkeypatch.chdir(row.tmp / "bare")
    row.monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(row.tmp))
    row.in_run()
    assert launcher.ended(lambda: measured.main(["true"])) == 1
    out, err = capsys.readouterr()
    assert (out, err.count("\n")) == ("", 1)
    assert err.startswith(
        f"{TASK}: git could not name the tree (exit 128): fatal: not a git repository"
    ), err


def test_a_root_that_ends_in_a_space_is_read_whole(row: Measured) -> None:
    """The path as git names it, less its line's end (#3662)."""
    row.tree = row.tmp / "a tree "
    assert row.plant() == Path(measured.toplevel())


def test_a_repository_git_cannot_read_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """A floor behind a broken config: git's finding, never unmeasured (#3063)."""
    row.plant()
    with (row.tree / ".git" / "config").open("a") as config:
        config.write("[core\n")
    row.in_run()
    assert launcher.ended(lambda: measured.main(["true"])) == 1
    out, err = capsys.readouterr()
    assert (out, err.count("\n")) == ("", 1)
    assert err.startswith(
        f"{TASK}: git could not name the tree (exit 128): fatal: bad config line "
    ), err


def test_no_command_is_refused(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`measured` with nothing to run is argparse's usage error."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        measured.main([])
    assert ended.value.code == support.USAGE
    assert capsys.readouterr() == (
        "",
        "usage: belt measured [-h] ...\nbelt measured: error: no command\n",
    )


def test_a_command_not_found_is_a_shells_127(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No such command on PATH: 127, as a shell's `exec`, with the reason."""
    assert (
        launcher.ended(lambda: measured.main(["no-such-command"])) == support.NOT_FOUND
    )
    assert capsys.readouterr().err == (
        f"{TASK}: no-such-command: No such file or directory\n"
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
    assert capsys.readouterr().err == f"{TASK}: suite: Permission denied\n"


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
    assert capsys.readouterr().err == f"{TASK}: /gone/command: {error.strerror}\n"


# A shard first (#2160): the runner is handed its share.
def test_a_shard_hands_the_runner_its_share(row: Measured) -> None:
    """ORG_SHARD other than 1/1: the command and environment are the share's."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "2/3")
    shares: list[tuple[list[str], int, int]] = []

    def share(command: list[str], k: int, n: int, _env: object) -> shard_runner.Handed:
        shares.append((list(command), k, n))
        return shard_runner.Handed(
            ["vitest", "run", "--shard=2/3"], {"ORG_SHARD_SHARE": "share.json"}
        )

    row.monkeypatch.setattr(shard_runner, "share", share)
    seen = reached(["vitest", "run"])
    assert shares == [(["vitest", "run"], 2, 3)]
    assert seen.argv == ["vitest", "run", "--shard=2/3"]
    assert seen.env.pop("ORG_SHARD_SHARE") == "share.json"
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY


@pytest.mark.parametrize("floor", [False, True], ids=["unmeasured", "measured"])
def test_a_sharded_pytest_run_ends_on_the_environment(
    row: Measured, *, floor: bool
) -> None:
    """The share is asked for `pytest …`, and what comes back is put there.

    The belt's arguments follow the share's own.
    """
    row.plant(floor=floor)
    row.in_run()
    row.venv()
    row.monkeypatch.setenv("ORG_SHARD", "2/3")
    shares: list[list[str]] = []

    def share(
        command: list[str], _k: int, _n: int, _env: object
    ) -> shard_runner.Handed:
        shares.append(list(command))
        return shard_runner.Handed(["pytest", "tests/test_b.py"])

    row.monkeypatch.setattr(shard_runner, "share", share)
    seen = reached(["pytest", "-q", "tests"])
    assert shares == [["pytest", "-q", "tests"]]
    unmeasured = [VENV, "-m", "pytest", "tests/test_b.py", *belt_arguments()]
    under_coverage = rewritten(row.run_dir, "tests/test_b.py")
    assert seen.argv == (under_coverage if floor else unmeasured)
    assert row.checked == [""]


def test_a_shard_dealt_no_test_file_runs_no_pytest(row: Measured) -> None:
    """`true` is no pytest run: it goes as it is, the environment not asked."""
    row.plant()
    row.in_run()
    row.venv()
    row.monkeypatch.setenv("ORG_SHARD", "2/2")

    def share(
        _command: list[str], _k: int, _n: int, _env: object
    ) -> shard_runner.Handed:
        return shard_runner.Handed(["true"])

    row.monkeypatch.setattr(shard_runner, "share", share)
    assert reached(["pytest", "tests"]).argv == ["true"]
    assert row.checked == []


def test_a_shard_of_a_command_no_runner_takes_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """`cargo test --doc` on 1/2: one finding, status 1, nothing exec'd (#3094)."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "1/2")
    argv = ["cargo", "test", "--doc"]
    assert launcher.ended(lambda: measured.main(argv)) == 1
    assert capsys.readouterr() == (
        "",
        (
            f"{TASK}: shard 1/2: `cargo test --doc` runs no runner the belt can"
            " take a share of (pytest, vitest, nextest or go test), so every"
            " shard would run all of it\n"
        ),
    )


def test_a_share_that_cannot_be_listed_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """The runner's listing failed: red by name, nothing exec'd."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "1/2")

    def share(
        _command: list[str], _k: int, _n: int, _env: object
    ) -> shard_runner.Handed:
        raise findings.RefusedError(
            "`vitest list` failed (exit 1), so the share cannot be listed"
        )

    row.monkeypatch.setattr(shard_runner, "share", share)
    assert launcher.ended(lambda: measured.main(["vitest", "run"])) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: `vitest list` failed (exit 1), so the share cannot be listed\n"
    )


def test_a_malformed_shard_runs_nothing(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """ORG_SHARD=0/2: exit 1, the value named, nothing exec'd."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "0/2")
    assert launcher.ended(lambda: measured.main(["pytest", "tests"])) == 1
    assert capsys.readouterr() == (
        "",
        f"{TASK}: ORG_SHARD='0/2' is not a shard (k/n, 1 <= k <= n)\n",
    )


def test_a_nextest_listing_out_of_shape_is_one_finding(
    row: Measured, capsys: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """The field named, never a traceback, and nothing exec'd.

    #2741: the reader's refusal escaped the command as a traceback.
    """
    row.plant(floor=False)
    cargo = store.toolchain(row.tmp / "bin" / "cargo", "#!/bin/sh\nprintf '{}'\n")
    row.monkeypatch.setenv("PATH", str(cargo.parent), prepend=os.pathsep)
    row.monkeypatch.setenv("ORG_SHARD", "1/2")
    argv = ["cargo", "nextest", "run", "--workspace"]
    assert launcher.ended(lambda: measured.main(argv)) == 1
    listing = "`cargo nextest list --message-format json` is not nextest's listing"
    said = f"{TASK}: {listing}: rust-suites is not an object\n"
    assert capsys.readouterr() == ("", said)


def test_the_whole_run_is_no_share(row: Measured) -> None:
    """ORG_SHARD=1/1 is the whole suite: the command goes as given."""
    row.plant(floor=False)
    row.monkeypatch.setenv("ORG_SHARD", "1/1")
    assert reached(["vitest", "run"]).argv == ["vitest", "run"]


# A sharded `go test`'s reader (#2664). The real one is the belt's own
# Python in a child (tests/repo/test_measured.py's rows); this stand-in
# says how it was started, then copies its input.
READER = """import sys

print(sys.flags.isolated, *sys.argv[1:], flush=True)
print(sys.stdin.read(), end="")
"""


def test_the_go_reader_takes_over_standard_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """What this process then writes reaches its old output through the reader.

    The reader ends once nothing holds the pipe: no end of it is left open.
    """
    tree = tmp_path / "belt"
    tree.mkdir()
    (tree / "__main__.py").write_text(READER)
    monkeypatch.setattr(measured, "ROOT", tree)
    popen = subprocess.Popen
    readers: list[subprocess.Popen[bytes]] = []

    def start(argv: list[str], *, stdin: int) -> None:
        readers.append(popen(argv, stdin=stdin))

    monkeypatch.setattr(subprocess, "Popen", start)
    output = os.dup(measured.STDOUT)
    try:
        measured.follow_go(Path("times.go.json"))
        os.write(measured.STDOUT, b"ok  ex/b  0.552s\n")
    finally:
        os.dup2(output, measured.STDOUT)
        os.close(output)
    (reader,) = readers
    assert reader.wait(timeout=60) == 0
    assert capfd.readouterr() == (
        "1 shard-times go times.go.json\nok  ex/b  0.552s\n",
        "",
    )


def test_a_recording_shard_is_followed_before_it_is_run(
    row: Measured,
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """The share's reader is started on its file, with nothing left unwritten."""
    row.plant(floor=False)
    monkeypatch.setenv("ORG_SHARD", "1/2")
    times = row.tmp / "go-1-of-2.go.json"
    out = flushed()

    def share(
        command: list[str], _k: int, _n: int, _env: object
    ) -> shard_runner.Handed:
        workflow_command.say("the share")
        return shard_runner.Handed([*command, "ex/a"], reader=times)

    followed: list[tuple[Path, list[str]]] = []

    def follow(path: Path) -> None:
        followed.append((path, list(out.at)))

    monkeypatch.setattr(shard_runner, "share", share)
    monkeypatch.setattr(measured, "follow_go", follow)
    assert pinned.spelled(reached(["go", "test"]).argv) == "go test ex/a"
    assert followed == [(times, ["the share\n"])]


# python: a pytest run runs under coverage (#2177).
def rewritten(run: Path, *rest: str) -> list[str]:
    """Name the argv a pytest run is exec'd as, under coverage.

    Returns:
        The venv's interpreter running coverage over pytest and `rest`.

    """
    rc = f"--rcfile={run / 'coverage.rc'}"
    return [VENV, "-m", "coverage", "run", rc, "-m", "pytest", *rest, *belt_arguments()]


def test_a_pytest_run_runs_under_coverage(row: Measured) -> None:
    """`pytest …`: the environment's coverage runs it."""
    row.plant()
    row.in_run()
    row.venv()
    seen = reached(["pytest", "-q", "tests"])
    assert seen.argv == rewritten(row.run_dir, "-q", "tests")
    assert row.checked == [""]


@pytest.mark.parametrize("floor", [False, True], ids=["unmeasured", "measured"])
def test_a_pytest_run_behind_env_is_the_run_alone_under_its_values(
    row: Measured, *, floor: bool
) -> None:
    """`env` is read into the environment, and the run rewritten alone (#3620)."""
    row.plant(floor=floor)
    row.in_run()
    row.venv()
    alone = reached(["pytest", "-q"])
    seen = reached(["env", "A=1", "pytest", "-q"])
    assert (seen.argv, seen.env) == (alone.argv, alone.env | {"A": "1"})


def test_a_pytest_run_with_no_floor_runs_on_the_environment(row: Measured) -> None:
    """No floor: no coverage; the environment's pytest, the belt's arguments last."""
    row.plant(floor=False)
    row.in_run()
    row.venv()
    seen = reached(["pytest", "-q", "tests"])
    assert seen.argv == [VENV, "-m", "pytest", "-q", "tests", *belt_arguments()]
    assert row.checked == [""]


def test_a_command_naming_its_own_config_is_given_the_belts_last(
    row: Measured,
) -> None:
    """A `-c` of the command's stays, read neither nor refused: the belt's is last."""
    row.plant(floor=False)
    row.venv()
    own = ["-c", "own.toml", "--rootdir", ".", "tests"]
    assert reached(["pytest", *own]).argv == [
        VENV,
        "-m",
        "pytest",
        *own,
        *belt_arguments(),
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ["sh", "-c", "pytest"],
        ["python3", "-m", "pytest", "tests"],
        ["go", "test", "./..."],
    ],
    ids=["sh", "pytest as a module", "another runner"],
)
def test_any_other_command_measures_no_python(row: Measured, argv: list[str]) -> None:
    """Exec'd as it is, the environment never asked, no rc file written."""
    row.plant()
    row.in_run()
    row.venv()
    assert pinned.spelled(reached(argv).argv) == " ".join(argv)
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
    assert len(row.checked) == 2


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


def test_an_environment_no_python3_builds_is_refused_in_its_words(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """The refusal itself, under the task's name and no subject."""
    row.plant()
    row.in_run()
    row.monkeypatch.setenv("PATH", support.git_only(row.tmp / "bin"))
    assert launcher.ended(lambda: measured.main(["pytest"])) == 1
    assert capsys.readouterr() == (
        "",
        (
            "test: python3 missing — the pytest environment is built on the"
            " belt's python pin; run: mise install\n"
        ),
    )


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
    program = f"\"-exec='{sys.executable}' -I '{ROOT}' go-test-exec\""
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


def test_a_name_behind_env_is_merged_into_the_measurement(row: Measured) -> None:
    """Merged as one set in the environment is, over the one set there (#3620).

    No `env` is left in front to replace the merge.
    """
    row.plant(GO_TREE)
    row.in_run()
    row.monkeypatch.setenv("GOFLAGS", "-x")
    seen = reached(["env", "GOFLAGS=-v", "go", "test", "./..."])
    assert pinned.spelled(seen.argv) == "go test ./..."
    assert seen.env["GOFLAGS"] == f"-v {go_cover()}"
    assert seen.env["GOCOVERDIR"] == str(row.run_dir / "go")


def test_two_go_calls_in_one_run_share_its_directory(row: Measured) -> None:
    """The second `go test` of a run writes its counters beside the first's."""
    row.plant(GO_TREE)
    row.in_run()
    reached(["go", "test", "./..."])
    seen = reached(["go", "test", "./..."])
    assert str(row.run_dir / "go") == seen.env["GOCOVERDIR"]


@pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "untracked"])
def test_the_roots_go_mod_is_asked_about_from_below_it(
    row: Measured, *, tracked: bool
) -> None:
    """Two directories down: a Go tree where git tracks the root's (#4019)."""
    tree = row.plant(GO_TREE if tracked else None)
    (tree / "go.mod").write_text(GO_TREE["go.mod"])
    (tree / "cmd" / "x").mkdir(parents=True)
    row.monkeypatch.chdir(tree / "cmd" / "x")
    row.in_run()
    seen = reached(["go", "test", "./..."])
    assert seen.env.get("GOFLAGS") == (go_cover() if tracked else None)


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
        (["sh", "-c", "go test -cover; true"], {}, "-cover on its go test"),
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
        (
            ["env", "GOFLAGS=-covermode=set", "go", "test", "./..."],
            {},
            "-covermode=set is in GOFLAGS",
        ),
        (
            ["env", "GOCOVERDIR=/elsewhere", "sh", "-c", "go test ./..."],
            {},
            "the environment's GOCOVERDIR is set (GOCOVERDIR=/elsewhere)",
        ),
        (
            ["env", "GOCOVERDIR=/elsewhere", "go", "test", "./..."],
            {},
            "the environment's GOCOVERDIR is set (GOCOVERDIR=/elsewhere)",
        ),
        (
            ["/usr/bin/env", "GOCOVERDIR=/elsewhere", "go", "test", "./..."],
            {},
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
    """On its `go test`, in either spelling, or in its environment.

    What stands behind `env` is of that environment (#3620).
    """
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
        "go test ./... --args -cover",
        "go test ./...; printf -cover",
        "go test ./... | tee -cover",
        "test -cover",
        "go build -cover && true",
        "go test ./... -run exec",
        "go test cover",
    ],
)
def test_words_outside_a_go_test_are_not_go_flags(row: Measured, line: str) -> None:
    """`find -exec`, an `-args` tail, a later command: the command's, not go's.

    Nor is a word with no dash, whatever flag it is named like (#3662).
    """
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
    row.monkeypatch.setattr(measured, "ROOT", Path(belt))
    assert launcher.ended(lambda: measured.main(["go", "test"])) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: '{belt}' holds a quote, which GOFLAGS cannot carry\n"
    )


RUST_REFUSAL = (
    "which would measure Rust a second way or replace the measurement's own"
    " (#1653)\n"
    "  drop it: the rust leg measures the command's nextest run, instrumented"
    " into a target directory of its own\n"
)
# The one command Rust is measured in (#3145).
NEXTEST = ["cargo", "nextest", "run", "--workspace"]


@pytest.fixture
def rust(row: Measured, rustc: support.Rustc, store: standins.Store) -> Rust:
    """Give each Rust row its tree and stubs.

    Returns:
        The row's Rust.

    """
    return Rust(row, rustc, store)


def test_the_target_directory_is_set_before_show_env_is_asked(rust: Rust) -> None:
    """`<target>/llvm-cov-target-<digest>/target`, set, then show-env under it."""
    seen = rust.call(NEXTEST).env
    target = str(rust.target)
    assert target == seen["CARGO_TARGET_DIR"]
    assert f"{target}/tree-%p-%8m.profraw" == seen["LLVM_PROFILE_FILE"]
    assert seen["RUSTC_WRAPPER"] == "/stub/cargo-llvm-cov"
    asked = "llvm-cov show-env --sh --remap-path-prefix"
    assert f"{asked} | CARGO_TARGET_DIR={target}" in rust.calls()


def test_old_profiles_are_cleaned_once_per_run(rust: Rust) -> None:
    """Two calls in one run clean once; the next run cleans again.

    The first run has ended before the next starts: its directory is
    gone, so its claim on the build directory has lapsed (#2062).
    """
    for run_name in ("run", "run", "next"):
        if run_name == "next":
            shutil.rmtree(rust.row.tmp / "run")
        rust.call(NEXTEST, run_name)
    cleaned = [c for c in rust.calls() if c.startswith("llvm-cov clean")]
    assert (
        cleaned == [f"llvm-cov clean --workspace | CARGO_TARGET_DIR={rust.target}"] * 2
    )


def test_the_build_directory_is_claimed_for_this_run(rust: Rust) -> None:
    """The claim names the run that measures into the directory (#2062)."""
    rust.call(NEXTEST)
    owner = rust.target / ".org-coverage-owner"
    assert owner.read_text() == f"{rust.row.tmp / 'run'}\n"


# A nextest listing that holds two tests of one binary.
LISTING = json.dumps({
    "rust-suites": {
        "alpha": {
            "testcases": {
                name: {"filter-match": {"status": "matches"}} for name in ("a", "b")
            }
        }
    }
})


def test_a_sharded_nextest_run_is_listed_in_the_environment_it_is_measured_in(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing builds every test, so the run finds them built (#3390).

    The directory is claimed and cleaned before anything builds in it.
    """
    monkeypatch.setenv("ORG_SHARD", "1/2")
    monkeypatch.setenv("STUB_LISTING", LISTING)
    seen = rust.call(NEXTEST)
    assert seen.env["CARGO_TARGET_DIR"] == str(rust.target)
    where = f" | CARGO_TARGET_DIR={rust.target}"
    assert rust.calls()[-2:] == [
        f"llvm-cov clean --workspace{where}",
        f"nextest list --workspace --message-format json{where}",
    ]
    assert pinned.spelled(seen.argv[: len(NEXTEST)]) == " ".join(NEXTEST)


def test_a_nextest_run_behind_env_is_listed_and_run_under_its_values(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measured and dealt as it is alone, the values in both (#3620)."""
    monkeypatch.setenv("ORG_SHARD", "1/2")
    monkeypatch.setenv("STUB_LISTING", LISTING)
    log = f"{rust.log}.env"
    seen = rust.call(["env", f"STUB_LOG={log}", *NEXTEST])
    assert pinned.spelled(seen.argv[: len(NEXTEST)]) == " ".join(NEXTEST)
    assert seen.env["CARGO_TARGET_DIR"] == str(rust.target)
    assert seen.env["STUB_LOG"] == log
    listed = "nextest list --workspace --message-format json"
    where = f" | CARGO_TARGET_DIR={rust.target}"
    assert Path(log).read_text().splitlines()[-1] == f"{listed}{where}"


def test_a_run_its_shards_wait_for_is_built_and_packed_as_it_is_measured(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No shard, and an archive named: the run's build, in its environment (#3384).

    The cargo options of its command, and no word of nextest's, are beside
    the archive, with every value set on it, a nested `env`'s too (#4014).
    """
    archive = tmp_path / "build.tar.zst"
    monkeypatch.setenv(shard.ARCHIVE, str(archive))
    behind = ["env", "A=1", "B=x", "env", "A=2"]
    seen = rust.call([*behind, *NEXTEST, "--no-fail-fast"])
    assert pinned.spelled(seen.argv) == (
        f"cargo nextest archive --workspace --archive-file {archive}"
    )
    beside = tmp_path / "build.tar.zst.json"
    assert decoded.json_file(beside) == {
        "cargo": ["--workspace"],
        "values": {"A": "2", "B": "x"},
    }
    assert (seen.env["A"], seen.env["B"]) == ("2", "x")
    assert seen.env["CARGO_TARGET_DIR"] == str(rust.target)
    assert seen.env["LLVM_PROFILE_FILE"].startswith(f"{rust.target}/")
    # Built as the gate builds any other: no debugging information, and
    # incrementally.
    assert seen.env.items() >= (NO_DEBUG | INCREMENTAL | NO_REPOSITORY).items()


@pytest.mark.parametrize("named", ["1/1", "1/2"])
def test_a_row_handed_a_build_runs_from_it_whatever_its_shard(
    named: str, rust: Rust, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A packed task on one runner packs nothing: it is the 1/1 of its task (#4014)."""
    archive = tmp_path / "build.tar.zst"
    shard_runner.pack(NEXTEST, {"A": "1"}, str(archive))
    monkeypatch.setenv(shard.ARCHIVE, str(archive))
    monkeypatch.setenv(shard.VARIABLE, named)
    monkeypatch.setenv("STUB_LISTING", LISTING)
    seen = rust.call(["env", "A=1", *NEXTEST])
    assert pinned.spelled(seen.argv[:5]) == (
        f"cargo nextest run --archive-file {archive}"
    )
    assert seen.env["CARGO_TARGET_DIR"] == str(rust.target)


@pytest.mark.parametrize("named", ["1/1", "1/2"])
def test_a_row_whose_command_sets_a_value_the_build_lacks_is_refused(
    named: str,
    row: Measured,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """`RUSTFLAGS` on one task's command is another build, and nothing runs (#4014)."""
    row.plant(floor=False)
    archive = tmp_path / "build.tar.zst"
    shard_runner.pack(NEXTEST, {}, str(archive))
    row.monkeypatch.setenv(shard.ARCHIVE, str(archive))
    row.monkeypatch.setenv(shard.VARIABLE, named)
    command = ["env", "RUSTFLAGS=-Cx", *NEXTEST]
    assert launcher.ended(lambda: measured.main(command)) == 1
    assert capsys.readouterr().err.startswith(
        f"{TASK}: the command asks for the build `RUSTFLAGS=-Cx --workspace`, and the"
        " one it is handed was made with `--workspace`\n"
    )


def test_another_platforms_build_is_packed_plain(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Its shards measure nothing, so the build they run is not instrumented."""
    archive = tmp_path / "build.tar.zst"
    monkeypatch.setenv(shard.ARCHIVE, str(archive))
    monkeypatch.setenv(coverage_run.PLATFORM, "windows-x64")
    seen = rust.call(NEXTEST)
    assert pinned.spelled(seen.argv) == (
        f"cargo nextest archive --workspace --archive-file {archive}"
    )
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY
    assert rust.calls() == []


def test_a_command_with_no_build_to_pack_is_refused(
    row: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """Its shards would find no build: said where the build is asked for (#3384)."""
    row.plant(floor=False)
    row.monkeypatch.setenv(shard.ARCHIVE, "/kept/build.tar.zst")
    assert launcher.ended(lambda: measured.main(["pytest", "tests"])) == 1
    assert capsys.readouterr() == (
        "",
        (
            f"{TASK}: `pytest tests` is no `cargo nextest run`, whose build is the"
            " only one the belt can pack, for a test task whose file says"
            " `# gate: platform-build` or that has several shards\n"
        ),
    )


def test_a_sharded_run_with_no_floor_is_listed_in_the_callers_environment(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its listing and its run build in one directory already."""
    (rust.tree / ".coverage-floor").unlink()
    monkeypatch.setenv("ORG_SHARD", "1/2")
    monkeypatch.setenv("STUB_LISTING", LISTING)
    seen = rust.call(NEXTEST)
    assert rust.calls() == [
        "nextest list --workspace --message-format json | CARGO_TARGET_DIR="
    ]
    assert seen.env == os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY


def test_pytests_measurement_still_follows_its_shard(row: Measured) -> None:
    """The shard is asked of the command as written, in a Rust tree too (#3390)."""
    row.plant({"Cargo.toml": "[workspace]\n"})
    row.in_run()
    row.venv()
    row.monkeypatch.setenv("ORG_SHARD", "2/3")
    asked: list[tuple[list[str], dict[str, str]]] = []

    def share(
        command: list[str], _k: int, _n: int, env: Mapping[str, str]
    ) -> shard_runner.Handed:
        asked.append((list(command), dict(env)))
        return shard_runner.Handed(["pytest", "tests/test_b.py"])

    row.monkeypatch.setattr(shard_runner, "share", share)
    seen = reached(["pytest", "tests"])
    assert asked == [
        (["pytest", "tests"], os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY)
    ]
    assert seen.argv == rewritten(row.run_dir, "tests/test_b.py")


def test_a_rust_tree_is_read_from_the_root(rust: Rust) -> None:
    """Called from a subdirectory, Cargo.toml is the root's."""
    (rust.tree / "crate").mkdir()
    rust.row.monkeypatch.chdir(rust.tree / "crate")
    assert "CARGO_TARGET_DIR" in rust.call(NEXTEST).env


def test_a_directory_another_live_run_holds_is_refused(
    rust: Rust, capsys: pytest.CaptureFixture[str]
) -> None:
    """The planted row (#2062): another live run's claim ends the call."""
    rust.call(NEXTEST)
    other = rust.row.tmp.resolve() / f"org-coverage-{os.getpid()}"
    other.mkdir()
    (rust.target / ".org-coverage-owner").write_text(f"{other}\n")
    rust.log.unlink()
    capsys.readouterr()
    assert rust.refused(NEXTEST, "next") == 1
    assert capsys.readouterr().err == (
        f"{TASK}: {rust.target} is being measured by another run ({other});"
        " wait for it to finish\n"
    )
    started = [c for c in rust.calls() if c.startswith(("llvm-cov clean", "nextest"))]
    assert started == []
    assert f"{other}\n" == (rust.target / ".org-coverage-owner").read_text()


def test_the_build_directory_is_tagged_before_its_clean(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The planted row (#2070): cargo cleans only a tagged directory."""
    monkeypatch.setenv("STUB_REFUSE_UNTAGGED", "1")
    rust.call(NEXTEST)
    assert (rust.target / "CACHEDIR.TAG").is_file()


def test_a_refused_clean_ends_the_call(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A clean cargo refused is red by name, and nothing is exec'd.

    Cargo is a child, so its words are read from the descriptor.
    """
    monkeypatch.setenv("STUB_REFUSE_CLEAN", "1")
    assert rust.refused(NEXTEST) == 1
    err = capfd.readouterr().err
    assert f"the workspace clean of {rust.target} did not happen" in err
    assert not (rust.row.tmp / "run" / "rust").exists()


def test_the_clean_runs_in_this_process(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clean is coverage_owner's, called here with the target (#2191)."""
    seen: list[tuple[Path, str]] = []

    def clean(target: Path, env: Mapping[str, str]) -> None:
        seen.append((target, env["CARGO_TARGET_DIR"]))

    monkeypatch.setattr(coverage_owner, "clean", clean)
    rust.call(NEXTEST)
    assert seen == [(rust.target, str(rust.target))]
    assert not [c for c in rust.calls() if c.startswith("llvm-cov clean")]
    assert (rust.row.tmp / "run" / "rust").is_dir()


def test_no_target_directory_is_refused(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A derivation that names no CARGO_TARGET_DIR: the reader's refusal."""

    def derived() -> dict[str, str]:
        return {}

    monkeypatch.setattr(coverage_run, "rust_env", derived)
    assert rust.refused(NEXTEST) == 1
    assert capsys.readouterr().err == f"{TASK}: CARGO_TARGET_DIR must be set\n"


def test_a_helper_of_the_measurement_sees_a_name_behind_env(rust: Rust) -> None:
    """`rustc -vV` is asked under the command's toolchain, not the task's (#3620)."""
    seen = rust.call(["env", "RUSTUP_TOOLCHAIN=1.100.0", *NEXTEST]).env
    digest = support.stand_in_digest("1.100.0")
    assert digest != support.stand_in_digest()
    target = f"{rust.tree}/target/llvm-cov-target-{digest}/target"
    assert seen["CARGO_TARGET_DIR"] == target


def test_two_compilers_measure_into_two_directories(
    rust: Rust, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two `rustc` differing only in `release:`: two directories (#1877)."""
    seen = []
    for release in ("1.97.1", "1.100.0"):
        monkeypatch.setenv("RUSTUP_TOOLCHAIN", release)
        target = rust.call(NEXTEST, release).env["CARGO_TARGET_DIR"]
        digest = support.stand_in_digest(release)
        assert f"{rust.tree}/target/llvm-cov-target-{digest}/target" == target
        seen.append(target)
    assert seen[0] != seen[1]


def test_no_cargo_toml_is_handed_no_rust_environment(row: Measured) -> None:
    """A floored tree that is not Rust: no cargo is asked anything."""
    row.plant()
    row.in_run()
    seen = reached(NEXTEST).env
    assert "CARGO_TARGET_DIR" not in seen
    assert "LLVM_PROFILE_FILE" not in seen


def test_a_metadata_with_no_target_directory_is_refused(
    rust: Rust, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nowhere to measure into: refused by name, under the task's name."""
    monkeypatch.setenv("STUB_NO_TARGET", "1")
    assert rust.refused(NEXTEST) == 1
    assert capsys.readouterr() == (
        "",
        (
            f"{TASK}: cargo metadata named no target_directory — nowhere to"
            " measure Rust into\n"
        ),
    )
    assert os.environ["MISE_TASK_NAME"] == TASK
    assert not [c for c in rust.calls() if c.startswith("llvm-cov show-env")]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CARGO_TARGET_DIR", "/own"),
        ("RUSTC_WRAPPER", "sccache"),
        ("LLVM_PROFILE_FILE", "/own/%p.profraw"),
    ],
)
@pytest.mark.parametrize("behind", [False, True], ids=["set", "behind env"])
def test_an_environment_that_measures_rust_itself_is_refused(
    rust: Rust,
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
    *,
    behind: bool,
) -> None:
    """Each of the three, wherever it is set, before cargo is asked (#3620)."""
    if not behind:
        rust.row.monkeypatch.setenv(name, value)
    before = ["env", f"{name}={value}"] if behind else []
    assert rust.refused([*before, *NEXTEST]) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: the environment's {name} is set ({name}={value}), {RUST_REFUSAL}"
    )
    assert rust.calls() == []


@pytest.mark.parametrize(
    "argv",
    [
        ["cargo", "test", "--doc", "--workspace"],
        ["cargo", "test"],
        ["cargo", "llvm-cov", "nextest"],
    ],
    ids=["doc tests", "cargo test", "cargo llvm-cov"],
)
def test_a_command_that_is_no_nextest_run_measures_no_rust(
    rust: Rust, argv: list[str]
) -> None:
    """Run as written, uninstrumented: no report could read a doc test (#3145)."""
    seen = rust.call(argv)
    assert pinned.spelled(seen.argv) == " ".join(argv)
    assert seen.env.keys().isdisjoint(measured.RUST_OWN)
    assert rust.calls() == []
    assert not (rust.row.tmp / "run" / "rust").exists()


def test_an_unmeasured_command_keeps_its_own_rust_environment(rust: Rust) -> None:
    """Nothing is measured, so nothing it sets can replace a measurement."""
    given = dict.fromkeys(measured.RUST_OWN, "/own")
    for name, value in given.items():
        rust.row.monkeypatch.setenv(name, value)
    seen = rust.call(["cargo", "test", "--doc"]).env
    assert {name: seen[name] for name in given} == given


# typescript: the vitest run carries the coverage flags (#2105).
LOCK = (
    "lockfileVersion: '9.0'\npackages:\n"
    "  vitest@4.1.12:\n    resolution: {integrity: stub}\n"
    "  '@vitest/coverage-v8@4.1.12':\n    resolution: {integrity: stub}\n"
)
VITEST_RUN = ["pnpm", "exec", "vitest", "run"]


@pytest.fixture
def vitest_tree(row: Measured) -> Measured:
    """Plant a floored pnpm vitest tree, in a run.

    Returns:
        The row.

    """
    row.plant({"pnpm-lock.yaml": LOCK})
    row.in_run()
    return row


def test_a_vitest_run_behind_env_is_measured(vitest_tree: Measured) -> None:
    """The leg's flags are on the run, the value in its environment (#3620)."""
    seen = reached(["env", "A=1", *VITEST_RUN])
    assert seen.argv[:5] == [*VITEST_RUN, "--coverage.enabled=true"]
    assert seen.env["A"] == "1"
    assert (vitest_tree.run_dir / "typescript" / TASK).is_dir()


def test_the_run_carries_the_flags_and_the_run_directory(vitest_tree: Measured) -> None:
    """`pnpm exec vitest run` gains the five flags, reports in the run."""
    run_dir = vitest_tree.run_dir
    assert reached(VITEST_RUN).argv == [
        *VITEST_RUN,
        "--coverage.enabled=true",
        "--coverage.provider=v8",
        "--coverage.reporter=json-summary",
        "--coverage.reporter=lcov",
        f"--coverage.reportsDirectory={run_dir}/typescript/{TASK}",
    ]
    assert (run_dir / "typescript" / TASK).is_dir()


@pytest.mark.parametrize(
    "argv",
    [
        ["pnpm", "exec", "vitest", "list"],
        ["pnpm", "run", "lint"],
        ["npx", "vitest", "run"],
        ["go", "test", "./..."],
    ],
)
def test_what_is_not_a_run_is_unchanged(vitest_tree: Measured, argv: list[str]) -> None:
    """`vitest list`, no vitest, a launcher not pnpm's, or another runner."""
    assert pinned.spelled(reached(argv).argv) == " ".join(argv)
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
    assert sorted(p.name for p in typescript.iterdir()) == ["test%3Aa", "test%3Ab"]
    data = coverage_merge.merged_files(sorted(typescript.glob("*/lcov.info")))
    total = decoded.as_object(coverage_merge.summary(data).get("total"), "total")
    lines = decoded.as_object(total.get("lines"), "lines")
    assert lines.get("total") == 4
    assert lines.get("covered") == 3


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


def test_an_unreadable_lockfile_runs_nothing(
    vitest_tree: Measured, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lockfile that cannot be read is named, and nothing runs (#2667)."""
    (vitest_tree.tree / "pnpm-lock.yaml").write_bytes(b"\xff")
    assert launcher.ended(lambda: measured.main(VITEST_RUN)) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: pnpm-lock.yaml: not UTF-8: byte 0 cannot be decoded\n"
    )


@pytest.mark.parametrize("providers", [[], ["v8", "istanbul"]], ids=["none", "both"])
def test_a_run_with_no_one_provider_is_unchanged(
    row: Measured, providers: list[str]
) -> None:
    """No provider or both: the command as given, for the check to refuse."""
    pins = "".join(f"  '@vitest/coverage-{name}@4.1.12':\n" for name in providers)
    row.plant({"pnpm-lock.yaml": f"packages:\n  vitest@4.1.12:\n{pins}"})
    row.in_run()
    assert reached(VITEST_RUN).argv == VITEST_RUN


def test_a_tree_with_no_lockfile_is_not_vitests(row: Measured) -> None:
    """No lockfile tracked: the command as given."""
    row.plant({"package.json": "{}"})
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


# What a test that hands git on whatever it was given does, in a directory
# of its own.
STAGES = """\
import pathlib, subprocess, sys, tempfile
with tempfile.TemporaryDirectory() as made:
    pathlib.Path(made, "leak.txt").write_text("x")
    sys.exit(subprocess.run(["git", "-C", made, "add", "."]).returncode)
"""
# The same, its git given an environment without git's variables.
STAGES_ITS_OWN = """\
import os, pathlib, subprocess, sys, tempfile
env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE")}
with tempfile.TemporaryDirectory() as made:
    pathlib.Path(made, "own.txt").write_text("x")
    for words in (["init", "-q"], ["add", "."], ["ls-files"]):
        subprocess.run(["git", "-C", made, *words], env=env, check=True)
"""


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand in for the clone a hook runs in, git's variables naming it.

    Returns:
        The clone, one file staged.

    """
    root = tmp_path / "clone"
    root.mkdir()
    (root / "kept.txt").write_text("x")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    monkeypatch.chdir(root)
    monkeypatch.setenv("GIT_DIR", str(root / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(root / ".git" / "index"))
    return root


def ended(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run what `measured` would become, in the environment it is given.

    Returns:
        How it ended.

    """
    seen = reached(argv)
    return subprocess.run(seen.argv, env=seen.env, capture_output=True, text=True)


GIT_REFUSES = 128


@pytest.mark.usefixtures("row")
def test_a_git_call_that_inherits_reaches_no_repository(clone: Path) -> None:
    """It ends where it is made, git naming the path, the clone untouched (#3943)."""
    index = clone / ".git" / "index"
    before = index.read_bytes()
    done = ended([sys.executable, "-c", STAGES])
    assert done.returncode == GIT_REFUSES, done.stderr
    assert GIT_DIR in done.stderr
    assert index.read_bytes() == before


@pytest.mark.usefixtures("row", "clone")
def test_a_git_call_given_its_own_environment_works() -> None:
    """It stages in the repository of the directory it names."""
    done = ended([sys.executable, "-c", STAGES_ITS_OWN])
    assert (done.returncode, done.stdout) == (0, "own.txt\n"), done.stderr


@pytest.mark.usefixtures("row")
def test_a_read_that_inherits_is_refused(clone: Path) -> None:
    """The directory it names is a repository, and git does not ask it."""
    done = ended(["git", "-C", str(clone), "ls-files", "--stage"])
    assert (done.returncode, done.stdout) == (GIT_REFUSES, "")
    assert GIT_DIR in done.stderr
