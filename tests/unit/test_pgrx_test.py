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

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

from belt import (
    coverage_run,
    findings,
    gate_cache_key,
    launcher,
    pg_snapshots,
    pgrx_env,
    pgrx_plan,
    pgrx_test,
)
from tests.support import shared as support
from tests.support.coverage_tasks import Measured, measure_in
from tests.support.pgrx_test import (
    CARGO_STUB,
    LABEL,
    MAJORS,
    PLANTED,
    Planted,
    environ,
    floor_text,
    package,
    suites,
)

if TYPE_CHECKING:
    from collections.abc import Callable


# The statuses the stub cargo exits with when a row plants a failure.
METADATA_FAILED = 3
SHOW_ENV_FAILED = 4
REPORT_FAILED = 5


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    rustc: support.Rustc,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, capfd, env=env, rustc=rustc)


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
        "cargo llvm-cov report -p lab-pg --lcov --output-path "
        f"{reports}/lcov-pgrx-pg18.info|"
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


def test_every_declared_major_side_by_side_holds_its_own(planted: Planted) -> None:
    """The local form: each major its own target dir and its own line."""
    planted.floor()
    reports = planted.tmp / "reports"
    done = planted.run_pgrx(
        ORG_PGRX_MAJOR="", PLANT_LH="18", ORG_COVERAGE_REPORTS=str(reports)
    )
    assert done.returncode == 0, done.stderr
    figures = (reports / "coverage-figures.txt").read_text()
    assert figures == "pgrx-pg17 100\npgrx-pg18 100\n"
    assert done.stdout == (
        f"{LABEL}: crates/lab-pg at pg17 (concurrent)\n"
        f"{LABEL}: crates/lab-pg at pg18 (concurrent)\n"
        "pgrx-pg17 100\npgrx-pg18 100\n"
        f"{LABEL}: 2 suite run(s): crates/lab-pg(pg17) crates/lab-pg(pg18)\n"
    )
    for major in MAJORS:
        assert f"{LABEL}: pgrx-pg{major} leg holds its floor 80.0 (100%)" in done.stderr
    targets = sorted(ln.split("|target=")[1].split("|")[0] for ln in suites(done.log))
    want = [str(measured_dir(planted, 17)), str(measured_dir(planted, 18))]
    assert want == targets


def test_side_by_side_plain_runs_take_a_directory_each(planted: Planted) -> None:
    """No floor, every major: `pgrx-pgNN` under cargo's target, each its own."""
    done = planted.run_pgrx(ORG_PGRX_MAJOR="")
    assert done.returncode == 0, done.stderr
    targets = sorted(ln.split("|target=")[1].split("|")[0] for ln in suites(done.log))
    want = [str(planted.tree / "target" / f"pgrx-pg{m}") for m in MAJORS]
    assert want == targets
    crate = planted.tree / "crates" / "lab-pg"
    assert all(f"|cwd={crate}|" in ln for ln in suites(done.log)), done.log
    assert done.stdout.endswith(
        f"{LABEL}: 2 suite run(s): crates/lab-pg(pg17) crates/lab-pg(pg18)\n"
    )
    assert "pgrx-pg17 " not in done.stdout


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
    done = planted.run_pgrx(ORG_PGRX_MAJOR="", PLANT_LH="18")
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
    """Side by side plain, side by side measured, and one major alone (#1774)."""
    parent = {
        "BINDGEN_EXTRA_CLANG_ARGS": "parent-b",
        "CFLAGS": "parent-c",
        "PLANT_LH": "18",
    }
    shapes: tuple[tuple[dict[str, str], str, tuple[int, ...]], ...] = (
        ({"ORG_PGRX_MAJOR": ""}, "17,18", (17, 18)),
        ({}, "18", (18,)),
    )
    for env, checked, majors in shapes:
        for floor in (False, True):
            if floor:
                planted.floor()
            Path(f"{planted.log}.icu").unlink(missing_ok=True)
            done = planted.run_pgrx(**(parent | env))
            assert done.returncode == 0, done.stderr
            want: list[str] = [f"icu-check [{checked}]", *flags(*majors)]
            assert want == planted.icu()
            (planted.tree / ".coverage-floor").unlink(missing_ok=True)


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
    assert "|target=|profile=" in suite
    coverage = [ln for ln in done.log if ln.startswith("cargo llvm-cov")]
    assert coverage == []


