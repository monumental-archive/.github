"""Rows for coverage_run.py: the sweep and the Rust environment (#1667, #1653).

The sweep's rows plant run directories beside one another; the Rust
rows call `rust_env` with a stand-in cargo and rustc first on PATH, the
cargo answering as cargo-llvm-cov 0.9.1 does.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from belt import coverage_run, findings, launcher
from tests.support import shared as support
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable
    from pathlib import Path

TASK = "coverage:check"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the reading task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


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
            "usage: belt coverage-run [-h] {sweep} ..."
            " The run's measurement directory, its sweep, and the Rust environment."
            " positional arguments: {sweep}"
            " sweep remove the run directories of runs gone"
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
    """No subcommand is argparse's usage exit, never a sweep."""
    with pytest.raises(SystemExit) as ended:
        coverage_run.main([])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr().err.endswith(
        "error: the following arguments are required: command\n"
    )


# The Rust environment, cargo's answers told by the row.
CARGO = """#!/bin/sh
case "$1 ${2:-}" in
  "metadata --no-deps")
    [ -n "${STUB_METADATA_FAILS:-}" ] && exit 101
    printf '%s\\n' "${STUB_METADATA}"
    ;;
  "llvm-cov show-env")
    [ -n "${STUB_SHOW_ENV_FAILS:-}" ] && exit 101
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/a b-%p.profraw'"
    echo "RUSTFLAGS=\\"-C instrument-coverage --cfg=coverage\\""
    echo ""
    ;;
esac
"""


@pytest.fixture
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
    monkeypatch.setenv("STUB_METADATA", '{"target_directory": "/t/target"}')
    return tmp_path


def refused(subject: str = "") -> tuple[str, int]:
    """Ask for the environment, which the row's cargo or rustc refuses.

    Returns:
        The finding as it is written, and the status it ends with.

    """
    with pytest.raises(findings.RefusedError) as raised:
        coverage_run.rust_env(subject=subject)
    return raised.value.said(), raised.value.status


@pytest.mark.usefixtures("stubs")
def test_the_target_directory_comes_first_then_show_env() -> None:
    """In the order the mechanism needs, each value as the shell reads it."""
    target = f"/t/target/llvm-cov-target-{support.stand_in_digest()}"
    assert list(coverage_run.rust_env().items()) == [
        ("CARGO_TARGET_DIR", target),
        ("LLVM_PROFILE_FILE", f"{target}/a b-%p.profraw"),
        ("RUSTFLAGS", "-C instrument-coverage --cfg=coverage"),
    ]


@pytest.mark.usefixtures("stubs")
def test_a_failing_show_env_is_refused_with_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo's own failure: the command named, its status kept."""
    monkeypatch.setenv("STUB_SHOW_ENV_FAILS", "1")
    assert refused() == (
        f"{TASK}: cargo llvm-cov show-env --sh exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )


@pytest.mark.usefixtures("stubs")
def test_a_failing_workspace_read_is_raised_with_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo's status rides the refusal to the launcher (#2444)."""
    monkeypatch.setenv("STUB_METADATA_FAILS", "1")
    assert refused() == (
        f"{TASK}: {support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )


@pytest.mark.usefixtures("stubs")
def test_a_metadata_that_is_no_object_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """A metadata answer that is not an object: the read's refusal and 1."""
    monkeypatch.setenv("STUB_METADATA", "[]")
    assert refused() == (f"{TASK}: cargo metadata is not a JSON object", 1)


@pytest.mark.usefixtures("stubs")
@pytest.mark.parametrize(
    ("metadata", "said"),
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
    ids=["number", "absent", "empty"],
)
def test_a_target_directory_that_is_no_path_is_refused(
    metadata: str, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused under the subject the caller names (#2675).

    Not a string, by the reader's reason (#1676), or empty.
    """
    monkeypatch.setenv("STUB_METADATA", metadata)
    assert refused("rust") == (f"{TASK}: rust: {said}", 1)


@pytest.mark.usefixtures("stubs")
def test_a_caller_that_names_no_subject_gets_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`measured` names none: the refusal begins with the task alone."""
    monkeypatch.setenv("STUB_METADATA", '{"target_directory": ""}')
    with pytest.raises(findings.RefusedError) as raised:
        coverage_run.rust_env()
    assert not raised.value.subject


def test_no_cargo_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No cargo on PATH: red, naming it."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert refused() == (
        f"{TASK}: cargo: [Errno 2] No such file or directory: 'cargo'",
        1,
    )


def test_no_rustc_is_named(stubs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cargo with no rustc beside it: the digest's reason, by name."""
    (stubs / "rustc").unlink()
    monkeypatch.setenv("PATH", str(stubs))
    assert refused() == (
        (
            f"{TASK}: no rustc on PATH: a cargo cache or a measurement directory"
            " must name the compiler that fills it"
        ),
        1,
    )


def test_a_rustc_that_cannot_start_is_named(
    stubs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rustc whose interpreter is gone: the system's reason, by name."""
    (stubs / "rustc").write_text(f"#!{stubs}/gone\n")
    monkeypatch.setenv("PATH", str(stubs))
    assert refused() == (f"{TASK}: [Errno 2] No such file or directory: 'rustc'", 1)
