"""Rust branch-coverage tasks run as mise runs them (#1359).

`audit:coverage-branches` holds the `rust-branches` line of
`.coverage-floor` in the deep tests, measured by
`belt coverage-measure`'s `rust-branches` leg on the repository's
dated nightly; `coverage:adopt` writes that line. The bodies under test
are the tasks' own files (#2189), run by bash in a planted git tree,
and they call the real `belt coverage-branches`, `belt
coverage-measure` and `coverage_floor.py`. Only `cargo` and `rustup`
are stubs: cargo answers `metadata` with a workspace holding no
extension and `llvm-cov` with the numbers the row planted, and logs
every `llvm-cov` call with the toolchain it ran under, so a row can
assert which flags reached it. The command's own decisions, its skips
among them, are tests/unit/test_coverage_branches.py's rows.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import os
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

from belt import coverage_floor as cf
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.coverage_branches import BRANCH, MAIN, SKIP, TASK

if TYPE_CHECKING:
    from tests.support import standins

CANON = repo_support.CANON
BELT = CANON / "mise"

NIGHTLY = "nightly-2026-07-20"

BRANCH_RUN = f"{NIGHTLY} llvm-cov --workspace --locked --branch --json --summary-only"

# cargo: `metadata` is a workspace with no pgrx extension, so the shared
# provisioning returns after one call; `llvm-cov show-env` answers as
# cargo-llvm-cov 0.9.1 does, unlogged; every other `llvm-cov` logs its
# argv and the toolchain it ran under, and prints the planted totals.
# With `--branch` it reports branches; without, branches read as an
# uninstrumented run does (count 0, measured on stable 1.97.1). With
# `--lcov` (the line leg's `report`, #1528, #1653) it writes the report
# to `--output-path` instead, the planted line figure as lines hit of
# 100 found. Each logged call also writes the directory it was started
# with to `<log>.target`, cargo-llvm-cov's own default when
# CARGO_TARGET_DIR is unset (#1877).
CARGO = """\
#!/usr/bin/env bash
case "$1" in
  metadata)
    printf '{"packages": [], "workspace_members": [], "workspace_root": "%s",' "${PWD}"
    printf ' "target_directory": "%s/target"}\\n' "${PWD}"
    ;;
  llvm-cov)
    if [[ $2 == show-env ]]; then
      echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/tree-%p-%8m.profraw'"
      exit 0
    fi
    echo "${RUSTUP_TOOLCHAIN:-stable} $*" >> "${STUB_LOG}"
    echo "${CARGO_TARGET_DIR:-${PWD}/target/llvm-cov-target}" >> "${STUB_LOG}.target"
    if [[ " $* " == *" --lcov "* ]]; then
      out=""
      while [[ $# -gt 0 ]]; do
        [[ $1 == --output-path ]] && out=$2
        shift
      done
      printf 'SF:a.rs\\nLF:100\\nLH:%s\\nend_of_record\\n' "${STUB_LINES%.*}" > "${out}"
      exit 0
    fi
    if [[ " $* " == *" --branch "* ]]; then
      count=${STUB_BR_COUNT} pct=${STUB_BR}
    else
      count=0 pct=0
    fi
    printf '{"data": [{"totals": {"lines": {"percent": %s},' "${STUB_LINES}"
    printf ' "branches": {"count": %s, "percent": %s}}}]}\\n' "${count}" "${pct}"
    ;;
  *) exit 1 ;;
esac
"""

# rustup: the stable toolchain and the planted nightly both carry
# llvm-tools; `toolchain list` names the nightly only when it is planted.
RUSTUP = """\
#!/usr/bin/env bash
case "$1 $2" in
  "component list") echo "llvm-tools-x86_64-unknown-linux-gnu" ;;
  "toolchain list")
    echo "1.99.1-x86_64-unknown-linux-gnu"
    [[ -z ${STUB_INSTALLED} ]] || echo "${STUB_INSTALLED}-x86_64-unknown-linux-gnu"
    ;;
  *) exit 1 ;;