def test_measure_runs_every_major_instrumented_and_holds_nothing(
    planted: Planted,
) -> None:
    """`measure`: the `pgrx` selector's run, with a floor and none held."""
    planted.floor()
    planted.log.write_text("")
    env = planted.env | {"ORG_PGRX_MAJOR": ""}
    environ(planted.monkeypatch, env)
    planted.capfd.readouterr()
    lines = pgrx_test.measure(env)
    assert lines == ["pgrx-pg17 77.77777777777777", "pgrx-pg18 77.77777777777777"]
    out, err = planted.capfd.readouterr()
    assert not [ln for ln in out.splitlines() if ln.startswith("pgrx-pg")]
    assert "below its derived floor" not in err
    assert len(suites(planted.log.read_text().splitlines())) == 2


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


@pytest.mark.parametrize("floor", [False, True])
def test_a_failed_major_side_by_side_prints_its_output(
    planted: Planted, *, floor: bool
) -> None:
    """Each failed major's log follows its banner, then the list of them."""
    if floor:
        planted.floor()
    done = planted.run_pgrx(ORG_PGRX_MAJOR="", PLANT_FAIL_AT="pg17")
    assert done.returncode == 1
    banner = f"---- {LABEL}: pg17 failed; its output follows ----\n"
    log = (
        "test tests::pg_answers ... ok\n"
        "pgrx: the suite's own stderr\n"
        "not utf-8: \ufffd\n"
    )
    assert f"{banner}{log}" in done.stderr
    assert "pg18 failed" not in done.stderr
    measures = (
        "  crates/lab-pg at pg17 failed — a suite that does not pass measures nothing\n"
    )
    tail = f"{LABEL}: failed at: pg17\n" + (measures if floor else "")
    assert done.stderr.endswith(tail)
    assert "suite run(s)" not in done.stdout


def test_every_failed_major_is_listed(planted: Planted) -> None:
    """Both majors fail side by side: the list names each."""
    done = planted.run_pgrx(ORG_PGRX_MAJOR="", PLANT_FAIL="1")
    assert done.returncode == 1
    assert done.stderr.endswith(f"{LABEL}: failed at: pg17 pg18\n")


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
    done = planted.run_pgrx(ORG_PGRX_MAJOR="")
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


LCOV_TOTALS: list[tuple[str, str]] = [
    ("LF:3\nLH:1\nend_of_record\nLF:1\nLH:1\n", "50"),
    ("LF:1\nLH:1\n", "100"),
    ("LF:0\nLH:0\n", ""),
    ("LF:4\nLH:2\nLH:1:0\n", ""),
]


@pytest.mark.parametrize(("report", "want"), LCOV_TOTALS)
def test_a_total_is_every_record_summed(tmp_path: Path, report: str, want: str) -> None:
    """Each file's record counts; a count that is not a number reads none."""
    lcov = tmp_path / "lcov.info"
    lcov.write_text(report)
    assert pgrx_test.total(lcov) == want


