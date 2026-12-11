"""The coverage tasks' Rust leg, measured in this process (#1653).

Split out of test_coverage_tasks.py so the gate's test shards can run
it beside the rest (#2049); the planted trees and stubs are that
file's, imported from it.

The Rust leg measured from the one test run, beside Go's, and the
guards on the Rust leg. The rows that run coverage:check's task under
a real mise are tests/repo/test_coverage_go_rust.py's.
"""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, Unpack

from belt import gate_cache_key
from belt.tree import MISE as BELT
from tests import support
from tests.unit.test_coverage_tasks import (
    GO,
    Measured,
    init_tree,
    measure_in,
)

if TYPE_CHECKING:
    import pytest

# The Rust leg's tools: rustup asserting llvm-tools, and cargo answering
# the workspace read (no pgrx crate) and the measurement.
RUSTUP = """\
#!/usr/bin/env bash
echo "llvm-tools-stub"
"""

# llvm-tools first, then a listing past a pipe buffer: a probe that stops
# at the first line closes the pipe on a rustup still writing (#1637).
RUSTUP_LONG = """\
#!/usr/bin/env bash
echo "llvm-tools-stub"
head -c 200000 /dev/zero | tr '\\0' '\\n'
"""

# A stand-in cargo, enough to follow the Rust leg (#1653). It logs each
# call to STUB_DIR/cargo.log; answers `metadata` with the planted tree as
# workspace root and target (STUB_METADATA, a file, replaces the
# packages, `<root>` read as the root); `llvm-cov show-env` as
# cargo-llvm-cov 0.9.1 does, the profile path under the CARGO_TARGET_DIR
# it is given; `test` writes one
# profile there when instrumented, or fails with STUB_CARGO_FAIL; and
# `llvm-cov report` writes lcov for each `file:found:hit` in STUB_FILES
# whose absolute path no `--ignore-filename-regex` matches, as the real
# report leaves such a file out.
CARGO = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/cargo.log"
out=""
ignore=()
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[i]}" in
    --output-path) out=${args[i + 1]} ;;
    --ignore-filename-regex) ignore+=("${args[i + 1]}") ;;
    *) ;;
  esac
