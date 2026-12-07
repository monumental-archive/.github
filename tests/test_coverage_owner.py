"""Rows for coverage_owner.py, a run's claim on its build directory (#2062).

A row per branch of `claim`: no file, this run's own claim, a dead
pid's run, a missing gate-named run, a live other run, and two
claimants racing for one empty directory. The claim's cache directory
tag (#2070): a new directory, a restored untagged one, a valid tag
kept. And `clean`: a cargo-llvm-cov that reports a refused `cargo
clean` as a warning is red, one that cleaned is not.
"""

import os
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_owner, findings, launcher
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The status the stub cargo-llvm-cov's `failed` mode exits with.
LLVM_COV_FAILED = 3

# What cargo 1.97.1 wrote into a target directory it created, read off
# a real build (#2070); the claim must leave the same bytes.
CARGO_TAG = (
    "Signature: 8a477f597d28d172789f06886806bc55\n"
    "# This file is a cache directory tag created by cargo.\n"
    "# For information about cache directory tags see https://bford.info/cachedir/\n"
)
# The build directory a `clean` row names; cargo is handed it.
TARGET = "/work/target/llvm-cov-target-0123"
# A stand-in cargo answering `llvm-cov clean` as cargo-llvm-cov 0.9.1
# does over a directory cargo refuses (edtf run 45197553295): the
# failed cargo as a warning, its own status 0. STUB_CLEAN says how.
CARGO = """#!/usr/bin/env bash
echo "$* | CARGO_TARGET_DIR=${CARGO_TARGET_DIR}" >> "${STUB_LOG}"
dir=${CARGO_TARGET_DIR}
case "${STUB_CLEAN}" in
  refused)
    echo "warning: process didn't exit successfully:" \\
      "\\`cargo clean --target-dir ${dir}\\` (exit status: 101)" >&2
    echo "--- stderr" >&2
    echo "error: cannot clean \\`${dir}\\`:" \\
      "missing or invalid \\`CACHEDIR.TAG\\` file" >&2
    ;;
  failed) exit 3 ;;
  *) ;;
esac
"""


def dead_pid() -> int:
    """Start a process and wait for it to end.

    Returns:
        A pid no process holds any more.

    """
    done = subprocess.run(
        ["sh", "-c", "echo $$"], capture_output=True, text=True, check=True
    )
    return int(done.stdout)


@fixture
def _as_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run `claim` under the task the belt runs it in."""
    monkeypatch.setenv("MISE_TASK_NAME", "test")


def owner(target: Path) -> str:
    """Read the claim a build directory records.

    Returns:
        The run directory the owner file names.

    """
    return (target / coverage_owner.OWNER).read_text()


class ClaimState:
    """A row per branch of `claim`."""

    def __init__(self, tmp_path: Path) -> None:
        """Make a temporary directory for the build directory and the runs."""
        self.tmp = Path(str(tmp_path)).resolve()
        self.target = self.tmp / "target" / "llvm-cov-target-0123"
        self.run_dir = self.tmp / "mine"
        self.run_dir.mkdir()

    def plant(self, held: Path) -> None:
        """Record `held` as the build directory's owner."""
        self.target.mkdir(parents=True)
        (self.target / coverage_owner.OWNER).write_text(f"{held}\n")


@fixture
def claim_state(tmp_path: Path) -> ClaimState:
    """Give each row its own ClaimState.

    Returns:
        The row's ClaimState.

    """
    return ClaimState(tmp_path)


