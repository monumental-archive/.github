"""Table tests for test:pgrx, belt/pgrx_test.py (#1148, #1656, #2191).

A pgrx extension's functions run inside the Postgres backend, which the
rust leg's `cargo llvm-cov --workspace` never collected from (the leg
now reads the test task's own run, #1653), so every
line of one read as zero (#1652: 0 of 18 on release-lab, 0 of 143 on
edtf). Its own suite is the only thing that executes it, so where the
repository holds a `.coverage-floor`, test:pgrx builds each major's run
instrumented, prints `pgrx-pgNN <percent>` and holds that major to the
floor by itself.

The command runs in process, in a planted git tree. gate_surface.py,
coverage_floor.py, coverage_owner.py and gate_cache_key.py are the real
ones, so the population, the floor, the claim and the directory are
their derivations; `cargo`, `rustup`, `rustc` and `mise` are stubs on
PATH that log their calls, and pgrx_env.py's `check` and `major_env`
and pgrx_postgres.py's `resolved` are replaced, because provisioning a
Postgres is theirs to prove (test_pgrx_env.py, test_pgrx_postgres.py).
The stub `cargo pgrx test` writes a profile where LLVM_PROFILE_FILE
points, unless the row plants none, and the stub `cargo llvm-cov
report` writes the lcov lines the row plants. Each prints a line of its
own (the suite on both streams, and bytes that are not UTF-8 when it
fails), so a row can say where a child's output went.

The task is this one command (#2706), and its skip for a tree with no
Cargo.toml tracked is a row here. The rows that call `belt
coverage-measure` call it in this process; the rows that run the task
files are tests/repo/test_pgrx_test.py's.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

from belt import (
    coverage_run,
    findings,
    gate_cache_key,
    pg_snapshots,
    pgrx_env,
    pgrx_test,
)
from belt.no_repository import NO_REPOSITORY
from belt.pgrx_postgres import PACKAGE
from tests.support import shared as support
from tests.support import standins
from tests.support.answering import Answer, answering
from tests.support.coverage_tasks import Measured, measure_in
from tests.support.pgrx_test import (
    LABEL,
    MAJORS,
    PLANTED,
    Planted,
    environ,
    floor_text,
    package,
    pins,
    stand_ins,
    suites,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# The statuses the stub cargo exits with when a row plants a failure.
METADATA_FAILED = 3
SHOW_ENV_FAILED = 4
REPORT_FAILED = 5

# What a disagreement between the pins and the crate's features says next.
AGREE = (
    "  pin one Postgres in mise.pgrx.toml for each major the crate's features\n"
    "  declare, and no other: a major with no pin is a major nothing tested (#1148)\n"
)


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
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, capfd, env=env, bins=bins)


def measured_dir(planted: Planted, major: int) -> Path:
    """Name a major's measured build directory (#1652, #1877).

    Returns:
        The directory.

    """
    stable = support.stand_in_digest()
    return planted.tree / "target" / f"llvm-cov-pgrx-pg{major}-{stable}"


def test_one_major_runs_instrumented_and_prints_its_figure(planted: Planted) -> None:
    """The Done-when row: own target dir, absolute profile, the leg line.

    On main the run took no instrumentation and printed no leg line.
    """
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_pgrx(PLANT_LH="17", ORG_COVERAGE_REPORTS=str(reports))
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"{LABEL}: crates/lab-pg at pg18\n"
        "pgrx-pg18 94.44444444444444\n"
        f"{LABEL}: 1 suite run: crates/lab-pg(pg18)\n"
    )
    (suite,) = suites(done.log)
    # The major's directory names its compiler too (#1877).
    target = measured_dir(planted, 18)
    assert f"|cwd={planted.tree / 'crates' / 'lab-pg'}|" in suite
    assert f"|target={target}|" in suite
    assert f"|profile={target}/lab-%p-%m.profraw" in suite
    (report,) = [ln for ln in done.log if ln.startswith("cargo llvm-cov report")]
    assert report.startswith(
        "cargo llvm-cov report --remap-path-prefix -p lab-pg --lcov"
        f" --output-path {reports}/lcov-pgrx-pg18.info|"
    ), report
    # The report reads the major's own build, in its own environment.
    assert f"|target={target}|profile={target}/lab-%p-%m.profraw" in report
    assert (reports / "lcov-pgrx-pg18.info").is_file()
    # The suite's and the report's own output is stderr's: stdout is the
    # leg line's.
    assert "test tests::pg_answers ... ok" in done.stderr
    assert "llvm-cov: the report's own stdout" in done.stderr


def test_a_held_major_keeps_its_figure_beside_its_report(planted: Planted) -> None:
    """coverage-figures.txt: the line held, for the release job (#1692)."""
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_pgrx(PLANT_LH="17", ORG_COVERAGE_REPORTS=str(reports))
    assert done.returncode == 0, done.stderr
    figures = (reports / "coverage-figures.txt").read_text()
    assert figures == "pgrx-pg18 94.44444444444444\n"


def test_a_major_below_the_floor_keeps_no_figure(planted: Planted) -> None:
    """Red before it is kept: nothing for the release to read."""
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_pgrx(ORG_COVERAGE_REPORTS=str(reports))
    assert done.returncode == 1
    assert not (reports / "coverage-figures.txt").exists()


def test_a_measured_run_leaves_the_tree_clean(planted: Planted) -> None:
    """No report in the tree, named directory or not (#1628).

    A report in the working tree is one `git add -A` from a commit.
    Without ORG_COVERAGE_REPORTS it goes to a scratch directory removed
    on exit, after the figure is read.
    """
    planted.floor()
    (planted.tree / ".gitignore").write_text("target/\n")
    planted.git("add", "-A")
    planted.git("commit", "-q", "-m", "planted")
    for named in ({"ORG_COVERAGE_REPORTS": str(planted.tmp / "reports")}, {}):
        done = planted.run_pgrx(PLANT_LH="17", **named)
        assert done.returncode == 0, done.stderr
        assert "pgrx-pg18 94.44444444444444" in done.stdout.splitlines()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=planted.tree,
            env=planted.make_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        assert not status.stdout


def test_a_major_below_the_floor_is_red_by_name(planted: Planted) -> None:
    """14 of 18 is 77.8%, under the planted floor of 80.0."""
    planted.floor()
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert (
        f"{LABEL}: pgrx-pg18: 77.77777777777777% is below its derived floor 80.0%"
        in done.stderr
    )


def test_a_major_at_the_floor_holds_it(planted: Planted) -> None:
    """18 of 18 holds its floor, and the hold names the major."""
    planted.floor()
    done = planted.run_pgrx(PLANT_LH="18")
    assert done.returncode == 0, done.stderr
    assert "pgrx-pg18 100" in done.stdout.splitlines()
    assert f"{LABEL}: pgrx-pg18 leg holds its floor 80.0 (100%)" in done.stderr
    assert "leg holds" not in done.stdout


def test_the_hold_is_coverage_floor_py_scoped_to_its_major(planted: Planted) -> None:
    """End to end (#1875): one holder, judging only the job's own legs.

    The floor records the gate's rust leg and both majors. The pg18
    job reports pg18 alone and holds: pg17 is the pg17 job's and rust
    the gate's. The hold is coverage_floor.py's (its line, its
    drift refusal), not a second comparison here.
    """
    planted.floor()
    done = planted.run_pgrx(PLANT_LH="18")
    assert done.returncode == 0, done.stderr
    got = [ln for ln in done.stdout.splitlines() if ln.startswith("pgrx-pg")]
    assert got == ["pgrx-pg18 100"]
    assert f"{LABEL}: pgrx-pg18 leg holds its floor 80.0 (100%)" in done.stderr
    assert "measured none" not in done.stderr
    # The floor read is coverage_floor.py's, so a floor off its own
    # record is refused here as everywhere (the measured 82.0 derives
    # 80.0; 81.0 is drift), before any suite runs.
    (planted.tree / ".coverage-floor").write_text(
        floor_text().replace("80.0\n", "81.0\n")
    )
    done = planted.run_pgrx(PLANT_LH="18")
    assert done.returncode == 1
    assert f"{LABEL}: .coverage-floor" in done.stderr
    assert suites(done.log) == []


def test_every_declared_major_is_measured_side_by_side(planted: Planted) -> None:
    """`measure`: each major its own target dir, its own line, its figure kept."""
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_measure(PLANT_LH="18", ORG_COVERAGE_REPORTS=str(reports))
    assert done.returncode == 0, done.stderr
    figures = (reports / "coverage-figures.txt").read_text()
    assert figures == "pgrx-pg17 100\npgrx-pg18 100\n"
    assert planted.lines == ["pgrx-pg17 100", "pgrx-pg18 100"]
    assert done.stdout == (
        f"{LABEL}: crates/lab-pg at pg17 (concurrent)\n"
        f"{LABEL}: crates/lab-pg at pg18 (concurrent)\n"
        f"{LABEL}: 2 suite run(s): crates/lab-pg(pg17) crates/lab-pg(pg18)\n"
    )
    targets = sorted(ln.split("|target=")[1].split("|")[0] for ln in suites(done.log))
    want = [str(measured_dir(planted, 17)), str(measured_dir(planted, 18))]
    assert want == targets
    crate = planted.tree / "crates" / "lab-pg"
    assert all(f"|cwd={crate}|" in ln for ln in suites(done.log))


@pytest.mark.parametrize("major", MAJORS)
def test_a_plain_cell_builds_in_its_majors_own_directory(
    planted: Planted, major: int
) -> None:
    """No floor: `pgrx-pgNN` under cargo's target, so no cell waits on another."""
    done = planted.run_pgrx(MISE_TASK_MATRIX=f"{PACKAGE}@{major}.2.0")
    assert done.returncode == 0, done.stderr
    (suite,) = suites(done.log)
    assert f"|target={planted.tree / 'target' / f'pgrx-pg{major}'}|" in suite
    assert f"|cwd={planted.tree / 'crates' / 'lab-pg'}|" in suite
    assert done.stdout.endswith(f"{LABEL}: 1 suite run: crates/lab-pg(pg{major})\n")


@pytest.mark.parametrize("major", MAJORS)
def test_each_major_cleans_its_workspace_before_its_suite(
    planted: Planted, major: object
) -> None:
    """`llvm-cov clean --workspace` in the major's own directory, first (#2061).

    On main the run cleaned `--profraw-only`, so a workspace
    executable an earlier build left (a version bump renames them
    all) stayed and `report` counted it with zero hits.
    """
    planted.floor()
    done = planted.run_measure()
    assert done.returncode == 0, done.stderr
    stable = support.stand_in_digest()
    target = planted.tree / "target" / f"llvm-cov-pgrx-pg{major}-{stable}"
    mine = [ln for ln in done.log if f"|target={target}|" in ln]
    cleans = [i for i, ln in enumerate(mine) if ln.startswith("cargo llvm-cov clean ")]
    seen: list[str] = [mine[i].split("cwd=")[0] for i in cleans]
    assert seen == ["cargo llvm-cov clean --workspace|"]
    suite = next(i for i, ln in enumerate(mine) if ln.startswith("cargo pgrx test"))
    assert cleans[0] < suite


def flags(*majors: int) -> list[str]:
    """Spell what each major's suite saw, with the parent's flags behind.

    Returns:
        One line per major.

    """
    return [f"pg{m}|-Iicu-pg{m} parent-b|-Iicu-pg{m} parent-c" for m in majors]


def test_every_run_shape_sees_its_own_major_only(planted: Planted) -> None:
    """A plain cell, a measured one, and every major side by side (#1774)."""
    parent = {
        "BINDGEN_EXTRA_CLANG_ARGS": "parent-b",
        "CFLAGS": "parent-c",
        "PLANT_LH": "18",
    }
    for floor in (False, True):
        if floor:
            planted.floor()
        for run, checked, majors in (
            (planted.run_pgrx, "18", (18,)),
            (planted.run_measure, "17,18", (17, 18)),
        ):
            Path(f"{planted.log}.icu").unlink(missing_ok=True)
            done = run(**parent)
            assert done.returncode == 0, done.stderr
            want: list[str] = [f"icu-check [{checked}]", *flags(*majors)]
            assert want == planted.icu()


def test_no_floor_runs_the_plain_suite_and_prints_no_figure(planted: Planted) -> None:
    """No `.coverage-floor`: the plain run, its output on stdout."""
    done = planted.run_pgrx()
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"{LABEL}: crates/lab-pg at pg18\n"
        "test tests::pg_answers ... ok\n"
        f"{LABEL}: 1 suite run: crates/lab-pg(pg18)\n"
    )
    (suite,) = suites(done.log)
    assert "|profile=" in suite
    assert "lab-%p-%m.profraw" not in suite
    coverage = [ln for ln in done.log if ln.startswith("cargo llvm-cov")]
    assert coverage == []