esac
"""


def measuring_step(task: str) -> str:
    """Name the task that measures, of a coverage task (#1667).

    `coverage:adopt` is a sequence of task references: create the
    floor, `test`, then `coverage:adopt:write`, the measurement, which
    is the step these rows run (#2189).

    Returns:
        The task's name, or its sequence's last step.

    """
    return "coverage:adopt:write" if task == "coverage:adopt" else task


# What a row that names none of them plants.
PLANT_DEFAULTS: Plant = {
    "floor": MAIN + BRANCH,
    "cargo_toml": True,
    "branches": "75.5",
    "count": "40",
    "lines": "90.0",
    "toolchain": NIGHTLY,
    "installed": NIGHTLY,
    "exclude": "",
    "plant_old": "",
}


@pytest.fixture
def stubs(tmp_path: Path, store: standins.Store, rustc: support.Rustc) -> Path:
    """Plant the stand-in Rust toolchain.

    Returns:
        The directory to put first on a PATH.

    """
    bins = tmp_path / "stubs"
    store.plant(bins / "cargo", CARGO)
    store.plant(bins / "rustup", RUSTUP)
    rustc(bins)
    return bins


def run_task(
    tmp: Path,
    task: str,
    *,
    env: support.Env,
    stubs: Path,
    task_run: repo_support.TaskRunner,
    **options: Unpack[Plant],
) -> subprocess.CompletedProcess[str]:
    """Run one task's body in a Rust tree planted under `tmp`.

    `tmp` holds the tree (`tree/`) and the cargo log (`llvm-cov.log`);
    `stubs`, the stand-in tools, is first on the body's PATH.

    Returns:
        The finished process.

    """
    facts: Plant = {**PLANT_DEFAULTS, **options}
    tree = tmp / "tree"
    tree.mkdir()
    log = tmp / "llvm-cov.log"
    log.touch()
    (tmp / "llvm-cov.log.target").touch()

    tracked = []
    if facts["cargo_toml"]:
        (tree / "Cargo.toml").write_text("[workspace]\n")
        tracked.append("Cargo.toml")
        # What the test task's measured nextest run left (#1653): this
        # run's marker and one profile.
        (tmp / "run" / "rust").mkdir(parents=True)
        stable = f"llvm-cov-target-{support.stand_in_digest()}"
        profiles = tree / "target" / stable / "target"
        profiles.mkdir(parents=True)
        (profiles / "tree-1-1.profraw").write_text("")
    if facts["plant_old"]:
        # Another compiler's directories, full (#1877): cargo-llvm-cov's
        # own default and one named for the digest `plant_old`.
        for name in ("llvm-cov-target", f"llvm-cov-target-{facts['plant_old']}"):
            (tree / "target" / name).mkdir(parents=True)
            (tree / "target" / name / "old-compiler-test").write_text("")
    if facts["floor"] is not None:
        (tree / ".coverage-floor").write_text(facts["floor"])
    if facts["floor"]:
        tracked.append(".coverage-floor")

    # The stubs stand in for the Rust toolchain, so rustup's own selection
    # is left out of the fixture as well (#1514: the rest is hermetic).
    environ = {k: v for k, v in env().items() if not k.startswith("RUSTUP_")}
    environ |= {
        "ORG_BELT_DIR": str(BELT),
        "PATH": f"{stubs}{os.pathsep}{environ.get('PATH', '')}",
        "STUB_LOG": str(log),
        "STUB_BR": facts["branches"],
        "STUB_BR_COUNT": facts["count"],
        "STUB_LINES": facts["lines"],
        "STUB_INSTALLED": facts["installed"] or "",
        "COVERAGE_EXCLUDE": facts["exclude"],
        "ORG_COVERAGE_RUN": str(tmp / "run"),
        # Outside the tree, as the gate job names it (#1628).
        "ORG_COVERAGE_REPORTS": str(tmp / "reports"),
    }
    if facts["toolchain"] is not None:
        environ["FUZZ_TOOLCHAIN"] = facts["toolchain"]
    subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
    if tracked:
        subprocess.run(["git", "add", *tracked], cwd=tree, env=environ, check=True)
    as_mise = task_run(measuring_step(task))
    return subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )


# The line leg's one call, its report in the row's reports directory:
# it renders the test task's own measured run (#1653).
LINE_RUN = (
    "stable llvm-cov report --remap-path-prefix --lcov"
    " --output-path <reports>/lcov.info"
)

# What a row expects of the call log (or of the parse's problems), named
# so each expected list carries its element type.
EMPTY: list[str] = []
# The floor coverage:adopt's `start` leaves for its `write`: empty, and
# not tracked.
STARTED = ""
LINE_ONLY: list[str] = [LINE_RUN]
BRANCH_ONLY: list[str] = [BRANCH_RUN]
LINE_THEN_BRANCH: list[str] = [LINE_RUN, BRANCH_RUN]


class Plant(TypedDict, total=False):
    """The facts a row may plant: `run_task`'s keyword parameters."""

    floor: str | None
    cargo_toml: bool
    branches: str
    count: str
    lines: str
    toolchain: str | None
    installed: str | None
    exclude: str
    plant_old: str


class Planted(Protocol):
    """The `planted` fixture: one task run in the row's planted tree."""

    def __call__(
        self, task: str, **plant: Unpack[Plant]
    ) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
        """Run the task's file in a tree planted with `plant`."""
        ...


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    stubs: Path,
    task_run: repo_support.TaskRunner,
) -> Planted:
    """Give a row its runner: a task's file in a tree under its own tmp_path.

    Returns:
        The runner: the finished process, the planted tree, and one line
        per `cargo llvm-cov` call, the toolchain then its arguments, the
        reports directory written as `<reports>`.

    """

    def run(
        task: str, **plant: Unpack[Plant]
    ) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
        done = run_task(
            tmp_path, task, **plant, env=env, stubs=stubs, task_run=task_run
        )
        log = (tmp_path / "llvm-cov.log").read_text()
        calls = log.replace(str(tmp_path / "reports"), "<reports>").splitlines()
        return done, tmp_path / "tree", calls

    return run


def test_a_floor_held(planted: Planted) -> None:
    """A measurement at or above the line holds it, by name."""
    done, _, calls = planted(TASK)
    assert done.returncode == 0, done.stderr
    assert (
        done.stdout
        == "audit:coverage-branches: rust-branches holds its floor 70.0 (75.5%)\n"
    )
    assert calls == BRANCH_ONLY


def test_below_the_floor_reds_by_name(planted: Planted) -> None:
    """One tenth below the line is red, naming the leg and both numbers."""
    done, _, _ = planted(TASK, branches="69.9")
    assert done.returncode == 1
    assert not done.stdout
    assert (
        "audit:coverage-branches: rust-branches: 69.9% is below"
        " its derived floor 70.0%\n"
    ) in done.stderr


def test_no_such_line_skips_clean(planted: Planted) -> None:
    """A floor with no rust-branches line measures nothing at all."""
    done, _, calls = planted(TASK, floor=MAIN)
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIP
    assert calls == EMPTY


def test_no_floor_file_skips_clean(planted: Planted) -> None:
    """A repository that adopted no floor owes no branch figure either."""
    done, _, calls = planted(TASK, floor=None)
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIP
    assert calls == EMPTY


def test_coverage_exclude_is_refused_as_the_rust_leg_refuses_it(
    planted: Planted,
) -> None:
    """The removed variable reds the branch run by name, before any run (#1653)."""
    done, _, calls = planted(TASK, exclude="lab-wasm lab-cli")
    assert done.returncode == 1, done.stderr
    assert (
        "audit:coverage-branches: COVERAGE_EXCLUDE is set (lab-wasm lab-cli) —"
        " it is removed (#1653):\n  the rust leg measures what the test task's"
        " own command builds, so the command\n"
    ) in done.stderr
    assert calls == EMPTY


def test_an_undeclared_nightly_reds_by_name(planted: Planted) -> None:
    """A committed line with no FUZZ_TOOLCHAIN cannot be held, and says so."""
    done, _, calls = planted(TASK, toolchain=None)
    assert done.returncode == 1
    assert (
        "audit:coverage-branches: FUZZ_TOOLCHAIN is not declared — Rust branch"
        " coverage needs a nightly\n"
    ) in done.stderr
    assert calls == EMPTY


def test_a_declared_nightly_not_installed_reds_by_name(planted: Planted) -> None:
    """The nightly rides the pin; a missing one is never installed mid-run."""
    done, _, calls = planted(TASK, installed=None)
    assert done.returncode == 1
    assert (
        f"audit:coverage-branches: FUZZ_TOOLCHAIN='{NIGHTLY}' is declared but"
        " not installed\n"
    ) in done.stderr
    assert calls == EMPTY


def test_no_branches_counted_is_refused(planted: Planted) -> None:
    """Count 0 is an uninstrumented run's shape, never a 0% to compare."""
    done, _, _ = planted(TASK, count="0", branches="0")
    assert done.returncode == 1
    assert (
        "audit:coverage-branches: the Rust report counted no branches (count '0') — a\n"
    ) in done.stderr


def test_a_typed_line_is_refused_as_drift(planted: Planted) -> None:
    """A rust-branches number typed over its record reds before measuring."""
    typed = MAIN + "# rust-branches measured: 72.0\nrust-branches 60.0\n"
    done, _, calls = planted(TASK, floor=typed)
    assert done.returncode == 1
    assert (
        "rust-branches floor 60.0 disagrees with its own record: measured"
        " 72.0 under band 2 and the cap 90 derives 70.0."
    ) in done.stderr
    assert calls == EMPTY


def test_check_measures_lines_on_stable_beside_a_branch_line(planted: Planted) -> None:
    """A committed rust-branches line changes nothing the gate runs."""
    done, tree, calls = planted("coverage:check")
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: rust leg holds its floor 80.0 (90%)\n"
        f"coverage:check: upload {tree.parent / 'reports' / 'lcov.info'}\n"
    ) == done.stdout
    assert calls == LINE_ONLY