@pytest.mark.usefixtures("_as_test")
def test_no_file_writes_this_run(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """No claim yet, and no directory: made, and claimed for this run."""
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert not err
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_this_runs_own_claim_is_kept(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """A second call in the same run finds its own claim: 0."""
    claim_state.plant(claim_state.run_dir)
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_dead_pids_run_is_taken_over(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """`org-coverage-<pid>` present, its pid gone: not live, taken over."""
    dead = claim_state.tmp / f"org-coverage-{dead_pid()}"
    dead.mkdir()
    claim_state.plant(dead)
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_missing_gate_named_run_is_taken_over(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """A gate-named run whose directory is gone: not live, taken over."""
    claim_state.plant(claim_state.tmp / "coverage-run")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_live_other_run_is_refused_by_name(
    claim_state: ClaimState,
    alive: subprocess.Popen[bytes],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A live pid, its directory present: one finding, 1, the claim kept (#2675)."""
    other = claim_state.tmp / f"org-coverage-{alive.pid}"
    other.mkdir()
    claim_state.plant(other)
    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setattr(findings, "_count", [0])
    status = launcher.launch([
        "coverage-owner",
        "claim",
        str(claim_state.target),
        str(claim_state.run_dir),
    ])
    _out, err = capfd.readouterr()
    assert status == 1
    assert (
        f"test: {claim_state.target} is being measured by another run ({other});"
        " wait for it to finish\n"
    ) == err
    assert findings.written() == 1
    assert f"{other}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_present_gate_named_run_is_live(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """Any other name is live while its directory exists."""
    other = claim_state.tmp / "coverage-run"
    other.mkdir()
    claim_state.plant(other)
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert f"another run ({other})" in err


def test_two_concurrent_claimants_one_wins(claim_state: ClaimState) -> None:
    """Claimants started side by side on one empty directory: exactly one."""
    runs = [claim_state.tmp / f"run-{n}" for n in range(8)]
    for run in runs:
        run.mkdir()
    with ThreadPoolExecutor(max_workers=len(runs)) as pool:
        held = list(
            pool.map(
                lambda run: coverage_owner.claim(claim_state.target, str(run)), runs
            )
        )
    won = [run for run, by in zip(runs, held, strict=True) if by is None]
    assert len(won) == 1, held
    winner = won[0]
    assert f"{winner}\n" == owner(claim_state.target)


class Tag:
    """Cargo refuses to clean a directory with no tag: the claim leaves one."""

    def __init__(self, tmp_path: Path) -> None:
        """Make a temporary directory for the build directory and the run."""
        self.tmp = Path(str(tmp_path)).resolve()
        self.target = self.tmp / "target" / "llvm-cov-target-0123"
        self.run_dir = self.tmp / "mine"
        self.run_dir.mkdir()

    def tag(self) -> str:
        """Read the build directory's cache directory tag.

        Returns:
            Its text.

        """
        return (self.target / coverage_owner.TAG).read_text()


@fixture
def tag_state(tmp_path: Path) -> Tag:
    """Give each row its own Tag.

    Returns:
        The row's Tag.

    """
    return Tag(tmp_path)


@pytest.mark.usefixtures("_as_test")
def test_a_new_directory_carries_cargos_tag(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """The planted row: on main the claim made the directory untagged."""
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_restored_untagged_directory_is_tagged(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """A cache saved by main's claim holds the directory with no tag."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / "stale").write_text("from an earlier build\n")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert tag_state.tag() == CARGO_TAG
    assert (tag_state.target / "stale").exists()


@pytest.mark.usefixtures("_as_test")
def test_an_invalid_tag_is_replaced(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tag with the wrong signature is what cargo calls invalid."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.TAG).write_text("Signature: wrong\n")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_valid_tag_is_kept(tag_state: Tag, capfd: pytest.CaptureFixture[str]) -> None:
    """Cargo's own tag, whatever its comments say, is left as it is."""
    tag_state.target.mkdir(parents=True)
    mine = "Signature: 8a477f597d28d172789f06886806bc55\n# written by cargo\n"
    (tag_state.target / coverage_owner.TAG).write_text(mine)
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert mine == tag_state.tag()


@pytest.mark.usefixtures("_as_test")
def test_a_tag_that_is_not_utf8_is_replaced(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes no text decodes are no signature, and never stop the claim."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.TAG).write_bytes(b"\xff\xfe\n")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_refusal_writes_no_tag(
    tag_state: Tag,
    alive: subprocess.Popen[bytes],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Another live run's directory is left exactly as it holds it."""
    other = tag_state.tmp / f"org-coverage-{alive.pid}"
    other.mkdir()
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.OWNER).write_text(f"{other}\n")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(tag_state.target),
            str(tag_state.run_dir),
        ])
    )
    _out, _err = capfd.readouterr()
    assert status == 1
    assert not (tag_state.target / coverage_owner.TAG).exists()


@fixture
def cargo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """Stand a cargo in for `clean`, answering as a row tells it.

    Returns:
        A function that makes the stand-in answer `how` and returns the
        log of its calls.

    """
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "cargo").write_text(CARGO)
    (stubs / "cargo").chmod(0o755)
    log = tmp_path / "cargo.log"
    for name, value in {
        "MISE_TASK_NAME": "test",
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(log),
    }.items():
        monkeypatch.setenv(name, value)

    def answer(how: str) -> Path:
        monkeypatch.setenv("STUB_CLEAN", how)
        return log

    return answer


def logged(log: Path) -> list[str]:
    """Read the stand-in cargo's calls.

    Returns:
        One argument line per call, in order.

    """
    return log.read_text().splitlines() if log.exists() else []


# `clean` is red when cargo-llvm-cov did not clean (#2070), and cleans
# the directory it is named, whatever the environment says (#2191).
def test_a_clean_that_ran_is_green(
    cargo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing reported: 0, and the workspace clean was the call."""
    log = cargo("ok")
    monkeypatch.setenv("CARGO_TARGET_DIR", "/elsewhere")
    status = launcher.ended(lambda: coverage_owner.main(["clean", TARGET]))
    _out, err = capfd.readouterr()
    calls = logged(log)
    assert status == 0, err
    assert not err
    expected: list[str] = [f"llvm-cov clean --workspace | CARGO_TARGET_DIR={TARGET}"]
    assert expected == calls


def test_a_refused_clean_is_red_by_name(
    cargo: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """The planted row: cargo-llvm-cov exits 0 over a refused clean."""
    cargo("refused")
    status = launcher.ended(lambda: coverage_owner.main(["clean", TARGET]))
    _out, err = capfd.readouterr()
    assert status == 1
    assert "missing or invalid `CACHEDIR.TAG` file\n" in err
    assert (
        "test: the workspace clean of /work/target/llvm-cov-target-0123 did"
        " not happen — its old executables would join the figure with zero"
        " hits (#2061): cargo-llvm-cov reported the failure above as a"
        " warning\n"
    ) in err


def test_a_failed_cargo_llvm_cov_is_its_status(
    cargo: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """cargo-llvm-cov's own failure is passed through unchanged."""
    cargo("failed")
    status = launcher.ended(lambda: coverage_owner.main(["clean", TARGET]))
    _out, _err = capfd.readouterr()
    assert status == LLVM_COV_FAILED


# The sweep's liveness rule, read directly.
def test_a_pid_another_user_holds_is_live() -> None:
    """Pid 1, not ours to signal, is live, as `ps -p` reads it."""
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "org-coverage-1"
        run.mkdir()
        assert coverage_owner.live(str(run))


def test_no_run_named_is_not_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty name is no run, never the directory it is read from (#1872).

    Fails before #1872, when `Path("")` read as `.` and so as live.
    """
    monkeypatch.chdir(tmp_path)
    assert not coverage_owner.live("")


@pytest.mark.usefixtures("_as_test")
def test_an_empty_claim_is_taken_over(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """An owner file naming no run: not live, claimed for this run."""
    claim_state.target.mkdir(parents=True)
    (claim_state.target / coverage_owner.OWNER).write_text("\n")
    status = launcher.ended(
        lambda: coverage_owner.main([
            "claim",
            str(claim_state.target),
            str(claim_state.run_dir),
        ])
    )
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


def test_liveness_is_asked_without_a_signal(
    tmp_path: Path, alive: subprocess.Popen[bytes]
) -> None:
    """Asking leaves the process as it was: it ends by the row's own signal."""
    run = tmp_path / f"org-coverage-{alive.pid}"
    run.mkdir()
    assert coverage_owner.live(str(run))
    alive.terminate()
    assert alive.wait() == -signal.SIGTERM


@pytest.mark.usefixtures("_as_test")
def test_a_claim_that_cannot_be_made_is_red_by_name(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """A build directory under a file: the reason named, and 1."""
    blocker = claim_state.tmp / "file"
    blocker.write_text("")
    target = blocker / "target"
    status = launcher.ended(
        lambda: coverage_owner.main(["claim", str(target), str(claim_state.run_dir)])
    )
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            f"test: could not claim {target}: [Errno 20] Not a directory: '{target}'\n",
        ),
    )


def test_clean_names_the_directory_as_a_path(
    cargo: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """A trailing slash is the same directory: cargo is handed it bare."""
    log = cargo("ok")
    status = launcher.ended(lambda: coverage_owner.main(["clean", f"{TARGET}/"]))
    _out, err = capfd.readouterr()
    assert status == 0, err
    expected: list[str] = [f"llvm-cov clean --workspace | CARGO_TARGET_DIR={TARGET}"]
    assert expected == logged(log)


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            ["--help"],
            "usage: belt coverage-owner [-h] {claim,clean} ..."
            " Claim a coverage build directory for one measurement run (#2062)."
            " positional arguments: {claim,clean}"
            " claim claim a build directory for a run"
            " clean clean the workspace out of a build directory"
            " options: -h, --help show this help message and exit",
            id="command",
        ),
        pytest.param(
            ["claim", "--help"],
            "usage: belt coverage-owner claim [-h] target run"
            " positional arguments:"
            " target the build directory measured into"
            " run this run's directory (ORG_COVERAGE_RUN)"
            " options: -h, --help show this help message and exit",
            id="claim",
        ),
        pytest.param(
            ["clean", "--help"],
            "usage: belt coverage-owner clean [-h] target"
            " positional arguments:"
            " target the build directory measured into"
            " options: -h, --help show this help message and exit",
            id="clean",
        ),
    ],
)
def test_help_names_each_command(
    argv: list[str], said: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its prog, its description, and each subcommand's own (#1872)."""
    with pytest.raises(SystemExit) as ended:
        coverage_owner.main(argv)
    assert ended.value.code == 0
    assert " ".join(capfd.readouterr().out.split()) == said


def test_a_command_is_required(capfd: pytest.CaptureFixture[str]) -> None:
    """No subcommand is argparse's usage exit, never a claim."""
    with pytest.raises(SystemExit) as ended:
        coverage_owner.main([])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr().err.endswith(
        "error: the following arguments are required: command\n"
    )