def test_measure_runs_every_major_instrumented_and_holds_nothing(
    planted: Planted,
) -> None:
    """`measure`: the `pgrx` selector's run, with a floor and none held."""
    planted.floor()
    done = planted.run_measure()
    assert done.returncode == 0, done.stderr
    assert planted.lines == [
        "pgrx-pg17 77.77777777777777",
        "pgrx-pg18 77.77777777777777",
    ]
    assert not [ln for ln in done.stdout.splitlines() if ln.startswith("pgrx-pg")]
    assert "below its derived floor" not in done.stderr
    assert len(suites(done.log)) == 2


def test_a_plain_suite_that_fails_is_its_status(planted: Planted) -> None:
    """One plain run: cargo's own status, as the shell's `set -e` gave it."""
    done = planted.run_pgrx(PLANT_FAIL="1")
    assert done.returncode == support.CARGO_FAILED
    assert done.stderr.endswith(f"{LABEL}: crates/lab-pg at pg18 failed\n")
    assert "suite run" not in done.stdout


def test_a_failed_suite_prints_no_figure(planted: Planted) -> None:
    """The suite's exit status gates the figure."""
    planted.floor()
    done = planted.run_pgrx(PLANT_FAIL="1")
    assert done.returncode == 1
    assert "pgrx-pg18" not in done.stdout
    assert (
        f"{LABEL}: crates/lab-pg at pg18 failed — a suite that does not pass"
        " measures nothing\n"
    ) in done.stderr
    reports = [ln for ln in done.log if ln.startswith("cargo llvm-cov report")]
    assert reports == []


