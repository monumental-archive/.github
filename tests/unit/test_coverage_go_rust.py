"""The coverage tasks' Rust leg, measured in this process (#1653).

Split out of test_coverage_tasks.py so the gate's test shards can run
it beside the rest (#2049); the stand-ins are tests/support's.

The Rust leg measured from the one test run, beside Go's, and the
guards on the Rust leg. The rows that run coverage:check's task under
a real mise are tests/repo/test_coverage_go_rust.py's.
"""

import json
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt.tree import MISE as BELT
from tests.support.coverage_go_rust import CARGO, RUSTUP
from tests.support.coverage_tasks import (
    GO,
    Measured,
    init_tree,
    measure_in,
)
from tests.support.shared import stand_in_digest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


# llvm-tools first, then a listing past a pipe buffer: a probe that stops
# at the first line closes the pipe on a rustup still writing (#1637).
RUSTUP_LONG = """\
#!/usr/bin/env bash
echo "llvm-tools-stub"
head -c 200000 /dev/zero | tr '\\0' '\\n'
"""


def profiles_dir(tree: Path) -> Path:
    """Name the directory a measured nextest run leaves its profiles in.

    Returns:
        The tree's target directory for the stand-in `rustc` the Rust
        rows run beside, under the `stable` toolchain they set (#1877).

    """
    return tree / "target" / f"llvm-cov-target-{stand_in_digest()}" / "target"


def plant_rust_run(tree: Path, run: Path) -> None:
    """Leave what a measured nextest run leaves: the run's marker, one profile."""
    (run / "rust").mkdir(parents=True)
    profiles = profiles_dir(tree)
    profiles.mkdir(parents=True)
    (profiles / "tree-1-1.profraw").write_text("")


@dataclass(frozen=True)
class Bench:
    """A Rust tree's directory, its stand-ins, and what measures it."""

    tmp: Path
    stubs: Path
    env: support.Env
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]

    def measure(self, label: str, tracked: tuple[str, ...], **facts: str) -> Measured:
        """Track the planted tree and measure it, `facts` told to the stand-ins.

        Returns:
            The finished measurement, reported as `label`'s.

        """
        tree = self.tmp / "tree"
        environ = self.env()
        environ |= {
            "ORG_BELT_DIR": str(BELT),
            "ORG_COVERAGE_RUN": str(self.tmp / "run"),
            "ORG_COVERAGE_REPORTS": str(self.tmp / "reports"),
            "RUSTUP_TOOLCHAIN": "stable",
            "PATH": f"{self.stubs}{os.pathsep}{environ['PATH']}",
            "STUB_DIR": str(self.tmp),
            **facts,
        }
        init_tree(tree, environ, [*tracked], commit=False)
        return measure_in(
            tree,
            environ,
            [label, "all"],
            monkeypatch=self.monkeypatch,
            capfd=self.capfd,
        )


@pytest.fixture
def stubs(tmp_path: Path, store: standins.Store, rustc: support.Rustc) -> Path:
    """Plant the Rust leg's stand-ins: rustup, cargo and rustc.

    Returns:
        Their directory.

    """
    folder = tmp_path / "stubs"
    store.plant(folder / "rustup", RUSTUP)
    store.plant(folder / "cargo", CARGO)
    rustc(folder)
    return folder


@pytest.fixture
def bench(
    tmp_path: Path,
    stubs: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Bench:
    """Plant a Rust tree over the run a measured nextest leaves.

    Returns:
        The row's Bench.

    """
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "Cargo.toml").write_text("[workspace]\n")
    plant_rust_run(tree, tmp_path / "run")
    return Bench(tmp_path, stubs, env, monkeypatch, capfd)


def test_a_rust_tree_measures_the_rust_leg(bench: Bench) -> None:
    """A tree tracking Cargo.toml alone: its one line, and its report."""
    assert_rust_leg_measured(bench)


def test_llvm_tools_ahead_of_a_long_listing_is_found(
    bench: Bench, store: standins.Store
) -> None:
    """`llvm-tools…` first, then 200 kB: the leg measures (#1637).

    On main the probe stopped at the first line and the leg reported
    the component missing.
    """
    store.plant(bench.stubs / "rustup", RUSTUP_LONG)
    assert_rust_leg_measured(bench)


