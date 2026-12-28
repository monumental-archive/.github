"""Every belt command that builds Rust builds it with no debug info (#3399).

One row for each command: its `main` runs in this process, in a planted
tree whose caller asks for full debugging information, and the row reads
what each build it started was told. `cargo` and cargo-pgrx are one stub
that logs each build with the two settings it saw, so the row holds every
build the command starts, and a build added to one is a log that differs.
The workspace holds a plain crate, a cargo-fuzz harness and a pgrx
extension, the three kinds a command builds in a way of its own.

What each command does besides is its own module's rows. The compiles
every lint starts go through belt/rust_task.py, and test_rust_task.py
holds them; the mutation leg's builds are test_mutants_rust.py's.

And each command that builds to test builds incrementally (#3477): the
stub keeps that setting in a log of its own, `<log>.incremental`.
"""

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    coverage_measure,
    launcher,
    pgrx_env,
    pgrx_postgres,
    pgrx_test,
    rust_lint,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from tests.support.measured import reached, recorded
from tests.unit import test_rust_lint as planted

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

# A build is any call but the ones that only read, or format. `nextest list`
# prints a listing, and the measured workspace its report.
CARGO = (
    planted.LOCATE
    + """\
case "$1" in
  metadata) cat "${STUB_METADATA}"; exit ;;
  fetch | fmt) exit ;;
esac
seen="${CARGO_PROFILE_DEV_DEBUG:-unset} ${CARGO_PROFILE_TEST_DEBUG:-unset}"
echo "$1 $2: ${seen}" >> "${STUB_LOG}"
echo "$1 $2: ${CARGO_INCREMENTAL:-unset}" >> "${STUB_LOG}.incremental"
case "$1 $2" in
  "nextest list") printf '%s\\n' "${STUB_LISTING}" ;;
  "llvm-cov --workspace")
    echo '{"data": [{"totals": {"branches": {"count": 4, "percent": 75}}}]}'
    ;;
esac
"""
)
NIGHTLY = "nightly-2026-12-01"
# Every component a command asks for, and the nightly, whatever is asked.
RUSTUP = f"""#!/usr/bin/env bash
printf '%s-host\\n' clippy rustfmt llvm-tools {NIGHTLY}
"""
LISTING = json.dumps({
    "rust-suites": {"a": {"testcases": {"t": {"filter-match": {"status": "matches"}}}}}
})
# What the caller's environment says, which no build may see.
CALLERS = {"CARGO_PROFILE_DEV_DEBUG": "full", "CARGO_PROFILE_TEST_DEBUG": "full"}

pytestmark = pytest.mark.usefixtures("_workspace")


@pytest.fixture
def _workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """Stand in a tracked workspace of the three kinds, its metadata beside it."""
    tree = tmp_path / "repo"
    packages = [
        planted.member("a"),
        planted.member("parse") | {"metadata": {"cargo-fuzz": True}},
        planted.member("ext", pgrx=True),
    ]
    for package in packages:
        manifest = tree / str(package["name"]) / "Cargo.toml"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("[package]\n")
        package["manifest_path"] = str(manifest)
    (tree / "Cargo.toml").write_text("[workspace]\n")
    track(tree)
    document = {
        "workspace_root": str(tree),
        "target_directory": str(tree / "target"),
        "workspace_members": [package["id"] for package in packages],
        "packages": packages,
    }
    metadata = tmp_path / "metadata.json"
    metadata.write_text(json.dumps(document))
    monkeypatch.setenv("STUB_METADATA", str(metadata))
    monkeypatch.chdir(tree)


@pytest.fixture
def builds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    rustc: support.Rustc,
) -> Path:
    """Put the stubs on PATH, under a caller that asks for full information.

    Returns:
        The stub cargo's log, a line for each build.

    """
    bins, log = tmp_path / "bin", tmp_path / "log"
    for name, text in (
        ("cargo", CARGO),
        ("cargo-pgrx", CARGO),
        ("rustup", RUSTUP),
        ("mise", planted.STUB_MISE),
    ):
        store.plant(bins / name, text)
    rustc(bins)
    planted.plant_ladder(monkeypatch)
    monkeypatch.setattr(pgrx_postgres, "resolved", planted.stub_pin)
    monkeypatch.setattr(pgrx_env, "check", planted.stub_check)
    monkeypatch.setattr(pgrx_env, "major_env", planted.stub_major)
    monkeypatch.setattr(os, "execvpe", recorded)
    for name, value in {
        **CALLERS,
        "MISE_TASK_NAME": "test",
        # The cell `pgrx-test --cell` is started as (#3463).
        pgrx_test.MATRIX: f"{pgrx_postgres.PACKAGE}@17.12.0",
        "ORG_FINDINGS": "",
        "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(log),
        "STUB_LISTING": LISTING,
        "FUZZ_TOOLCHAIN": NIGHTLY,
    }.items():
        monkeypatch.setenv(name, value)
    return log