def test_a_failed_major_side_by_side_prints_its_output(planted: Planted) -> None:
    """Each failed major's log follows its banner, then the list of them."""
    done = planted.run_measure(PLANT_FAIL_AT="pg17")
    assert done.returncode == 1
    banner = f"---- {LABEL}: pg17 failed; its output follows ----\n"
    log = (
        "test tests::pg_answers ... ok\n"
        "pgrx: the suite's own stderr\n"
        "not utf-8: \\xff\n"
    )
    assert f"{banner}{log}" in done.stderr
    assert "pg18 failed" not in done.stderr
    assert done.stderr.endswith(
        f"{LABEL}: failed at: pg17\n"
        "  crates/lab-pg at pg17 failed — a suite that does not pass measures nothing\n"
    )
    assert "suite run(s)" not in done.stdout


def test_a_failed_major_s_lone_carriage_return_is_in_its_line(tmp_path: Path) -> None:
    """Its log is shown as it was written, a line at a newline alone (#3679)."""
    run = pgrx_test.Run(str(tmp_path), "lab-pg", 17)
    with (
        answering(lambda _: Answer(1, b"a\rb \xff\n")) as tools,
        pytest.raises(findings.RefusedError),
    ):
        pgrx_test.side_by_side([(run, {})])
    assert tools.err.endswith("its output follows ----\na\\rb \\xff\n")


def test_every_failed_major_is_listed(planted: Planted) -> None:
    """Both majors fail side by side: the list names each."""
    done = planted.run_measure(PLANT_FAIL="1")
    assert done.returncode == 1
    assert f"{LABEL}: failed at: pg17 pg18\n" in done.stderr


