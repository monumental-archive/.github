"""A platform's test build is made once, and its shards run it (#3384, #4014).

The real cargo, nextest and cargo-llvm-cov on a scratch crate, `measured`
started as a task starts it: once as the gate's build row, which packs the
build, then as each shard's row, on a tree with nothing built and sources no
compiler takes. In the suite's own process,
tests/unit/test_shard_runner.py holds the commands.
"""

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import shard
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.measured import TASK, Measured

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

LAUNCHER = [sys.executable, "-I", str(repo_support.CANON), "measured"]
# Two unit tests, and one that starts the crate's own program by the path
# the build wrote into it: there only where the build is put back.
CRATE = {
    "Cargo.toml": (
        '[package]\nname = "alpha"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "src/lib.rs": "#[test]\nfn a() {}\n#[test]\nfn b() {}\n",
    "src/main.rs": "fn main() {}\n",
    "tests/program.rs": (
        "#[test]\nfn it_starts() {\n"
        '    let program = env!("CARGO_BIN_EXE_alpha");\n'
        "    let ended = std::process::Command::new(program).status();\n"
        "    assert!(ended.expect(program).success());\n}\n"
    ),
}
SUITE = ["alpha a", "alpha b", "alpha::program it_starts"]


@pytest.fixture
def row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Measured:
    """Give each row its own tree, run as the test task runs.

    Returns:
        The row's Measured.

    """
    as_task(TASK)
    return Measured(tmp_path, monkeypatch)


class Packed:
    """The scratch crate, built and packed, and its shards on runners of their own."""

    def __init__(self, row: Measured, *, floor: bool) -> None:
        """Pack the crate's build, as the gate's build row does.

        What the sources say afterwards no longer compiles, so a shard that
        built anything would end red.
        """
        self.tmp = row.tmp
        self.tree = row.plant(CRATE, floor=floor)
        self.reports = row.tmp / "reports"
        assert "Compiling alpha" in self.task("build")
        for name in ("src/lib.rs", "src/main.rs", "tests/program.rs"):
            (self.tree / name).write_text("not rust\n")

    def task(self, run: str, *words: str, **variables: str) -> str:
        """Run the test task's command, `words` after its own, and hold it green.

        No report is made, so the two llvm tools are named and never started,
        as in tests/repo/test_measured.py.

        Returns:
            What it said.

        """
        command = ["cargo", "nextest", "run", "--workspace", "--all-features"]
        done = subprocess.run(
            [*LAUNCHER, *command, *words],
            cwd=self.tree,
            env=support.environment(
                ORG_COVERAGE_RUN=str(self.tmp / run),
                ORG_SHARD_ARCHIVE=str(self.tmp / "build.tar.zst"),
                ORG_SHARD_REPORTS=str(self.reports),
                ORG_SHARD_TASK=TASK,
                LLVM_COV=support.tool("true"),
                LLVM_PROFDATA=support.tool("true"),
                **variables,
            ),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr
        return done.stderr

    def shard(self, k: int, *words: str, of: int = 2) -> str:
        """Run shard k on a runner of its own: the checkout, and no build.

        Returns:
            What it said.

        """
        shutil.rmtree(self.tree / "target")
        return self.task(f"shard-{k}", *words, ORG_SHARD=f"{k}/{of}")


@pytest.mark.parametrize("floor", [True, False], ids=["measured", "no floor"])
@pytest.mark.usefixtures("machine_pins")
def test_a_shard_handed_an_archive_starts_no_compiler_and_runs_its_share(
    row: Measured, *, floor: bool
) -> None:
    """Two shards of the packed build run the whole suite, each test once."""
    packed = Packed(row, floor=floor)
    for k in (1, 2):
        assert "Compiling" not in packed.shard(k)
    kept = shard.load(packed.reports)
    assert [doc["population"] for doc in kept] == [SUITE, SUITE]
    assert shard.union(kept, {TASK: 2}) == []


@pytest.mark.usefixtures("machine_pins")
def test_a_test_that_starts_its_packages_program_passes_from_the_archive(
    row: Measured,
) -> None:
    """The path the build wrote into the test is where the program is put back."""
    said = Packed(row, floor=True).shard(1, "-E", "binary(program)")
    assert "1 test run: 1 passed" in said


@pytest.mark.usefixtures("machine_pins")
def test_a_task_on_one_runner_runs_all_its_tests_from_the_archive(
    row: Measured,
) -> None:
    """Named 1/1, it packs nothing and starts no compiler (#4014)."""
    said = Packed(row, floor=True).shard(1, of=1)
    assert "Compiling" not in said
    assert "3 tests run: 3 passed" in said