done
case "$1 ${2:-}" in
  "metadata --no-deps")
    packages='{"packages": [], "workspace_members": []}'
    if [[ -n ${STUB_METADATA:-} ]]; then
      packages=$(sed "s|<root>|${PWD}|g" "${STUB_METADATA}")
    fi
    jq -c --arg root "${PWD}" \\
      '. + {target_directory: ($root + "/target"), workspace_root: $root}' \\
      <<< "${packages}"
    ;;
  "llvm-cov show-env")
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/tree-%p-%8m.profraw'"
    echo "export RUSTC_WRAPPER=/stub/cargo-llvm-cov"
    echo "export CARGO_LLVM_COV_TARGET_DIR='${CARGO_TARGET_DIR}'"
    ;;
  "llvm-cov clean") rm -f "${CARGO_TARGET_DIR}"/*.profraw ;;
  "llvm-cov report")
    : > "${out}"
    for record in ${STUB_FILES}; do
      IFS=: read -r file found hit <<< "${record}"
      for one in ${ignore[@]+"${ignore[@]}"}; do
        [[ ! ${PWD}/${file} =~ ${one} ]] || continue 2
      done
      printf 'SF:%s\\nLF:%s\\nLH:%s\\nend_of_record\\n' \\
        "${PWD}/${file}" "${found}" "${hit}" >> "${out}"
    done
    ;;
  "test "*)
    [[ -z ${STUB_CARGO_FAIL:-} ]] || exit 101
    if [[ -n ${LLVM_PROFILE_FILE:-} ]]; then
      mkdir -p "$(dirname "${LLVM_PROFILE_FILE}")"
      : > "$(dirname "${LLVM_PROFILE_FILE}")/tree-$$-1.profraw"
    fi
    ;;
  *) exit 1 ;;
esac
"""


# The directory digest of the stand-in `rustc` the Rust rows run beside
# (#1877), under the `stable` toolchain they set.
STABLE = gate_cache_key.directory_digest(support.rustc_verbose("stable"))


def plant_rust_run(tree: Path, run: Path) -> None:
    """Leave what a measured cargo test leaves: the run's marker, one profile."""
    (run / "rust").mkdir(parents=True)
    profiles = tree / "target" / f"llvm-cov-target-{STABLE}"
    profiles.mkdir(parents=True)
    (profiles / "tree-1-1.profraw").write_text("")


class Fixtures(TypedDict):
    """The fixtures an in-process row hands its helper."""

    env: support.Env
    rustc: support.Rustc
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]


def test_a_rust_tree_measures_the_rust_leg(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tree tracking Cargo.toml alone: its one line, and its report."""
    assert_rust_leg_measured(
        RUSTUP, env=env, rustc=rustc, monkeypatch=monkeypatch, capfd=capfd
    )


def test_llvm_tools_ahead_of_a_long_listing_is_found(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`llvm-tools…` first, then 200 kB: the leg measures (#1637).

    On main the probe stopped at the first line and the leg reported
    the component missing.
    """
    assert_rust_leg_measured(
        RUSTUP_LONG, env=env, rustc=rustc, monkeypatch=monkeypatch, capfd=capfd
    )


def assert_rust_leg_measured(rustup: str, **fixtures: Unpack[Fixtures]) -> None:
    """Measure a Rust tree with this rustup and require its number."""
    env, rustc = fixtures["env"], fixtures["rustc"]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        stubs = Path(tmp) / "stubs"
        tree.mkdir()
        stubs.mkdir()
        for name, text in (
            ("rustup", rustup),
            ("cargo", CARGO),
        ):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        rustc(stubs)
        (tree / "Cargo.toml").write_text("[workspace]\n")
        plant_rust_run(tree, Path(tmp) / "run")
        environ = env()
        environ |= {
            "ORG_BELT_DIR": str(BELT),
            "ORG_COVERAGE_RUN": str(Path(tmp) / "run"),
            "RUSTUP_TOOLCHAIN": "stable",
            "PATH": f"{stubs}{os.pathsep}{environ['PATH']}",
            "STUB_DIR": tmp,
            "STUB_FILES": "a.rs:13:8 b.rs:0:0",
        }
        init_tree(tree, environ, ["Cargo.toml"], commit=False)
        environ["ORG_COVERAGE_REPORTS"] = str(Path(tmp) / "reports")
        done = measure_in(
            tree,
            environ,
            ["coverage:test", "all"],
            monkeypatch=fixtures["monkeypatch"],
            capfd=fixtures["capfd"],
        )
        written = (Path(tmp) / "reports" / "lcov.info").is_file()
    assert done.returncode == 0, done.stderr
    # 8 of 13 lines, summed over every file: the report it wrote.
    assert done.stdout == "rust 61.53846153846154\n"
    assert written


def test_a_go_and_rust_tree_measures_both_legs(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every tracked language runs its leg, not the first one (#471).

    A mixed repository once took the Rust leg alone and reported the
    floor held over a Go module nothing had measured.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        stubs = Path(tmp) / "stubs"
        tree.mkdir()
        stubs.mkdir()
        for name, text in (
            ("rustup", RUSTUP),
            ("cargo", CARGO),
            ("go", GO),
        ):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        rustc(stubs)
        (tree / "Cargo.toml").write_text("[workspace]\n")
        (tree / "go.mod").write_text("module example.com/x\n")
        plant_rust_run(tree, Path(tmp) / "run")
        environ = env()
        environ |= {
            "ORG_BELT_DIR": str(BELT),
            "ORG_COVERAGE_RUN": str(Path(tmp) / "run"),
            "RUSTUP_TOOLCHAIN": "stable",
            "PATH": f"{stubs}{os.pathsep}{environ['PATH']}",
            "STUB_DIR": tmp,
            "STUB_FILES": "a.rs:200:123",
            "STUB_GO": "93.0",
        }
        init_tree(tree, environ, ["Cargo.toml", "go.mod"], commit=False)
        done = measure_in(
            tree,
            environ,
            ["coverage:test", "all"],
            monkeypatch=monkeypatch,
            capfd=capfd,
        )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "go 93.0\nrust 61.5\n"


# The rust leg's own guards, each by its message (#1653).
NO_RUN = (
    "coverage:check: the test task ran no measured Rust — its test command"
    ' runs\n  through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
    ' "${ORG_CANON_DIR:?}" measured (#1653), or no suite ran'
    " under mise\n"
)


class Leg(TypedDict, total=False):
    """What a row plants for the rust selector, each with its default."""

    marker: bool
    profile: bool
    metadata: dict[str, object] | None


def leg(
    tmp: str, fixtures: Fixtures, **options: Unpack[Leg]
) -> tuple[Measured, list[str]]:
    """Measure a Rust tree over a planted run and stand-in cargo.

    `marker` leaves this run's `measured` marker, `profile` one
    profile in the measurement's directory; `metadata` the packages
    `cargo metadata` reports.

    Returns:
        The finished process and the stand-in cargo's calls.

    """
    env, rustc = fixtures["env"], fixtures["rustc"]
    marker = options.get("marker", True)
    profile = options.get("profile", True)
    metadata = options.get("metadata")
    base = Path(tmp)
    tree, stubs, run = base / "tree", base / "stubs", base / "run"
    tree.mkdir()
    stubs.mkdir()
    for name, text in (
        ("rustup", RUSTUP),
        ("cargo", CARGO),
    ):
        (stubs / name).write_text(text)
        (stubs / name).chmod(0o755)
    rustc(stubs)
    (tree / "Cargo.toml").write_text("[workspace]\n")
    plant_rust_run(tree, run)
    if not marker:
        (run / "rust").rmdir()
    if not profile:
        profiles = tree / "target" / f"llvm-cov-target-{STABLE}"
        (profiles / "tree-1-1.profraw").unlink()
    environ = env()
    environ |= {
        "ORG_BELT_DIR": str(BELT),
        "ORG_COVERAGE_RUN": str(run),
        "ORG_COVERAGE_REPORTS": str(base / "reports"),
        "RUSTUP_TOOLCHAIN": "stable",
        "PATH": f"{stubs}{os.pathsep}{environ['PATH']}",
        "STUB_DIR": tmp,
        "STUB_FILES": "src/lib.rs:10:0 crates/core/src/lib.rs:10:9",
    }
    init_tree(tree, environ, ["Cargo.toml"], commit=False)
    if metadata is not None:
        (base / "metadata.json").write_text(json.dumps(metadata))
        environ["STUB_METADATA"] = str(base / "metadata.json")
    done = measure_in(
        tree,
        environ,
        ["coverage:check", "all"],
        monkeypatch=fixtures["monkeypatch"],
        capfd=fixtures["capfd"],
    )
    log = base / "cargo.log"
    return done, log.read_text().splitlines() if log.exists() else []


def test_an_earlier_runs_profiles_without_this_runs_marker_are_refused(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Profiles on disk, but `measured` made no marker in this run."""
    with tempfile.TemporaryDirectory() as tmp:
        done, calls = leg(
            tmp,
            Fixtures(env=env, rustc=rustc, monkeypatch=monkeypatch, capfd=capfd),
            marker=False,
        )
        assert done.returncode == 1, done.stderr
        assert not done.stdout
        assert NO_RUN in done.stderr
        reports = [c for c in calls if "report" in c]
        assert reports == []


def test_this_runs_marker_without_a_profile_is_refused(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`measured` ran, the suite wrote nothing: the same refusal."""
    with tempfile.TemporaryDirectory() as tmp:
        done, calls = leg(
            tmp,
            Fixtures(env=env, rustc=rustc, monkeypatch=monkeypatch, capfd=capfd),
            profile=False,
        )
        assert done.returncode == 1, done.stderr
        assert not done.stdout
        assert NO_RUN in done.stderr
        reports = [c for c in calls if "report" in c]
        assert reports == []


def test_a_root_package_extension_leaves_its_own_targets(
    env: support.Env,
    rustc: support.Rustc,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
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
    with tempfile.TemporaryDirectory() as tmp:
        done, calls = leg(
            tmp,
            Fixtures(env=env, rustc=rustc, monkeypatch=monkeypatch, capfd=capfd),
            metadata=root_ext,
        )
        assert done.returncode == 0, done.stderr
        # crates/core's 9 of 10; the root's src/lib.rs (none hit) left out.
        assert done.stdout == "rust 90\n"
        (report,) = [c for c in calls if "llvm-cov report" in c]
        assert re.search(
            r"^llvm-cov report --ignore-filename-regex"
            r" \^/\S+/\(src\|tests\|benches\|examples\)/\|\^/\S+/build\\\.rs\$ ",
            report,
        )


# A Go toolchain for the rows below, enough to follow the mechanism: `go
# test` records the GOFLAGS it was given, then starts a planted test
# binary through the `-exec` program GOFLAGS names, with the leading
# arguments go 1.27.4 hands one; `tool covdata` writes the merged
# profile, `tool cover` the planted total. STUB_GO_FAIL fails the suite
# after it ran.