def test_lines_are_flushed_before_the_suite_and_the_hold(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """A line is out before what follows it on the other stream.

    The banner before the suite's own output, the leg line before the
    hold's lines on stderr.
    """
    planted.floor()
    out = flushed()
    done = planted.run_pgrx(PLANT_LH="18")
    assert done.returncode == 0, done.stderr
    banner = f"{LABEL}: crates/lab-pg at pg18\n"
    assert banner in out.at
    assert f"{banner}pgrx-pg18 100\n" in out.at


def test_side_by_side_banners_are_flushed_as_each_starts(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """Each concurrent banner is out before its suite starts."""
    out = flushed()
    done = planted.run_measure()
    assert done.returncode == 0, done.stderr
    first = f"{LABEL}: crates/lab-pg at pg17 (concurrent)\n"
    want = [first, f"{first}{LABEL}: crates/lab-pg at pg18 (concurrent)\n"]
    assert out.at[:2] == want


def test_a_pass_that_wrote_no_profile_is_refused_by_name(planted: Planted) -> None:
    """An extension that measured nothing must not read as held."""
    planted.floor()
    done = planted.run_pgrx(PLANT_NO_PROFILE="1")
    assert done.returncode == 1
    assert "pgrx-pg18" not in done.stdout
    assert (
        f"{LABEL}: pgrx-pg18: the suite passed and wrote no coverage profile — an"
        " extension\n  that measured nothing must not read as held (#1656)\n"
    ) in done.stderr


def test_a_report_with_no_total_is_refused_by_name(planted: Planted) -> None:
    """A report that counts no line must not become a floor."""
    planted.floor()
    done = planted.run_pgrx(PLANT_LF="0", PLANT_LH="0")
    assert done.returncode == 1
    assert (
        f"{LABEL}: pgrx-pg18: could not read a total from the report — a\n"
        "  measurement that reads nothing must not become a floor\n"
    ) in done.stderr
    assert "pgrx-pg18" not in done.stdout


def test_a_total_that_is_no_number_is_refused(planted: Planted) -> None:
    """The line and the report named, and no figure held (#3662)."""
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_pgrx(PLANT_LF="²", ORG_COVERAGE_REPORTS=str(reports))
    assert done.returncode == 1
    assert "pgrx-pg18" not in done.stdout
    assert done.stderr.endswith(
        f"{LABEL}: {reports}/lcov-pgrx-pg18.info: 'LF:²' is not an lcov LF record\n"
    )


def test_a_failed_report_is_its_status(planted: Planted) -> None:
    """cargo-llvm-cov's refusal is the run's, and no figure is read."""
    planted.floor()
    done = planted.run_pgrx(PLANT_REPORT_FAIL="1")
    assert done.returncode == REPORT_FAILED
    assert done.stderr.endswith(
        f"{LABEL}: pgrx-pg18: llvm-cov report exited {REPORT_FAILED}\n"
    )
    assert "pgrx-pg18" not in done.stdout


def test_a_failed_show_env_is_its_status(planted: Planted) -> None:
    """No instrumentation, no suite: show-env's own status."""
    planted.floor()
    done = planted.run_pgrx(PLANT_SHOW_ENV_FAIL="1")
    assert done.returncode == SHOW_ENV_FAILED
    assert done.stderr == (
        f"{LABEL}: cargo llvm-cov show-env --sh {coverage_run.REMAP}"
        f" exited {SHOW_ENV_FAILED}\n"
    )
    assert suites(done.log) == []


def test_no_profile_path_is_refused(planted: Planted) -> None:
    """show-env that exports no profile path names none, and builds nothing."""
    planted.floor()
    done = planted.run_pgrx(PLANT_NO_PROFILE_EXPORT="1")
    assert done.returncode == 1
    assert (f"{LABEL}: pg18: the profile path '' is not absolute —\n") in done.stderr
    assert suites(done.log) == []


def test_a_relative_profile_path_is_refused(planted: Planted) -> None:
    """The backends' working directory is deleted when pgrx stops them."""
    planted.floor()
    done = planted.run_pgrx(PLANT_PROFILE_DIR="")
    assert done.returncode == 1
    assert (
        f"{LABEL}: pg18: the profile path 'lab-%p-%m.profraw' is not absolute —\n"
        "  the backends write it inside the data directory pgrx deletes on"
        " shutdown\n"
    ) in done.stderr
    assert suites(done.log) == []


def test_a_directory_another_live_run_holds_is_refused(planted: Planted) -> None:
    """The planted row: nothing is cleaned or built, and the run is named.

    On main the run cleaned the other run's profiles and built into
    its directory.
    """
    planted.floor()
    target = measured_dir(planted, 18)
    target.mkdir(parents=True)
    other = planted.tmp / f"org-coverage-{os.getpid()}"
    other.mkdir()
    (target / ".org-coverage-owner").write_text(f"{other}\n")
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert (
        f"{target} is being measured by another run ({other}); wait for it to finish"
    ) in done.stderr
    assert "pgrx-pg18" not in done.stdout
    cleaned = [ln for ln in done.log if ln.startswith("cargo llvm-cov clean")]
    assert cleaned == []
    assert suites(done.log) == []


def test_a_refused_clean_builds_nothing(planted: Planted) -> None:
    """coverage_owner.py's clean, in the major's own directory, is red by name."""
    planted.floor()
    done = planted.run_pgrx(
        PLANT_CLEAN_ERR="warning: process didn't exit successfully: x\n"
    )
    assert done.returncode == 1
    assert (
        f"{LABEL}: the workspace clean of {measured_dir(planted, 18)} did not happen"
    ) in done.stderr
    assert suites(done.log) == []


def test_the_run_is_claimed_before_the_clean(planted: Planted) -> None:
    """A measured major records this run as its directory's owner."""
    planted.floor()
    done = planted.run_pgrx(PLANT_LH="17")
    assert done.returncode == 0, done.stderr
    owner = measured_dir(planted, 18) / ".org-coverage-owner"
    assert f"{planted.run_dir}\n" == owner.read_text()


def test_an_empty_run_is_red_by_name(planted: Planted) -> None:
    """Outside mise there is no run to claim for: red, naming it."""
    planted.monkeypatch.setattr(coverage_run, "outermost_mise", support.answers_none)
    planted.floor()
    done = planted.run_pgrx(ORG_COVERAGE_RUN="")
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: no mise runs this: the run a measured build directory is"
        " claimed for is mise's, so run test:pgrx through mise\n"
    )
    assert suites(done.log) == []


def test_the_run_claimed_is_the_callers(planted: Planted) -> None:
    """The run is read from the environment handed in, not the process's."""
    environ(
        planted.monkeypatch,
        {k: v for k, v in planted.env.items() if k != "ORG_COVERAGE_RUN"},
    )
    pgrx_test.measure(planted.env)
    owner = measured_dir(planted, 18) / ".org-coverage-owner"
    assert f"{planted.run_dir}\n" == owner.read_text()


def test_a_figure_with_no_profile_path_is_refused(tmp_path: Path) -> None:
    """No LLVM_PROFILE_FILE in the major's environment: the reader's refusal."""
    run = pgrx_test.Run(dir="crates/lab-pg", crate="lab-pg", major=18)
    with pytest.raises(findings.RefusedError, match=r"^LLVM_PROFILE_FILE must be set$"):
        pgrx_test.figure(run, {}, tmp_path)


def test_no_llvm_tools_is_red_by_name(planted: Planted) -> None:
    """A measured run needs the component, declared with the rust pin."""
    planted.floor()
    done = planted.run_pgrx(PLANT_NO_LLVM_TOOLS="1")
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: the extension is measured here and llvm-tools is missing —"
        " declare it with the rust pin in mise.rust.toml:\n"
        '  rust = { version = "1.xx.x", profile = "minimal",'
        ' components = "clippy,rustfmt,llvm-tools" }\n'
    )