def test_adopt_with_the_nightly_writes_a_derived_line(planted: Planted) -> None:
    """Both legs measured; the file parses with the branch line derived."""
    done, tree, calls = planted(
        "coverage:adopt",
        floor=STARTED,
        branches="73.48",
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage-floor: wrote .coverage-floor: rust 88.0 (measured 90.0),"
        " rust-branches 71.4 (measured 73.4)\n"
    ) in done.stdout
    parsed, problems = cf.parse((tree / ".coverage-floor").read_text())
    assert problems == EMPTY
    if parsed is None:
        pytest.fail("the adopted .coverage-floor did not parse")
    assert (
        cf.Held(Decimal("71.4"), Decimal("73.4"), None)
        == parsed.floors["rust-branches"]
    )
    assert calls == LINE_THEN_BRANCH


def test_adopt_without_the_nightly_writes_no_line(planted: Planted) -> None:
    """No FUZZ_TOOLCHAIN: the rust leg only, and the reason printed."""
    done, tree, calls = planted(
        "coverage:adopt",
        floor=STARTED,
        toolchain=None,
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:adopt: no FUZZ_TOOLCHAIN declared, so no rust-branches line"
        " (branch coverage needs the dated nightly)\n"
    ) in done.stdout
    text = (tree / ".coverage-floor").read_text()
    assert "rust-branches" not in text
    assert calls == LINE_ONLY


