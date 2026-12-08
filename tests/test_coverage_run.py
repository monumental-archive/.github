"""Rows for coverage_run.py: the sweep and the Rust environment (#1667, #1653).

Each row calls `main` in this process. The sweep's rows plant run
directories beside one another; the Rust rows put a stand-in cargo and
rustc first on PATH, the cargo answering as cargo-llvm-cov 0.9.1 does.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import coverage_run, findings, gate_cache_key, launcher
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "coverage:check"
STABLE = gate_cache_key.directory_digest(support.rustc_verbose("stable"))


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the reading task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def dead_pid() -> int:
    """Start a process and wait for it to end.

    Returns:
        A pid no process holds any more.

    """
    done = subprocess.run(
        ["sh", "-c", "echo $$"], capture_output=True, text=True, check=True
    )
    return int(done.stdout)


def test_a_dead_run_goes_and_a_live_one_stays(
    tmp_path: Path, alive: subprocess.Popen[bytes]
) -> None:
    """Siblings by shape: a dead pid's goes, a live pid's and this run's stay."""
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    live = tmp_path / f"org-coverage-{alive.pid}"
    this = tmp_path / f"org-coverage-{dead_pid()}"
    other = tmp_path / "org-coverage-x"
    for one in (dead, live, this, other):
        (one / "python").mkdir(parents=True)
    assert launcher.ended(lambda: coverage_run.main(["sweep", str(this)])) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([
        live.name,
        this.name,
        other.name,
    ])


def test_a_run_named_another_way_sweeps_nothing(tmp_path: Path) -> None:
    """A run directory not of the shape: nothing beside it is touched."""
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    dead.mkdir()
    assert (
        launcher.ended(lambda: coverage_run.main(["sweep", str(tmp_path / "gate-run")]))
        == 0
    )
    assert launcher.ended(lambda: coverage_run.main(["sweep", ""])) == 0
    assert dead.exists()