def test_a_report_that_is_not_there_totals_nothing(tmp_path: Path) -> None:
    """Unreadable, it totals nothing, and the figure is refused."""
    assert not pgrx_test.total(tmp_path / "lcov.info")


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
        f"{LABEL}: {' '.join(coverage_run.SHOW_ENV)} exited {SHOW_ENV_FAILED}\n"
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
    stub = planted.bins / "cargo"
    stub.write_text(
        CARGO_STUB.replace(
            '"llvm-cov clean") ;;',
            '"llvm-cov clean") echo "warning: process didn\'t exit successfully: x" >&2'
            " ;;",
        )
    )
    done = planted.run_pgrx()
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
    """Outside the belt there is no run to claim for: red, naming it."""
    planted.floor()
    done = planted.run_pgrx(ORG_COVERAGE_RUN="")
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: ORG_COVERAGE_RUN must be set (the run a measured build"
        " directory is claimed for; the belt's [env] names it, so run this"
        " through mise)\n"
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
        " declare it with the rust pin in mise.toml:\n"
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


def test_a_rustc_that_cannot_be_started_names_why(planted: Planted) -> None:
    """A rustc whose interpreter is gone: the system's words, nothing built."""
    planted.floor()
    (planted.bins / "rustc").write_text("#!/nonexistent/interpreter\n")
    git_only = support.git_only(planted.tmp / "git-only")
    # No other directory holds a rustc: the start tries each one on PATH.
    alone = os.pathsep.join((str(planted.bins), git_only, "/usr/bin", "/bin"))
    done = planted.run_pgrx(PATH=alone)
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: [Errno 2] No such file or directory: 'rustc'\n"
    assert suites(done.log) == []


def test_no_major_named_runs_every_major(planted: Planted) -> None:
    """ORG_PGRX_MAJOR unset is the local form: every declared major."""
    planted.log.write_text("")
    environ(planted.monkeypatch, planted.env)
    planted.capfd.readouterr()
    assert launcher.ended(lambda: pgrx_test.main([])) == 0
    out = planted.capfd.readouterr().out
    assert out.endswith(
        f"{LABEL}: 2 suite run(s): crates/lab-pg(pg17) crates/lab-pg(pg18)\n"
    )


def test_the_fetch_runs_in_the_callers_environment(planted: Planted) -> None:
    """`measure` hands its own environment on, not the process's."""
    planted.floor()
    environ(planted.monkeypatch, planted.env)
    status = 7
    env = planted.env | {"ORG_PGRX_MAJOR": "", "PLANT_FETCH_STATUS": str(status)}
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


def test_help_names_the_command_and_what_it_runs(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the one argument, and it says what the command is."""
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as done:
        pgrx_test.main(["--help"])
    assert done.value.code == 0
    assert capsys.readouterr().out == (
        "usage: belt pgrx-test [-h]\n"
        "\n"
        "the pgrx extension's own suite\n"
        "\n"
        "options:\n"
        "  -h, --help  show this help message and exit\n"
    )


def test_a_major_the_crate_does_not_declare_is_refused(planted: Planted) -> None:
    """ORG_PGRX_MAJOR names a declared major, or the leg is red."""
    done = planted.run_pgrx(ORG_PGRX_MAJOR="16")
    assert done.returncode == 1
    assert done.stderr == f"{LABEL}: asked for pg16; the crate declares [17,18]\n"
    assert suites(done.log) == []


def test_no_cargo_manifest_tracked_skips(planted: Planted) -> None:
    """No Cargo.toml tracked: the task's own skip, and nothing asked of cargo."""
    planted.git("rm", "-q", "--cached", "Cargo.toml")
    done = planted.run_pgrx()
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
    assert done.stderr == (
        f"{LABEL}: Cargo.toml present but cargo missing — pin rust in mise.toml\n"
    )


def test_no_extension_is_skipped(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """A workspace with no pgrx member runs nothing."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    said = flushed()
    done = planted.run_pgrx()
    assert done.returncode == 0, done.stderr
    assert not done.stdout
    assert (
        said.at
        == [said.getvalue()]
        == [f"{LABEL}: no pgrx extension tracked, skipped\n"]
    )
    assert suites(done.log) == []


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


def test_metadata_naming_no_target_is_refused(planted: Planted) -> None:
    """Cargo's target directory is where every major's directory goes."""
    planted.write_metadata(target_directory=None)
    done = planted.run_pgrx()
    assert done.returncode == 1
    assert done.stderr.startswith(f"{LABEL}: cargo metadata: target_directory")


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
    done = planted.run_pgrx(ORG_PGRX_MAJOR="")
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


def test_with_no_task_named_the_findings_are_test_pgrx(planted: Planted) -> None:
    """Run outside mise, the findings name the task this is the body of."""
    # Set first, so the teardown removes what the command names.
    planted.monkeypatch.setenv("MISE_TASK_NAME", "recorded")
    del planted.env["MISE_TASK_NAME"]
    done = planted.run_pgrx(ORG_PGRX_MAJOR="16")
    assert done.stderr == f"{LABEL}: asked for pg16; the crate declares [17,18]\n"


class FannedPlan(Planted):
    """`ORG_PGRX_FANNED` is the plan's JSON, decoded, never taken apart (#1880).

    The value is `belt pgrx-plan`'s stdout as the workflow hands it on: a
    JSON array of major strings. The rows feed the producer's own
    output in, and refuse what is not that shape by name.
    """

    declares: ClassVar[tuple[int, ...]] = (15, 16, 17, 18)


@pytest.fixture
def fanned_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    rustc: support.Rustc,
) -> FannedPlan:
    """Give each row its own FannedPlan.

    Returns:
        The row's FannedPlan.

    """
    return FannedPlan(tmp_path, monkeypatch, capfd, env=env, rustc=rustc)


def test_the_producers_stdout_holds_against_the_declaration(
    fanned_plan: FannedPlan,
) -> None:
    """`belt pgrx-plan`'s literal stdout for pg15 to pg18 is the planned list."""
    environ(fanned_plan.monkeypatch, fanned_plan.env)
    fanned_plan.capfd.readouterr()
    assert pgrx_plan.main([]) == 0
    plan = fanned_plan.capfd.readouterr().out
    assert plan == '["15","16","17","18"]\n'
    done = fanned_plan.run_pgrx(ORG_PGRX_FANNED=plan)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"{LABEL}: run by the gate's fan-out, one leg per major: 15,16,17,18\n"
    )
    assert suites(done.log) == []


def test_a_plan_that_missed_a_major_is_red_by_name(fanned_plan: FannedPlan) -> None:
    """A major with no leg is a major nothing tested (#1148)."""
    done = fanned_plan.run_pgrx(ORG_PGRX_FANNED='["16","15","17"]')
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: the gate planned legs for majors [15,16,17]; the crate declares"
        " [15,16,17,18]\n"
        "  the legs are planned before the toolchain exists and checked here,"
        " where it\n"
        "  does — a major with no leg is a major nothing tested (#1148)\n"
    )
    assert suites(done.log) == []


def test_an_empty_plan_for_no_extension_is_skipped(planted: Planted) -> None:
    """Nothing planned, nothing declared: the plain skip, nothing held."""
    planted.packages = [package("core", planted.tree, pgrx=False)]
    planted.write_metadata()
    done = planted.run_pgrx(ORG_PGRX_FANNED="[]")
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{LABEL}: no pgrx extension tracked, skipped\n"


@pytest.mark.parametrize("value", ["[15]", '"15"', "15,16", ""])
def test_a_value_that_is_not_the_plans_shape_is_refused(
    fanned_plan: FannedPlan, value: str
) -> None:
    """A number, a bare string, a comma list and nothing are refused by name."""
    done = fanned_plan.run_pgrx(ORG_PGRX_FANNED=value)
    assert done.returncode == 1
    assert (
        f"{LABEL}: ORG_PGRX_FANNED '{value}' is not a JSON array of"
        " canonical major strings\n"
    ) == done.stderr
    assert suites(done.log) == []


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
    done, log = coverage_measure.measure(
        ["coverage:adopt", "pgrx"], monkeypatch, capfd, ORG_PGRX_MAJOR="18"
    )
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