def test_adopt_cannot_lower_the_branch_line(planted: Planted) -> None:
    """Below its floor, nothing is written."""
    done, tree, _ = planted("coverage:adopt", branches="69.9")
    assert done.returncode == 1
    assert (
        "coverage:adopt:write: rust-branches: measured 69.9% is below its floor 70.0%."
        in done.stderr
    )
    assert (tree / ".coverage-floor").read_text() == MAIN + BRANCH


def targets(tree: Path) -> list[str]:
    """Read the directory each logged `cargo llvm-cov` call started in.

    Returns:
        One per call, in order.

    """
    log = tree.parent / "llvm-cov.log.target"
    return log.read_text().splitlines()


def test_the_nightly_leg_measures_into_the_nightlys_directory(planted: Planted) -> None:
    """Never the stable leg's: on main it was unset, so the same one."""
    done, tree, calls = planted("audit:coverage-branches")
    assert done.returncode == 0, done.stderr
    assert calls == BRANCH_ONLY
    target = tree.resolve() / "target"
    (nightly,) = targets(tree)
    assert (
        str(target / f"llvm-cov-target-{support.stand_in_digest(NIGHTLY)}") == nightly
    )
    stable = target / f"llvm-cov-target-{support.stand_in_digest()}" / "target"
    assert str(stable) != nightly


def test_a_pre_filled_directory_is_never_measured_into(planted: Planted) -> None:
    """Another compiler's directories, planted full: neither is this run's.

    On main the nightly leg measured into `target/llvm-cov-target`,
    the directory planted full here.
    """
    other = support.stand_in_digest("1.97.1")
    done, tree, _ = planted(
        "audit:coverage-branches",
        plant_old=other,
    )
    assert done.returncode == 0, done.stderr
    target = tree.resolve() / "target"
    full = {target / "llvm-cov-target", target / f"llvm-cov-target-{other}"}
    (used,) = targets(tree)
    assert Path(used) not in full
    assert not (Path(used) / "old-compiler-test").exists()
