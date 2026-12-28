"""`measured` run by the launcher in a child (#1667).

What exec itself guarantees is read from the launcher run in a child,
the one way a task starts it: the launched process is the command, its
status and its signal, a call beside another in one run, a sharded `go
test`'s reader (#2664), and a repository that is not the canon. The
rows that call `measured.main` in process are
tests/unit/test_measured.py's.
"""

import os
import re
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, shard_times
from tests.repo import support as repo_support
from tests.support import sessions
from tests.support import shared as support
from tests.support.measured import CHILD_STATUS, TASK, Measured, Rust

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The belt's Python running the belt: the one way a task starts it.
LAUNCHER = [sys.executable, "-I", str(repo_support.CANON), "measured"]
# A test file in a repository that is not the canon, written as pytest
# documents it, and holding that nothing of the belt's is on its path
# (#2401, #2706).
DOCUMENTED_TESTS = """import importlib.util

import pytest


@pytest.fixture
def word() -> str:
    return "a"


{mark}def test_the_belt_is_not_on_the_path(word: str) -> None:
    assert word == "a"
    assert importlib.util.find_spec("belt") is None
"""


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the test task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Measured:
    """Give each row its own tree.

    Returns:
        The row's Measured.

    """
    return Measured(tmp_path, monkeypatch)


@pytest.fixture
def rust(row: Measured, rustc: support.Rustc, store: standins.Store) -> Rust:
    """Give each Rust row its tree and stubs.

    Returns:
        The row's Rust.

    """
    return Rust(row, rustc, store)


def test_a_command_is_found_on_its_environments_path(
    row: Measured, store: standins.Store
) -> None:
    """Run as its own: the program is the one the command's PATH names."""
    tree = row.plant(floor=False)
    bins = row.tmp / "bin"
    store.plant(bins / "suite", "#!/bin/sh\necho the suite\n")
    done = launched(tree, ["suite"], PATH=f"{bins}{os.pathsep}{os.environ['PATH']}")
    assert (done.returncode, done.stdout) == (0, "the suite\n"), done.stderr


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
        env=repo_support.environment(**env),
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_exit_status_is_the_commands(row: Measured) -> None:
    """Run as its own: the status comes back unchanged."""
    tree = row.plant(floor=False)
    done = launched(tree, ["sh", "-c", f"exit {CHILD_STATUS}"])
    assert done.returncode == CHILD_STATUS, done.stderr


def test_a_signal_is_the_commands(row: Measured) -> None:
    """A command killed by a signal is reported killed by that signal."""
    tree = row.plant(floor=False)
    done = launched(tree, ["sh", "-c", "kill -TERM $$"])
    assert done.returncode == -signal.SIGTERM, done.stderr


def test_the_launched_process_is_the_command(row: Measured) -> None:
    """Exec, not a child: the pid the command prints is the launcher's."""
    tree = row.plant(floor=False)
    call = subprocess.Popen(
        [*LAUNCHER, "sh", "-c", "echo $$"],
        cwd=tree,
        env=repo_support.environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = call.communicate(timeout=60)
    assert (call.returncode, out) == (0, f"{call.pid}\n"), err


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
        env=repo_support.environment(
            ORG_COVERAGE_RUN=str(row.run_dir), PYTHONPATH="src"
        ),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (done.returncode, done.stdout) == (0, "src"), done.stderr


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
def test_a_repository_that_is_not_the_canon_runs_under_the_belt_s_config(
    row: Measured, mark: str, status: int, said: str
) -> None:
    """The real pytest, no `-c` named: the belt's config reads, not its tree.

    The belt's `pytest.toml` registers no marker and is strict, so an
    unregistered one is pytest's usage error (exit 2): the config read
    is the belt's.
    """
    tree = row.plant(floor=False)
    (tree / "tests").mkdir()
    (tree / "tests" / "test_documented.py").write_text(
        DOCUMENTED_TESTS.format(mark=mark)
    )
    done = launched(tree, ["pytest", "tests"])
    assert done.returncode == status, done.stdout + done.stderr
    assert said in done.stdout


# A crate of two tests, for the real cargo and nextest (#3390).
CRATE = {
    "Cargo.toml": (
        '[package]\nname = "alpha"\nversion = "0.1.0"\nedition = "2024"\n'
        'publish = false\n[lib]\npath = "lib.rs"\n'
    ),
    "lib.rs": "#[test]\nfn a() {}\n#[test]\nfn b() {}\n",
}


def test_a_measured_shard_compiles_its_crate_once(row: Measured) -> None:
    """The real cargo, nextest and cargo-llvm-cov: the run finds the build (#3390).

    What cargo says while the tests are listed is the belt's to hold, so
    every `Compiling` on the row's own output is the run's. No report is
    made, so the two llvm tools are named and never started: with neither
    there, cargo-llvm-cov would install them.
    """
    tree = row.plant(CRATE)
    done = launched(
        tree,
        ["cargo", "nextest", "run"],
        ORG_SHARD="1/2",
        ORG_COVERAGE_RUN=str(row.run_dir),
        LLVM_COV=support.tool("true"),
        LLVM_PROFDATA=support.tool("true"),
    )
    assert done.returncode == 0, done.stderr
    assert "1 test run: 1 passed" in done.stderr
    assert "Compiling" not in done.stderr
    assert (row.run_dir / "rust").is_dir()


def test_a_run_whose_times_are_kept_leaves_each_tests(row: Measured) -> None:
    """The real nextest starts each test through `belt limited` (#3466).

    No listing leaves a line, and a test that sleeps took the clock's
    time and not the CPU's.
    """
    slow = "std::thread::sleep(std::time::Duration::from_millis(300));"
    tests = f"#[test]\nfn a() {{}}\n#[test]\nfn b() {{ {slow} }}\n"
    tree = row.plant(CRATE | {"lib.rs": tests}, floor=False)
    times = row.tmp / "times"
    done = launched(tree, ["cargo", "nextest", "run"], ORG_TEST_TIMES=str(times))
    assert done.returncode == 0, done.stderr
    kept = shard_times.collect(times)
    assert sorted(kept) == ["nextest:cpu", "nextest:wall"]
    assert sorted(kept["nextest:cpu"]) == ["alpha a", "alpha b"]
    assert kept["nextest:wall"]["alpha b"] >= 0.3
    assert 0 < kept["nextest:cpu"]["alpha b"] < 0.3


# One test that takes 2.5 GiB, over the mutation run's 2 GiB, and uses it.
HUNGRY = (
    "#[test]\nfn hungry() {\n"
    "    let held = std::hint::black_box(vec![1u8; 5 << 29]);\n"
    "    assert_eq!(held[held.len() - 1], 1);\n}\n"
)
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="only Linux has cgroups, and so a memory cap"
)


