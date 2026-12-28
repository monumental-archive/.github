"""test:pgrx's and coverage:check's own files, over a planted belt (#1656).

Each row runs a task's file in bash, in the planted tree of
tests/unit/test_pgrx_test.py, over a planted belt whose pgrx_env.py
and pgrx_postgres.py are stand-ins of the shape the in-process rows
give them: test:pgrx:major's file starts `belt pgrx-test --cell`, test:pgrx's
is run by tests/repo/test_pgrx_matrix.py, and coverage:check
leaves the extension to test:pgrx. The command's own rows, its skip
among them, are tests/unit/test_pgrx_test.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt.pgrx_postgres import PACKAGE
from tests.repo import support as repo_support
from tests.support.pgrx_test import (
    LABEL,
    MAJORS,
    Planted,
    stand_ins,
    suites,
)
from tests.support.shared import stand_in_digest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

# The stand-ins for pgrx_env.py and pgrx_postgres.py in the planted
# belt: `check` logs the majors it was asked for, and `major_env` adds
# each run's own major's mark to both flags, which the stub cargo logs,
# so a run that saw another major's would show it.
PGRX_ENV_STUB = """import os

FLAGS = ("BINDGEN_EXTRA_CLANG_ARGS", "CFLAGS")


def check(majors, env):
    with open(os.environ["PLANT_LOG"] + ".icu", "a") as out:
        out.write(f"icu-check [{majors}]\\n")
    return {}


def major_env(major, env):
    return {name: f"-Iicu-pg{major} {env.get(name, '')}" for name in FLAGS}
"""
PGRX_POSTGRES_STUB = """PACKAGE = "aqua:theseus-rs/postgresql-binaries"


def resolved(majors, text):
    return ["plan"]


def major_of(version):
    return int(version.partition(".")[0])
"""


class CoverageTasks:
    """The task files, run in bash over a planted belt and the planted tree."""

    def __init__(
        self,
        planted: Planted,
        *,
        belt: repo_support.Belt,
        env: support.Env,
        task_run: repo_support.TaskRunner,
    ) -> None:
        """Plant the belt and the environment a task is given."""
        self.planted = planted
        self.task_run = task_run
        self.belt = belt(
            planted.tmp / "belt",
            stubs={
                "belt/pgrx_env.py": PGRX_ENV_STUB,
                "belt/pgrx_postgres.py": PGRX_POSTGRES_STUB,
            },
        )
        self.env = env(ORG_BELT_DIR=str(self.belt)) | {
            "PATH": planted.env["PATH"],
            "ORG_PYTHON": sys.executable,
            "RUSTUP_TOOLCHAIN": "stable",
            "PLANT_LOG": str(planted.log),
            "PLANT_METADATA": str(planted.metadata),
            "ORG_COVERAGE_RUN": str(planted.run_dir),
        }

    def as_mise(self, task: str) -> dict[str, str]:
        """Give a body what mise gives it: its name and the planted belt's writer.

        Without BASH_ENV a body has no `org_tracked_has`, and a negated
        call that is not found reads as "absent" (#2013).

        Returns:
            MISE_TASK_NAME and BASH_ENV.

        """
        return {"MISE_TASK_NAME": task, "BASH_ENV": str(self.belt / "findings.sh")}

    def measured_run(self) -> dict[str, str]:
        """Leave what the test task's measured nextest run leaves (#1653).

        Returns:
            The run's directory, as the belt's `[env]` names it.

        """
        run = self.planted.tmp / "run"
        (run / "rust").mkdir(parents=True)
        stable = stand_in_digest()
        profiles = self.planted.tree / "target" / f"llvm-cov-target-{stable}"
        profiles.mkdir(parents=True)
        (profiles / "lab-1-1.profraw").touch()
        return {"ORG_COVERAGE_RUN": str(run)}

    def run_bash(
        self, argv: list[str], **env: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run bash in the planted tree.

        Returns:
            The finished process and the stubs' call log.

        """
        done = subprocess.run(
            ["bash", *argv],
            cwd=self.planted.tree,
            env=self.env | env,
            capture_output=True,
            text=True,
        )
        return done, self.planted.log.read_text().splitlines()


@pytest.fixture
def bins(tmp_path: Path, store: standins.Store, rustc: support.Rustc) -> Path:
    """Give each row the commands test:pgrx starts.

    Returns:
        The directory they are planted in.

    """
    return stand_ins(tmp_path / "bin", store, rustc)


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    bins: Path,
) -> Planted:
    """Give each row its own planted tree.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, capfd, env=env, bins=bins)


@pytest.fixture
def coverage_tasks(
    planted: Planted,
    belt: repo_support.Belt,
    env: support.Env,
    task_run: repo_support.TaskRunner,
) -> CoverageTasks:
    """Give each row its own CoverageTasks.

    Returns:
        The row's CoverageTasks.

    """
    return CoverageTasks(planted, belt=belt, env=env, task_run=task_run)


def test_the_task_file_starts_the_command(coverage_tasks: CoverageTasks) -> None:
    """A tracked manifest: the cell's one start, `belt pgrx-test --cell`."""
    task = coverage_tasks.task_run("test:pgrx:major")
    done, log = coverage_tasks.run_bash(
        task.argv[1:], MISE_TASK_MATRIX=f"{PACKAGE}@18.7.0", **task.env
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(f"{LABEL}: 1 suite run: crates/lab-pg(pg18)\n")
    assert len(suites(log)) == 1


def test_check_runs_no_suite_names_the_legs_and_excludes_the_crate(
    coverage_tasks: CoverageTasks,
) -> None:
    """Zero suite runs, both majors named, lab-pg's files out of the report."""
    coverage_tasks.planted.floor()
    done, log = coverage_tasks.run_bash(
        [str(repo_support.task_file("coverage:check"))],
        PLANT_LF="10",
        PLANT_LH="9",
        **coverage_tasks.as_mise("coverage:check"),
        **coverage_tasks.measured_run(),
    )
    assert done.returncode == 0, done.stderr
    assert suites(log) == []
    for major in MAJORS:
        assert (
            f"coverage:check: pgrx-pg{major}: measured and held by test:pgrx"
            in done.stderr
        )
    (report,) = [ln for ln in log if ln.startswith("cargo llvm-cov report")]
    assert report.startswith(
        "cargo llvm-cov report --remap-path-prefix"
        " --ignore-filename-regex ^crates/lab-pg/ --lcov"
    ), report
    built = [ln for ln in log if ln.startswith("cargo llvm-cov --workspace")]
    assert built == []
    assert "coverage:check: rust leg holds its floor 80.0 (90%)" in done.stdout


def test_coverage_exclude_naming_the_extension_is_refused(
    coverage_tasks: CoverageTasks,
) -> None:
    """The removed variable is refused whatever it names (#1653)."""
    coverage_tasks.planted.floor()
    done, _ = coverage_tasks.run_bash(
        [str(repo_support.task_file("coverage:check"))],
        COVERAGE_EXCLUDE="lab-pg",
        **coverage_tasks.as_mise("coverage:check"),
    )
    assert done.returncode == 1
    assert (
        "coverage:check: COVERAGE_EXCLUDE is set (lab-pg) — it is removed (#1653):\n"
    ) in done.stderr
