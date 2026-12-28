"""A split Rust test task is built once, and its shards run that build (#3384).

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

from belt import shard, shard_times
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


@pytest.mark.parametrize("floor", [True, False], ids=["measured", "no floor"])
def test_a_shard_handed_an_archive_starts_no_compiler_and_runs_its_share(
    row: Measured, *, floor: bool
) -> None:
    """Two shards of the packed build run the whole suite, each test once and timed.

    No report is made, so the two llvm tools are named and never started, as
    in tests/repo/test_measured.py.
    """
    tree = row.plant(CRATE, floor=floor)
    reports = row.tmp / "reports"

    def task(run: str, **variables: str) -> str:
        done = subprocess.run(
            [*LAUNCHER, "cargo", "nextest", "run", "--workspace", "--all-features"],
            cwd=tree,
            env=repo_support.environment(
                ORG_COVERAGE_RUN=str(row.tmp / run),
                ORG_SHARD_ARCHIVE=str(row.tmp / "build.tar.zst"),
                ORG_SHARD_REPORTS=str(reports),
                ORG_SHARD_TASK=TASK,
                ORG_TEST_TIMES=str(reports),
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

    assert "Compiling alpha" in task("build")
    # What the sources say no longer compiles, so a shard that built anything
    # would end red.
    for name in ("src/lib.rs", "src/main.rs", "tests/program.rs"):
        (tree / name).write_text("not rust\n")
    for k in (1, 2):
        # Each shard has a runner of its own: the checkout, and no build.
        shutil.rmtree(tree / "target")
        assert "Compiling" not in task(f"shard-{k}", ORG_SHARD=f"{k}/2")
    kept = shard.load(reports)
    assert [doc["population"] for doc in kept] == [SUITE, SUITE]
    assert shard.union(kept, {TASK: 2}) == []
    timed = shard_times.collect(reports)
    assert sorted(timed[shard_times.CPU]) == SUITE