def assert_rust_leg_measured(bench: Bench) -> None:
    """Measure the Rust tree and require its number and its report."""
    done = bench.measure(
        "coverage:test", ("Cargo.toml",), STUB_FILES="a.rs:13:8 b.rs:0:0"
    )
    assert done.returncode == 0, done.stderr
    # 8 of 13 lines, summed over every file: the report it wrote.
    assert done.stdout == "rust 61.53846153846154\n"
    assert (bench.tmp / "reports" / "lcov.info").is_file()


def test_a_go_and_rust_tree_measures_both_legs(
    bench: Bench, store: standins.Store
) -> None:
    """Every tracked language runs its leg, not the first one (#471).

    A mixed repository once took the Rust leg alone and reported the
    floor held over a Go module nothing had measured.
    """
    store.plant(bench.stubs / "go", GO)
    (bench.tmp / "tree" / "go.mod").write_text("module example.com/x\n")
    done = bench.measure(
        "coverage:test",
        ("Cargo.toml", "go.mod"),
        STUB_FILES="a.rs:200:123",
        STUB_GO="93.0",
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "go 93.0\nrust 61.5\n"


# The rust leg's own guards, each by its message (#1653).
NO_RUN = (
    "coverage:check: the test task ran no measured Rust — its test command"
    ' runs\n  `cargo nextest run` through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
    ' "${ORG_CANON_DIR:?}" measured (#1653), or no suite ran'
    " under mise\n"
)


def leg(
    bench: Bench, metadata: dict[str, object] | None = None
) -> tuple[Measured, list[str]]:
    """Check the Rust tree over its planted run and stand-in cargo.

    `metadata` is the packages `cargo metadata` reports.

    Returns:
        The finished measurement, and the stand-in cargo's calls.

    """
    facts = {"STUB_FILES": "src/lib.rs:10:0 crates/core/src/lib.rs:10:9"}
    if metadata is not None:
        reported = bench.tmp / "metadata.json"
        reported.write_text(json.dumps(metadata))
        facts["STUB_METADATA"] = str(reported)
    done = bench.measure("coverage:check", ("Cargo.toml",), **facts)
    log = bench.tmp / "cargo.log"
    return done, log.read_text().splitlines() if log.exists() else []


def test_an_earlier_runs_profiles_without_this_runs_marker_are_refused(
    bench: Bench,
) -> None:
    """Profiles on disk, but `measured` made no marker in this run."""
    (bench.tmp / "run" / "rust").rmdir()
    done, calls = leg(bench)
    assert done.returncode == 1, done.stderr
    assert not done.stdout
    assert NO_RUN in done.stderr
    reports = [c for c in calls if "report" in c]
    assert reports == []


def test_this_runs_marker_without_a_profile_is_refused(
    bench: Bench,
) -> None:
    """`measured` ran, the suite wrote nothing: the same refusal."""
    (profiles_dir(bench.tmp / "tree") / "tree-1-1.profraw").unlink()
    done, calls = leg(bench)
    assert done.returncode == 1, done.stderr
    assert not done.stdout
    assert NO_RUN in done.stderr
    reports = [c for c in calls if "report" in c]
    assert reports == []


def test_a_root_package_extension_leaves_its_own_targets(
    bench: Bench,
) -> None:
    """The extension at the workspace root: its targets go, a member stays."""
    root_ext = {
        "packages": [
            {
                "id": "path+file://<root>#ext@1.0.0",
                "name": "ext",
                "version": "1.0.0",
                "publish": None,
                "dependencies": [{"name": "pgrx"}],
                "features": {"default": [], "pg18": ["pgrx/pg18"]},
                "targets": [{"kind": ["lib"], "crate_types": ["lib"]}],
                "manifest_path": "<root>/Cargo.toml",
            },
        ],
        "workspace_members": ["path+file://<root>#ext@1.0.0"],
    }
    done, calls = leg(bench, metadata=root_ext)
    assert done.returncode == 0, done.stderr
    # crates/core's 9 of 10; the root's src/lib.rs (none hit) left out.
    assert done.stdout == "rust 90\n"
    (report,) = [c for c in calls if "llvm-cov report" in c]
    assert re.search(
        r"^llvm-cov report --remap-path-prefix --ignore-filename-regex"
        r" \^\(src\|tests\|benches\|examples\)/\|\^build\\\.rs\$ ",
        report,
    )


# A Go toolchain for the rows below, enough to follow the mechanism: `go
# test` records the GOFLAGS it was given, then starts a planted test
# binary through the `-exec` program GOFLAGS names, with the leading
# arguments go 1.27.4 hands one; `tool covdata` writes the merged
# profile, `tool cover` the planted total. STUB_GO_FAIL fails the suite
# after it ran.