def test_no_rustc_names_why(planted: Planted) -> None:
    """A measured directory names its compiler, so none is red (#1877)."""
    planted.floor()

    def no_rustc() -> str:
        message = "no rustc on PATH: planted"
        raise findings.RefusedError(message)

    planted.monkeypatch.setattr(gate_cache_key, "rustc_verbose", no_rustc)
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: no rustc on PATH: planted\n"


def test_a_rustc_that_cannot_be_started_names_why(
    planted: Planted, store: standins.Store
) -> None:
    """A rustc whose interpreter is gone: the system's words, nothing built."""
    planted.floor()
    rustc = store.toolchain(planted.bins / "rustc", "#!/nonexistent/interpreter\n")
    git_only = support.git_only(planted.tmp / "git-only")
    # No other directory holds a rustc: the start tries each one on PATH.
    alone = os.pathsep.join((str(planted.bins), git_only, "/usr/bin", "/bin"))
    done = planted.run_pgrx(PATH=alone)
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: [Errno 2] No such file or directory: '{rustc}'\n"
    assert suites(done.log) == []


@pytest.mark.parametrize("floor", [False, True], ids=["plain", "measured"])
def test_the_suite_is_given_git_s_variables_naming_no_repository(
    planted: Planted, *, floor: bool
) -> None:
    """Measured or not (#3943)."""
    if floor:
        planted.floor()
    done = planted.run_pgrx(PLANT_LH="17")
    assert done.returncode == 0, done.stderr
    given = Path(f"{planted.log}.git").read_text().splitlines()
    assert given == [*NO_REPOSITORY.values()]


def test_the_task_starts_one_cell_per_pinned_postgres(planted: Planted) -> None:
    """test:pgrx is one mise run of the cell task, over the pins (#3463)."""
    done = planted.run_every()
    assert done.returncode == 0, done.stderr
    assert done.log[-1] == (
        "mise run --continue-on-error"
        f" --matrix {PACKAGE}=17.12.0,18.7.0 test:pgrx:major"
    )
    assert suites(done.log) == []


def test_a_red_cell_is_the_tasks_status(planted: Planted) -> None:
    """Mise's own status is the task's."""
    status = 9
    assert planted.run_every(PLANT_CELLS_STATUS=str(status)).returncode == status


def test_the_cells_run_in_the_callers_environment(planted: Planted) -> None:
    """The pins are asked for, and the cells started, in the one handed over."""
    environ(planted.monkeypatch, planted.env)
    status = 9
    handed = {
        "PLANT_PINS": pins("17.12.0", "18.7.0"),
        "PLANT_CELLS_STATUS": str(status),
    }
    assert pgrx_test.every_cell(planted.env | handed) == status


@pytest.mark.parametrize(
    ("versions", "majors"),
    [
        pytest.param(["18.7.0"], "18", id="a declared major with no pin"),
        pytest.param([], "", id="no pin at all"),
        pytest.param(
            ["18.7.0", "17.12.0", "16.1.0"], "16,17,18", id="a pin nobody declares"
        ),
        pytest.param(
            ["17.12.0", "18.6.0", "18.7.0"], "17,18,18", id="a major pinned twice"
        ),
    ],
)
def test_pins_that_are_not_the_declared_majors_start_nothing(
    planted: Planted, versions: list[str], majors: str
) -> None:
    """The pins and the crate's features name the same majors, or it is red."""
    done = planted.run_every(PLANT_PINS=pins(*versions))
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: mise.pgrx.toml pins {PACKAGE} at majors [{majors}]; the crate"
        f" declares [17,18]\n{AGREE}"
    )
    assert not [ln for ln in done.log if ln.startswith("mise run")]