def test_a_run_that_cannot_be_removed_is_passed_over(tmp_path: Path) -> None:
    """A dead run holding what cannot be deleted: the sweep goes on."""
    stuck = tmp_path / f"org-coverage-{dead_pid()}"
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    this = tmp_path / f"org-coverage-{dead_pid()}"
    for one in (stuck, dead, this):
        (one / "python").mkdir(parents=True)
    (stuck / "python" / "data").write_text("")
    (stuck / "python").chmod(0o500)
    try:
        assert launcher.ended(lambda: coverage_run.main(["sweep", str(this)])) == 0
    finally:
        (stuck / "python").chmod(0o700)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([
        stuck.name,
        this.name,
    ])


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            ["--help"],
            "usage: belt coverage-run [-h] {sweep,rust-env} ..."
            " The run's measurement directory, its sweep, and the Rust environment."
            " positional arguments: {sweep,rust-env}"
            " sweep remove the run directories of runs gone"
            " rust-env print the Rust measurement's exports"
            " options: -h, --help show this help message and exit",
            id="command",
        ),
        pytest.param(
            ["sweep", "--help"],
            "usage: belt coverage-run sweep [-h] run"
            " positional arguments:"
            " run this run's directory (ORG_COVERAGE_RUN)"
            " options: -h, --help show this help message and exit",
            id="sweep",
        ),
        pytest.param(
            ["rust-env", "--help"],
            "usage: belt coverage-run rust-env [-h] label"
            " positional arguments:"
            " label the caller's name, for a finding"
            " options: -h, --help show this help message and exit",
            id="rust-env",
        ),
    ],
)
def test_help_names_each_command(
    argv: list[str], said: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its prog, its description, and each subcommand's own (#1872)."""
    with pytest.raises(SystemExit) as ended:
        coverage_run.main(argv)
    assert ended.value.code == 0
    assert " ".join(capfd.readouterr().out.split()) == said


def test_a_command_is_required(capfd: pytest.CaptureFixture[str]) -> None:
    """No subcommand is argparse's usage exit, never a Rust environment."""
    with pytest.raises(SystemExit) as ended:
        coverage_run.main([])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr().err.endswith(
        "error: the following arguments are required: command\n"
    )


# The Rust environment, printed for a shell caller.
CARGO = """#!/bin/sh
case "$1 ${2:-}" in
  "metadata --no-deps")
    [ -n "${STUB_METADATA_FAILS:-}" ] && exit 101
    [ -n "${STUB_METADATA_ARRAY:-}" ] && echo '[]' && exit 0
    if [ -n "${STUB_NO_TARGET:-}" ]; then
      echo '{"target_directory": ""}'
    else
      echo '{"target_directory": "/t/target"}'
    fi
    ;;
  "llvm-cov show-env")
    [ -n "${STUB_SHOW_ENV_FAILS:-}" ] && exit 1
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/a b-%p.profraw'"
    echo "RUSTFLAGS=\\"-C instrument-coverage --cfg=coverage\\""
    echo ""
    ;;
esac
"""


@fixture
def stubs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rustc: support.Rustc
) -> Path:
    """Put the stand-in cargo and rustc first on PATH.

    Returns:
        Their directory.

    """
    (tmp_path / "cargo").write_text(CARGO)
    (tmp_path / "cargo").chmod(0o755)
    rustc(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")
    return tmp_path


@pytest.mark.usefixtures("stubs")
def test_the_target_directory_comes_first_then_show_env(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Printed as exports, quoted, in the order the mechanism needs."""
    target = f"/t/target/llvm-cov-target-{STABLE}"
    assert launcher.ended(lambda: coverage_run.main(["rust-env", TASK])) == 0
    assert capsys.readouterr().out == (
        f"export CARGO_TARGET_DIR={target}\n"
        f"export LLVM_PROFILE_FILE='{target}/a b-%p.profraw'\n"
        "export RUSTFLAGS='-C instrument-coverage --cfg=coverage'\n"
    )


@pytest.mark.usefixtures("stubs")
def test_no_target_directory_is_refused_under_the_label(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Named by the caller's label, one finding through the launcher (#2675)."""
    monkeypatch.setenv("STUB_NO_TARGET", "1")
    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setattr(findings, "_count", [0])
    assert launcher.launch(["coverage-run", "rust-env", "coverage:check: rust"]) == 1
    assert capsys.readouterr() == (
        "",
        (
            "coverage:check: rust: cargo metadata named no target_directory —"
            " nowhere to measure Rust into\n"
        ),
    )
    assert findings.written() == 1
    assert os.environ["MISE_TASK_NAME"] == TASK


@pytest.mark.usefixtures("stubs")
def test_no_task_name_stays_unset(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Outside a task, the refusal names the step and sets no task name."""
    monkeypatch.setenv("STUB_NO_TARGET", "1")
    monkeypatch.delenv("MISE_TASK_NAME")
    with pytest.raises(findings.RefusedError) as refused:
        coverage_run.main(["rust-env", "measured"])
    assert str(refused.value).startswith("cargo metadata named no target_directory")
    assert not capsys.readouterr().err
    assert "MISE_TASK_NAME" not in os.environ


@pytest.mark.usefixtures("stubs")
def test_a_failing_show_env_prints_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Cargo's own failure is red, and no half environment is printed."""
    monkeypatch.setenv("STUB_SHOW_ENV_FAILS", "1")
    assert launcher.ended(lambda: coverage_run.main(["rust-env", TASK])) == 1
    assert not capsys.readouterr().out


@pytest.mark.usefixtures("stubs")
def test_a_failing_workspace_read_is_raised_with_its_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Cargo's status rides the refusal to the launcher (#2444); nothing is printed."""
    monkeypatch.setenv("STUB_METADATA_FAILS", "1")
    with pytest.raises(findings.RefusedError) as failed:
        coverage_run.main(["rust-env", TASK])
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )
    assert not capsys.readouterr().out


@pytest.mark.usefixtures("stubs")
def test_a_metadata_that_is_no_object_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A metadata answer that is not an object: the read's refusal and 1."""
    monkeypatch.setenv("STUB_METADATA_ARRAY", "1")
    with pytest.raises(findings.RefusedError) as failed:
        coverage_run.main(["rust-env", TASK])
    assert (str(failed.value), failed.value.status) == (
        "cargo metadata is not a JSON object",
        1,
    )
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("target", "said"),
    [
        (
            '{"target_directory": 7}',
            "cargo metadata's target_directory is not a string",
        ),
        ("{}", "cargo metadata's target_directory is not a string"),
        (
            '{"target_directory": ""}',
            "cargo metadata named no target_directory — nowhere to measure Rust into",
        ),
    ],
)
def test_a_target_directory_that_is_no_path_is_refused(
    target: str,
    said: str,
    stubs: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Not a string, by the reader's reason (#1676), or empty: refused."""
    cargo = stubs / "cargo"
    cargo.write_text(
        cargo.read_text().replace(
            """echo '{"target_directory": "/t/target"}'""", f"echo '{target}'"
        )
    )
    assert launcher.ended(lambda: coverage_run.main(["rust-env", TASK])) == 1
    assert capsys.readouterr() == ("", f"{TASK}: {said}\n")


def test_no_cargo_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No cargo on PATH: red, naming it."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert launcher.ended(lambda: coverage_run.main(["rust-env", TASK])) == 1
    assert capsys.readouterr().err.startswith(f"{TASK}: cargo: ")


def test_no_rustc_is_named(
    stubs: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cargo with no rustc beside it: the digest's reason, by name."""
    (stubs / "rustc").unlink()
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}/nonexistent")
    assert launcher.ended(lambda: coverage_run.main(["rust-env", TASK])) == 1
    assert capsys.readouterr().err == (
        f"{TASK}: no rustc on PATH: a cargo cache or a measurement directory"
        " must name the compiler that fills it\n"
    )