def hungry(row: Measured, *, adopts: bool) -> subprocess.CompletedProcess[str]:
    """Run the crate's one test as the gate's linux-x64 test row does.

    Returns:
        The run.

    """
    tree = row.plant(CRATE | {"lib.rs": HUNGRY}, floor=False)
    if adopts:
        (tree / ".cargo").mkdir()
        (tree / ".cargo" / "mutants.toml").touch()
        subprocess.run(["git", "add", ".cargo"], cwd=tree, check=True)
    return launched(
        tree,
        ["cargo", "nextest", "run"],
        ORG_TEST_CAP="true",
        **sessions.reachable(),
    )


@LINUX
def test_a_test_over_the_cap_is_red_in_the_test_job_said_by_the_caps_message(
    row: Measured,
) -> None:
    """In a tree that adopts Rust mutation, whose shards run none unmutated (#3466)."""
    done = hungry(row, adopts=True)
    assert done.returncode == 100, done.stderr
    assert re.search(
        r"belt limited: alpha-\w+: the memory cap of 2147483648 bytes ended a"
        r" process of it\n",
        done.stderr,
    )


@LINUX
def test_a_tree_that_does_not_adopt_it_starts_its_tests_under_no_cap(
    row: Measured,
) -> None:
    """The same test, in the same row of the gate (#3466)."""
    done = hungry(row, adopts=False)
    assert done.returncode == 0, done.stderr
    assert "1 test run: 1 passed" in done.stderr


def test_a_call_beside_the_first_waits_for_its_clean(rust: Rust) -> None:
    """Two calls in one run, side by side: both build after the clean (#2061).

    Two processes, as two test commands of one run are: the launcher in
    each, the second waiting on the first one's lock.
    """
    environ = repo_support.environment(
        ORG_COVERAGE_RUN=str(rust.row.tmp / "run"),
        PATH=os.environ["PATH"],
        STUB_LOG=str(rust.log),
        STUB_CLEAN_SECONDS="1",
        RUSTUP_TOOLCHAIN="stable",
    )
    calls = [
        subprocess.Popen(
            [*LAUNCHER, "cargo", "nextest", "run", f"--{name}"],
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
        assert lines.index(f"nextest run --{name}") > ended, lines


# A SHARDED `go test`'s READER (#2664): `measured` starts it beside go and
# becomes go; go's output passes through it to `measured`'s own standard
# output. A stand-in `go` lists two packages and prints the output a real
# `go test` printed (tests/testdata/SOURCE.md), then, where STUB_WAIT is
# set, its pid, and waits to be signalled.
GO_OUTPUT = (
    repo_support.CANON / "tests" / "testdata" / "shard-times" / "go-1.27.4-test.txt"
)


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


def sharded_go(row: Measured, store: standins.Store) -> dict[str, str]:
    """Plant a tree and a stand-in `go`, as shard 1/2 of a recording row.

    Returns:
        The environment the launcher runs under.

    """
    row.plant(floor=False)
    stubs = row.tmp / "bin"
    store.plant(stubs / "go", GO)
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


def test_a_sharded_go_tests_output_is_gos_byte_for_byte(
    row: Measured, store: standins.Store
) -> None:
    """Through the reader, unchanged; its file names each summary line."""
    env = sharded_go(row, store)
    done = subprocess.run(
        [*LAUNCHER, "go", "test", "./..."],
        cwd=row.tree,
        env=repo_support.environment(**env),
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == GO_OUTPUT.read_bytes()
    assert go_times(row) == {"ex/a": None, "ex/b": 0.552}


def test_a_signal_reaches_go_test_not_the_reader(
    row: Measured, store: standins.Store
) -> None:
    """SIGTERM to `measured`'s process: go dies of it; the reader reads on."""
    env = sharded_go(row, store) | {"STUB_WAIT": "1"}
    with subprocess.Popen(
        [*LAUNCHER, "go", "test", "./..."],
        cwd=row.tree,
        env=repo_support.environment(**env),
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