def test_a_pin_that_names_no_major_is_refused(planted: Planted) -> None:
    """`latest` is no major the crate could declare."""
    done = planted.run_every(PLANT_PINS=pins("latest"))
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: mise.pgrx.toml: the {PACKAGE} pin 'latest' names no Postgres major\n"
    )


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        ("{}", "the listing is not a list"),
        ('["18.7.0"]', "an entry is not an object"),
        ('[{"version": "18.7.0"}]', "requested_version is not a string"),
    ],
    ids=["no list", "a bare version", "no requested version"],
)
def test_a_listing_mise_did_not_shape_is_refused(
    planted: Planted, listing: str, why: str
) -> None:
    """What is not the shape is named, never passed over."""
    done = planted.run_every(PLANT_PINS=listing)
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: `mise -E pgrx ls --current --json {PACKAGE}`: {why}\n"
    )


@pytest.mark.parametrize(
    "label",
    ["", "18.7.0", "node@20", f"{PACKAGE}@latest", f"{PACKAGE}@18.7.0@node"],
)
def test_a_cell_that_names_no_postgres_is_refused(planted: Planted, label: str) -> None:
    """Started by hand, or over another tool: red, and the task to run named."""
    done = planted.run_pgrx(MISE_TASK_MATRIX=label)
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: MISE_TASK_MATRIX '{label}' names no pinned Postgres\n"
        "  test:pgrx runs this task once for each one the repository pins\n"
    )
    assert suites(done.log) == []


def test_outside_a_matrix_the_cell_is_refused() -> None:
    """Mise names no cell at all."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_test.cell_major({})
    assert str(refused.value) == "MISE_TASK_MATRIX '' names no pinned Postgres"


def test_the_fetch_runs_in_the_callers_environment(planted: Planted) -> None:
    """`measure` hands its own environment on, not the process's."""
    planted.floor()
    environ(planted.monkeypatch, planted.env)
    status = 7
    env = planted.env | {"PLANT_FETCH_STATUS": str(status)}
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_test.measure(env)
    assert refused.value.status == status


def test_a_named_reports_directory_is_made_and_reused(planted: Planted) -> None:
    """Its parents are made, and a directory already there is used."""
    planted.floor()
    reports = planted.tmp / "reports" / "pgrx"
    for _ in range(2):
        done = planted.run_pgrx(PLANT_LH="17", ORG_COVERAGE_REPORTS=str(reports))
        assert done.returncode == 0, done.stderr
        assert (reports / "lcov-pgrx-pg18.info").is_file()


def test_a_major_the_crate_does_not_declare_is_refused(planted: Planted) -> None:
    """The cell names a declared major, or the leg is red."""
    done = planted.run_pgrx(MISE_TASK_MATRIX=f"{PACKAGE}@16.1.0")
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: asked for pg16; the crate declares [17,18]\n"
    assert suites(done.log) == []


def test_no_cargo_manifest_tracked_skips(planted: Planted) -> None:
    """No Cargo.toml tracked: each task's own skip, and nothing asked of cargo."""
    planted.git("rm", "-q", "--cached", "Cargo.toml")
    for run in (planted.run_pgrx, planted.run_every):
        done = run()
        assert (done.returncode, done.stdout, done.stderr) == (
            0,
            f"{LABEL}: no Cargo.toml tracked, skipped\n",
            "",
        )
        assert done.log == []


def test_no_cargo_is_red_by_name(planted: Planted) -> None:
    """A tracked manifest and no cargo: the rust pin is missing."""
    git_only = planted.tmp / "git-only"
    git_only.mkdir()
    (git_only / "git").symlink_to(support.tool("git"))
    done = planted.run_pgrx(PATH=str(git_only))
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: {standins.unasked('cargo')}\n"


def test_no_extension_is_skipped(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """A workspace with no pgrx member runs nothing."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    said = flushed()
    done = planted.run_every(PLANT_PINS="[]")
    assert done.returncode == 0, done.stderr
    assert not done.stdout
    assert (
        said.at
        == [said.getvalue()]
        == [f"{LABEL}: no pgrx extension tracked, skipped\n"]
    )
    assert suites(done.log) == []


def test_no_extension_measures_nothing(planted: Planted) -> None:
    """The `pgrx` selector's run says the same skip, and gives no line."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    done = planted.run_measure()
    assert (done.returncode, planted.lines) == (0, [])
    assert done.stdout == f"{LABEL}: no pgrx extension tracked, skipped\n"


def test_an_extension_after_a_plain_crate_is_tested(planted: Planted) -> None:
    """A plain crate first in cargo's account is passed over, not the end."""
    planted.packages.reverse()
    planted.write_metadata()
    done = planted.run_pgrx()
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(f"{LABEL}: 1 suite run: crates/lab-pg(pg18)\n")


def test_derive_and_the_schema_snapshots_name_the_same_extensions(
    planted: Planted,
) -> None:
    """test:pgrx and lint:pg-schema read one surface, every member on it (#2676).

    The deleted CLIPPY_EXCLUDE names one of two extensions: neither
    derivation honours it, so both name both.
    """
    planted.packages.append(package("lab-pg-two", planted.tree, pgrx=True))
    planted.write_metadata()
    environ(planted.monkeypatch, planted.env | {"CLIPPY_EXCLUDE": "lab-pg"})
    owned = pg_snapshots.derive()
    tested = [crate.name for crate in pgrx_test.derive().crates]
    assert tested == [snapshot.name for snapshot in owned] == ["lab-pg", "lab-pg-two"]


def test_an_extension_with_no_directory_is_refused(planted: Planted) -> None:
    """Cargo reports a manifest outside the workspace: no directory to test in."""
    planted.packages[0]["manifest_path"] = "/elsewhere/Cargo.toml"
    planted.write_metadata()
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: lab-pg@1.0.0 is a pgrx extension cargo reports no directory for\n"
    )