@pytest.mark.parametrize(
    ("main", "argv", "started"),
    [
        pytest.param(rust_lint.main, ["fix"], ["clippy --fix"] * 3, id="rust-lint fix"),
        pytest.param(pgrx_test.main, ["--cell"], ["pgrx test"], id="pgrx-test cell"),
        pytest.param(
            coverage_measure.main,
            ["coverage:adopt", "rust-branches"],
            ["llvm-cov --workspace"],
            id="coverage-measure rust-branches",
        ),
    ],
)
def test_a_command_starts_cargo_with_no_debugging_information(
    builds: Path, main: Callable[[list[str]], int], argv: list[str], started: list[str]
) -> None:
    """Every build it starts, over what the caller's environment says."""
    assert launcher.ended(lambda: main(argv)) == 0
    logged = [
        line
        for line in builds.read_text().splitlines()
        if not line.startswith(("prepare ", "mise "))
    ]
    assert logged == [f"{build}: none none" for build in started]


@pytest.mark.parametrize(
    "command",
    [["cargo", "nextest", "run"], ["cargo", "test", "--doc"], ["./run-the-tests"]],
    ids=["nextest", "doc tests", "a script"],
)
def test_measured_starts_cargo_with_no_debugging_information(
    builds: Path, command: list[str]
) -> None:
    """The test command, and through it whatever cargo it starts."""
    seen = reached(command).env
    assert {name: seen[name] for name in NO_DEBUG} == NO_DEBUG
    assert not builds.exists()


def test_a_shard_lists_its_tests_with_no_debugging_information(
    builds: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listing builds every test, and the run finds them built (#3390)."""
    monkeypatch.setenv("ORG_SHARD", "1/2")
    reached(["cargo", "nextest", "run"])
    assert builds.read_text() == "nextest list: none none\n"


@pytest.mark.parametrize("name", list(CALLERS))
def test_a_callers_own_setting_does_not_survive(
    builds: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """One of the two set by the caller, the other not: `none` for both."""
    for other in CALLERS:
        monkeypatch.delenv(other)
    monkeypatch.setenv(name, "full")
    seen = reached(["cargo", "test"]).env
    assert (seen[name], builds.exists()) == ("none", False)
    assert {each: seen[each] for each in NO_DEBUG} == dict.fromkeys(CALLERS, "none")


@pytest.mark.parametrize("callers", [None, "0"], ids=["unset", "off"])
def test_pgrx_test_builds_incrementally(
    builds: Path, monkeypatch: pytest.MonkeyPatch, callers: str | None
) -> None:
    """A cell's suite, whatever the caller's environment says (#3477)."""
    if callers is not None:
        monkeypatch.setenv("CARGO_INCREMENTAL", callers)
    assert launcher.ended(lambda: pgrx_test.main(["--cell"])) == 0
    assert Path(f"{builds}.incremental").read_text() == "pgrx test: 1\n"


@pytest.mark.usefixtures("builds")
@pytest.mark.parametrize(
    "command",
    [["cargo", "nextest", "run"], ["cargo", "test", "--doc"], ["./run-the-tests"]],
    ids=["nextest", "doc tests", "a script"],
)
def test_measured_builds_incrementally(command: list[str]) -> None:
    """The test command, and through it whatever cargo it starts (#3477)."""
    assert reached(command).env["CARGO_INCREMENTAL"] == "1"


def test_a_shard_builds_incrementally_to_list_its_tests(
    builds: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Or the run would not find the tests built (#3390, #3477)."""
    monkeypatch.setenv("ORG_SHARD", "1/2")
    reached(["cargo", "nextest", "run"])
    assert Path(f"{builds}.incremental").read_text() == "nextest list: 1\n"


@pytest.mark.usefixtures("builds")
def test_a_callers_own_cargo_incremental_does_not_survive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Off in the caller's environment, on in the command's (#3477)."""
    monkeypatch.setenv("CARGO_INCREMENTAL", "0")
    seen = reached(["cargo", "test"]).env
    assert {name: seen[name] for name in INCREMENTAL} == {"CARGO_INCREMENTAL": "1"}