def test_a_failed_metadata_is_cargos_status(planted: Planted) -> None:
    """A failed derivation never reads as a workspace with no extension (#813)."""
    done = planted.run_pgrx(PLANT_METADATA_FAIL="1")
    assert done.returncode == METADATA_FAILED
    assert "skipped" not in done.stdout


@pytest.mark.parametrize(
    ("target", "said"),
    [
        (None, "cargo metadata's target_directory is not a string"),
        ("/t\0", "cargo metadata's target_directory is not a path"),
        ("", "cargo metadata named no target_directory — nowhere to measure Rust into"),
    ],
)
def test_metadata_naming_no_target_is_refused(
    planted: Planted, target: str | None, said: str
) -> None:
    """Cargo's target directory is where every major's directory goes."""
    planted.write_metadata(target_directory=target)
    done = planted.run_pgrx()
    assert (done.returncode, done.stderr) == (1, f"{LABEL}: {said}\n")


def test_metadata_that_is_not_json_is_the_reads_refusal(planted: Planted) -> None:
    """The read's own decoder refuses it, before anything else reads it."""
    planted.metadata.write_text("not json")
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert done.stderr.startswith(f"{LABEL}: cargo metadata did not give JSON\n")


def test_a_failed_fetch_is_its_status(planted: Planted) -> None:
    """The fetch runs once, before anything compiles."""
    status = 7
    done = planted.run_pgrx(PLANT_FETCH_STATUS=str(status))
    assert done.returncode == status
    assert done.stderr == f"{LABEL}: cargo fetch --locked exited {status}\n"
    assert suites(done.log) == []


def test_a_refused_check_compiles_nothing(planted: Planted) -> None:
    """pgrx_env.py's SDK and ICU check refuses: no suite runs (#1774)."""

    def refuse(_majors: str, _env: object) -> dict[str, str]:
        raise findings.RefusedError(PLANTED)

    planted.monkeypatch.setattr(pgrx_env, "check", refuse)
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert suites(done.log) == []


@pytest.mark.parametrize("floor", [False, True])
def test_a_major_that_cannot_be_provisioned_compiles_nothing(
    planted: Planted, *, floor: bool
) -> None:
    """pgrx_env.py's major_env refuses, measured or plain: no suite runs."""
    if floor:
        planted.floor()

    def refuse(_major: str, _env: object) -> dict[str, str]:
        raise findings.RefusedError(PLANTED)

    planted.monkeypatch.setattr(pgrx_env, "major_env", refuse)
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert suites(done.log) == []


def test_an_unpinned_major_compiles_nothing(planted: Planted) -> None:
    """pgrx_postgres.py's plan refuses: every pin is checked first (#1940)."""
    planted.pins = None
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: {PLANTED}\n{LABEL}: the majors 18 could not be readied (above)\n"
    )
    assert suites(done.log) == []


def test_a_failed_listing_is_mises_status(planted: Planted) -> None:
    """`mise ls` refused: its status, and nothing compiled."""
    status = 6
    done = planted.run_pgrx(PLANT_MISE_STATUS=str(status))
    assert done.returncode == status
    assert suites(done.log) == []


def test_with_no_task_named_the_findings_name_the_command_s_own(
    planted: Planted,
) -> None:
    """Run outside mise, the findings name the task each is the body of."""
    # Set first, so the teardown removes what the command names.
    planted.monkeypatch.setenv("MISE_TASK_NAME", "recorded")
    del planted.env["MISE_TASK_NAME"]
    done = planted.run_pgrx(MISE_TASK_MATRIX=f"{PACKAGE}@16.1.0")
    assert done.stderr == (
        "test:pgrx:major: asked for pg16; the crate declares [17,18]\n"
    )
    done = planted.run_every(PLANT_PINS=pins("latest"))
    assert done.stderr.startswith(f"{LABEL}: mise.pgrx.toml: the {PACKAGE} pin")


class FannedPlan(Planted):
    """`ORG_PGRX_FANNED` is the plan's JSON, decoded, never taken apart (#1880).

    The value is `belt pgrx-plan`'s stdout as the workflow hands it on:
    mise's matrix, a cell per pinned Postgres (#3463). The rows refuse
    what is not that shape by name; the producer's own output is read in
    tests/repo/test_pgrx_matrix.py.
    """

    declares: ClassVar[tuple[int, ...]] = (15, 16, 17, 18)


@pytest.fixture
def fanned_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    bins: Path,
) -> FannedPlan:
    """Give each row its own FannedPlan.

    Returns:
        The row's FannedPlan.

    """
    return FannedPlan(tmp_path, monkeypatch, capfd, env=env, bins=bins)


def plan(*versions: str) -> str:
    """Spell the plan as `mise run --matrix-json` prints it.

    Returns:
        The JSON.

    """
    return json.dumps({"include": [{PACKAGE: version} for version in versions]})


def test_a_plan_of_the_declared_majors_starts_nothing(fanned_plan: FannedPlan) -> None:
    """The gate's jobs run the cells, so mise is asked for neither pins nor a run."""
    done = fanned_plan.run_every(
        ORG_PGRX_FANNED=plan("18.7.0", "17.12.0", "16.16.0", "15.20.0"),
        PLANT_PINS="not asked",
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"{LABEL}: run by the gate's fan-out, one leg per major: 15,16,17,18\n"
    )
    assert not [ln for ln in done.log if ln.startswith("mise run")]


def test_a_plan_that_missed_a_major_is_red_by_name(fanned_plan: FannedPlan) -> None:
    """A major with no leg is a major nothing tested (#1148)."""
    done = fanned_plan.run_every(ORG_PGRX_FANNED=plan("16.16.0", "15.20.0", "17.12.0"))
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: the gate planned legs for majors [15,16,17]; the crate declares"
        f" [15,16,17,18]\n{AGREE}"
    )


def test_an_empty_plan_for_declared_majors_is_red(fanned_plan: FannedPlan) -> None:
    """Pins mise did not see plan no job, and the skipped job is not green."""
    done = fanned_plan.run_every(ORG_PGRX_FANNED="[]")
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: the gate planned legs for majors []; the crate declares"
        f" [15,16,17,18]\n{AGREE}"
    )


def test_a_plan_for_a_tree_with_no_extension_is_red(planted: Planted) -> None:
    """A Postgres is pinned and no crate is built against it."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    done = planted.run_every(ORG_PGRX_FANNED=plan("18.7.0"))
    assert done.returncode == 1
    assert "for majors [18]; the crate declares []\n" in done.stderr


def test_an_empty_plan_for_no_extension_is_skipped(planted: Planted) -> None:
    """Nothing planned, nothing declared: the plain skip, nothing held."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    done = planted.run_every(ORG_PGRX_FANNED="[]")
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{LABEL}: no pgrx extension tracked, skipped\n"


@pytest.mark.parametrize("value", ["", '["15"]', '{"include":[{"node":"20"}]}'])
def test_a_value_that_is_not_the_plans_shape_is_refused(
    fanned_plan: FannedPlan, value: str
) -> None:
    """Nothing, a list of majors and another tool's matrix are refused by name."""
    done = fanned_plan.run_every(ORG_PGRX_FANNED=value)
    assert done.returncode == 1
    assert done.stderr.startswith(
        f"{LABEL}: ORG_PGRX_FANNED '{value}' is not a matrix of Postgres versions: "
    )


class CoverageMeasure:
    """`belt coverage-measure`'s `pgrx` selectors, called in this process.

    The measurement is test:pgrx's own run (#2444), over the planted
    tree and its stand-ins; coverage:check leaves the extension to it.
    """

    def __init__(self, planted: Planted, *, env: support.Env) -> None:
        """Hold the tree and the environment a task is given."""
        self.planted = planted
        self.env = env() | {
            "PATH": planted.env["PATH"],
            "RUSTUP_TOOLCHAIN": "stable",
            "PLANT_LOG": str(planted.log),
            "PLANT_METADATA": str(planted.metadata),
            "ORG_COVERAGE_RUN": str(planted.run_dir),
        }

    def measure(
        self,
        argv: list[str],
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        **env: str,
    ) -> tuple[Measured, list[str]]:
        """Call `belt coverage-measure` in this process, in the planted tree.

        Returns:
            The measurement and the stubs' call log.

        """
        done = measure_in(
            self.planted.tree,
            self.env | env,
            argv,
            monkeypatch=monkeypatch,
            capfd=capfd,
        )
        return done, self.planted.log.read_text().splitlines()


@pytest.fixture
def coverage_measure(planted: Planted, env: support.Env) -> CoverageMeasure:
    """Give each row its own CoverageMeasure.

    Returns:
        The row's CoverageMeasure.

    """
    return CoverageMeasure(planted, env=env)


def test_the_pgrx_selector_prints_one_line_per_declared_major(
    coverage_measure: CoverageMeasure,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every major, measured, stdout holding the leg lines and no more."""
    done, log = coverage_measure.measure(["coverage:adopt", "pgrx"], monkeypatch, capfd)
    assert done.returncode == 0, done.stderr
    want = ["pgrx-pg17 77.77777777777777", "pgrx-pg18 77.77777777777777"]
    got = sorted(done.stdout.splitlines())
    assert want == got
    assert len(suites(log)) == 2


def test_the_majors_selector_lists_what_the_pgrx_selector_measures(
    coverage_measure: CoverageMeasure,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """pgrx-majors: the same majors, one per line, and no suite run (#1692)."""
    done, log = coverage_measure.measure(
        ["release:coverage-floor", "pgrx-majors"], monkeypatch, capfd
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "17\n18\n"
    assert not suites(log), log


def test_the_pgrx_selector_holds_no_floor(
    coverage_measure: CoverageMeasure,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Adoption and the release derive the floor; measuring is not holding."""
    coverage_measure.planted.floor()
    done, _ = coverage_measure.measure(["coverage:adopt", "pgrx"], monkeypatch, capfd)
    assert done.returncode == 0, done.stderr
    assert "below its derived floor" not in done.stderr
