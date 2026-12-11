"""Table tests for `belt coverage-measure` (#2191).

The rows that measure a whole planted tree live with the tasks they
serve (test_coverage_tasks.py, test_coverage_go_rust.py,
test_coverage_branches.py, test_plpgsql_coverage.py, test_pgrx_test.py)
and call the command in this process. These rows hold each branch no
planted tree reached: every one calls `main` in process, with the tree's
facts and the legs' tools planted per row, and asserts its message, not
just its status.
"""

from __future__ import annotations

import os
import subprocess
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest

from belt import (
    coverage_floor,
    coverage_measure,
    coverage_run,
    decoded,
    findings,
    gate_cache_key,
    gate_surface,
    launcher,
    pgrx_test,
    pytest_env,
    rust_task,
    tracked,
)
from tests import support

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

LABEL = "coverage:test"
READS_NOTHING = "  measurement that reads nothing must not become a floor\n"
# The loader's refusal of a report that holds `not json`.
NOT_JSON = "Expecting value: line 1 column 1 (char 0)"
# cargo metadata's roots, and no member.
WORKSPACE = '{"workspace_root": "/w", "target_directory": "/w/target"}'
NOTHING: list[str] = []


class Row:
    """A planted working directory, a PATH of stubs, and the command."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Run from an empty directory, the stubs first on PATH, no task named."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        self.run = tmp_path / "run"
        monkeypatch.chdir(self.tree)
        monkeypatch.setenv("PATH", f"{self.stubs}{os.pathsep}{os.environ['PATH']}")
        for name in (
            "MISE_TASK_NAME",
            "ORG_FINDINGS",
            "ORG_COVERAGE_DISCOVER",
            "ORG_COVERAGE_REPORTS",
            "COVERAGE_EXCLUDE",
            "FUZZ_TOOLCHAIN",
            "GITHUB_JOB",
        ):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("ORG_COVERAGE_RUN", str(self.run))
        monkeypatch.setenv("ORG_COVERAGE_REPORTS", str(tmp_path / "reports"))

    def stub(self, name: str, text: str) -> None:
        """Put a stand-in tool on PATH."""
        path = self.stubs / name
        path.write_text(f"#!/usr/bin/env bash\n{text}")
        path.chmod(0o755)

    def tracks(self, *names: str) -> None:
        """Answer `tracked.has` for exactly these paths."""
        self.monkeypatch.setattr(tracked, "has", Tracks(names))

    def facts(
        self,
        *,
        python_test: bool = False,
        ts_runner: str = "",
        ts_test: bool = False,
        recorded: tuple[str, ...] = (),
        test_task: bool = False,
    ) -> None:
        """Answer the tree's facts: no suite, no runner, no record, unless given."""
        facts = coverage_measure.Tree(
            python_test, ts_runner, ts_test, recorded, test_task
        )
        self.monkeypatch.setattr(coverage_measure, "tree_facts", Answer(facts))

    def main(self, *argv: str) -> tuple[int, str, str]:
        """Call the command in this process.

        Returns:
            Its status and the two streams.

        """
        self.capfd.readouterr()
        status = launcher.ended(lambda: coverage_measure.main([LABEL, *argv]))
        out, err = self.capfd.readouterr()
        return status, out, err


@pytest.fixture
def row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Row:
    """Give each row its own planted directory.

    Returns:
        The row.

    """
    return Row(tmp_path, monkeypatch, capfd)


class Answer[T]:
    """Stand in for a function that always answers one value."""

    def __init__(self, value: T) -> None:
        """Hold the value."""
        self.value = value

    def __call__(self, *_args: object, **_kwargs: object) -> T:
        """Answer the value, whatever was asked.

        Returns:
            The value.

        """
        return self.value


class Tracks:
    """Stand in for `tracked.has`: exactly these paths are tracked."""

    def __init__(self, names: tuple[str, ...]) -> None:
        """Hold the paths."""
        self.names = names

    def __call__(self, path: str) -> bool:
        """Say whether the path is among them.

        Returns:
            True when it is.

        """
        return path in self.names


# Go: the tool, the profile's total, and the tools' own failures.


def test_go_missing_is_red_by_name(row: Row) -> None:
    """go.mod tracked and no go on PATH: the remedy, nothing measured."""
    row.tracks("go.mod")
    row.facts()
    row.monkeypatch.setenv("PATH", str(row.stubs))
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == f"{LABEL}: go.mod present but go missing — pin go in mise.toml\n"


def test_a_profile_with_no_total_is_refused(row: Row) -> None:
    """`go tool cover` printing no total line: no figure becomes a floor."""
    row.tracks("go.mod")
    row.facts()
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    row.stub("go", 'case "$1" in test) exit 0 ;; tool) echo "mode: atomic" ;; esac\n')
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err.endswith(
        f"{LABEL}: could not read a total from the Go profile — a\n{READS_NOTHING}"
    )
    assert f"{LABEL}: go: no test task: measuring `go test ./...`\n" in err


def test_a_mise_that_cannot_answer_is_red_not_no_test_task(row: Row) -> None:
    """A mise exiting 1 on the task query ends the Go leg red in its words.

    It is never "no test task", which would measure `go test ./...` in
    place of the repository's own suite (#2360).
    """
    row.tracks("go.mod")
    row.facts()
    row.stub("mise", 'echo "mise ERROR could not load the config" >&2\nexit 1\n')
    row.stub("go", "exit 0\n")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: 'mise tasks ls --hidden --json' failed (exit 1): mise ERROR"
        " could not load the config\n"
    )


def test_a_failed_go_tool_is_its_status(row: Row) -> None:
    """The merge failing ends the measurement with the tool's own status."""
    row.tracks("go.mod")
    row.facts()
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    (row.run / "go").mkdir(parents=True)
    (row.run / "go" / "covcounters.x").touch()
    failed = 7
    row.stub("go", f"exit {failed}\n")
    status, out, _ = row.main()
    assert status == failed
    assert not out


# Rust: the report, the export, the merged report, the surface's guards.


def rust_row(row: Row, *, profile: bool = True) -> Path:
    """Plant a Rust tree whose run `measured` instrumented.

    Returns:
        The directory the profiles are in.

    """
    row.tracks("Cargo.toml")
    row.facts()
    row.monkeypatch.setattr(
        coverage_measure, "rust_surface", Answer(coverage_measure.Surface())
    )
    profiles = row.tmp / "profiles"
    profiles.mkdir()
    (row.run / "rust").mkdir(parents=True)
    if profile:
        (profiles / "a.profraw").touch()
    env = {"LLVM_PROFILE_FILE": str(profiles / "x-%p.profraw")}
    row.monkeypatch.setattr(coverage_run, "rust_env", Answer(env))
    return profiles


def test_a_rust_report_with_no_lines_is_refused(row: Row) -> None:
    """A report with no LF line found reads nothing: refused."""
    rust_row(row)
    row.stub("cargo", ': > "${@: -1}"\n')
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err.endswith(
        f"{LABEL}: could not read a total from the Rust report — a\n{READS_NOTHING}"
    )


def test_the_merged_report_is_read_in_place_of_the_profiles(row: Row) -> None:
    """A split leg's merged rust-lcov.info: copied and read, no report run."""
    rust_row(row, profile=False)
    (row.run / "rust-lcov.info").write_text("LF:4\nLH:1\n")
    row.stub("cargo", "exit 99\n")
    status, out, err = row.main()
    assert status == 0, err
    assert out == "rust 25\n"
    reports = row.tmp / "reports"
    assert (reports / "lcov.info").read_text() == "LF:4\nLH:1\n"


def test_an_export_with_no_measured_rust_keeps_nothing(row: Row) -> None:
    """A row that built no Rust says so and passes; no report is rendered."""
    rust_row(row, profile=False)
    row.stub("cargo", "exit 99\n")
    status, out, err = row.main("rust-export")
    assert status == 0, err
    assert not out
    assert (
        err == f"{LABEL}: rust-export: this row ran no measured Rust, nothing to keep\n"
    )


def test_an_export_keeps_the_rows_report_in_the_run(row: Row) -> None:
    """The row's report goes into the run it keeps, named; stdout stays empty."""
    rust_row(row)
    (row.run / "rust-lcov.info").write_text("an earlier row's\n")
    row.stub("cargo", 'echo "LF:2" > "${@: -1}"\necho cargo spoke\n')
    status, out, err = row.main("rust-export")
    kept = row.run / "rust-lcov.info"
    assert status == 0, err
    assert not out
    assert err == f"cargo spoke\n{LABEL}: rust-export: kept {kept}\n"
    assert kept.read_text() == "LF:2\n"


def test_a_failed_rust_environment_is_red(row: Row) -> None:
    """The environment's own refusal ends the leg, nothing measured."""
    rust_row(row)

    def refused(_label: str) -> dict[str, str]:
        raise findings.RefusedError(PLANTED)

    row.monkeypatch.setattr(coverage_run, "rust_env", refused)
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err.endswith(f"{PLANTED}\n")


def test_llvm_tools_missing_on_the_stable_pin_names_the_pin(row: Row) -> None:
    """The stable pin's remedy, rustup listing no llvm-tools."""
    row.tracks("Cargo.toml")
    row.facts()
    row.stub("rustup", "echo rust-std\n")
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: llvm-tools component missing — declare it with the\n"
        '  rust pin in mise.toml: rust = { version = "1.xx.x", components ='
        ' "llvm-tools" }\n'
        "  (installed with the toolchain, before tasks run — never mid-run)\n"
    )


NIGHTLY = "nightly-2026-07-20"


def test_llvm_tools_missing_on_the_nightly_names_the_nightly(row: Row) -> None:
    """rust-branches asks the nightly's listing, and names its pin."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    row.stub(
        "rustup",
        f'[[ $1 == toolchain ]] && echo "{NIGHTLY}-aarch64-apple-darwin"\n'
        f'[[ $* == "component list --installed --toolchain {NIGHTLY}" ]]'
        " && echo rust-src\nexit 0\n",
    )
    status, out, err = row.main("rust-branches")
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: llvm-tools component missing on {NIGHTLY} — declare it with\n"
        "  the nightly's pin in mise.toml:\n"
        f'    {{ version = "{NIGHTLY}", components = "rust-src,llvm-tools" }}\n'
        "  (installed with the toolchain, before tasks run — never mid-run)\n"
    )


def test_no_target_directory_is_red_by_name(row: Row) -> None:
    """Cargo naming no target directory: nowhere to measure into."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    row.stub("rustup", f"echo {NIGHTLY}\n")
    row.monkeypatch.setattr(
        coverage_measure, "rust_surface", Answer(coverage_measure.Surface())
    )
    row.monkeypatch.setattr(
        gate_cache_key,
        "rustc_verbose",
        Answer(support.rustc_verbose(NIGHTLY)),
    )
    status, out, err = row.main("rust-branches")
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: cargo metadata named no target_directory — nowhere to measure"
        " Rust into\n"
    )


def test_a_report_that_is_not_json_is_refused_by_the_loader(row: Row) -> None:
    """An undecodable report is refused with the loader's reason (#1676)."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    row.stub("rustup", f"echo {NIGHTLY}\n")
    row.stub("cargo", "echo not json\n")
    row.monkeypatch.setattr(
        coverage_measure,
        "rust_surface",
        Answer(coverage_measure.Surface(target_directory=str(row.tmp / "t"))),
    )
    row.monkeypatch.setattr(
        gate_cache_key,
        "rustc_verbose",
        Answer(support.rustc_verbose(NIGHTLY)),
    )
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err == f"{LABEL}: the Rust report could not be read: {NOT_JSON}\n"


def test_no_cargo_is_red_by_name(row: Row) -> None:
    """The pgrx surface needs cargo's account; none on PATH is named."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("PATH", str(row.stubs))
    status, out, err = row.main("pgrx-majors")
    assert status == 1
    assert not out
    assert err == f"{LABEL}: {rust_task.NO_CARGO}\n"


def test_majors_are_sorted_once_each_and_names_kept(
    row: Row, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two extensions sharing a major: each major once, in number order."""
    row.tracks("Cargo.toml")
    row.stub(
        "cargo",
        'echo \'{"workspace_root": "/w", "target_directory": "/w/target"}\'\n',
    )
    crates = [
        gate_surface.Crate("ext", "ext@1.0.0", (17, 18), "crates/ext"),
        gate_surface.Crate("lib", "lib@1.0.0", (), "crates/lib"),
        gate_surface.Crate("root", "root@1.0.0", (9, 18), "."),
    ]
    monkeypatch.setattr(gate_surface, "surface", Answer(crates))
    surface = coverage_measure.pgrx_surface()
    assert surface.majors == ["9", "17", "18"]
    assert surface.names == ["ext", "root"]
    assert surface.dirs == ["crates/ext", "."]
    assert surface.workspace_root == "/w"
    assert surface.target_directory == "/w/target"


def test_each_extension_leaves_the_report_its_metacharacters_escaped() -> None:
    """A nested extension by directory, the root one by its targets."""
    surface = coverage_measure.Surface(
        dirs=["crates/a+b", ".", ""], workspace_root="/w(1)"
    )
    assert coverage_measure.ignored(surface) == [
        "--ignore-filename-regex",
        r"^/w\(1\)/crates/a\+b/",
        "--ignore-filename-regex",
        r"^/w\(1\)/(src|tests|benches|examples)/|^/w\(1\)/build\.rs$",
    ]


def test_lines_found_and_hit_sum_over_every_file(tmp_path: Path) -> None:
    """LF and LH summed, printed as awk's %.16g did; other lines ignored."""
    report = tmp_path / "lcov.info"
    report.write_text("SF:a\nLF:13\nLH:8\nSF:b\nLF:0\nLH:0\nDA:1,1\n")
    assert coverage_measure.lcov_percent(report) == "61.53846153846154"
    assert not coverage_measure.lcov_percent(tmp_path / "none")


def test_a_count_int_refuses_is_ignored(tmp_path: Path) -> None:
    """`²` is a digit `int()` refuses: its line is skipped (#2422)."""
    report = tmp_path / "lcov.info"
    report.write_text("SF:a\nLF:²\nLF:4\nLH:1\n")
    assert coverage_measure.lcov_percent(report) == "25"


def test_only_line_counts_are_lines(tmp_path: Path) -> None:
    """Branch and function counts are not lines; one line found is a figure."""
    report = tmp_path / "lcov.info"
    report.write_text("LF:1\nLH:1\nBRF:4\nBRH:2\nFNF:3\n")
    assert coverage_measure.lcov_percent(report) == "100"


# pgrx: test:pgrx's measurement's lines are its value; what it prints
# goes to stderr (#2444).


class PgrxMeasure:
    """Stand in for `pgrx_test.measure`: print, record, answer or refuse."""

    def __init__(self, status: int) -> None:
        """Hold the status it refuses with; 0 answers."""
        self.status = status
        self.seen: list[str | None] = []

    def __call__(self, env: Mapping[str, str]) -> list[str]:
        """Record the major asked for, then print a line.

        Returns:
            One leg line.

        Raises:
            findings.RefusedError: the status it holds, when not 0.

        """
        self.seen.append(env.get("ORG_PGRX_MAJOR"))
        print("pgrx-test: 2 suite run(s)")
        if self.status:
            raise findings.RefusedError(PLANTED, status=self.status)
        return ["pgrx-pg17 90.5"]


def test_pgrx_keeps_its_leg_lines_and_says_the_rest(row: Row) -> None:
    """Only the leg lines reach stdout; no major is asked for."""
    row.tracks("Cargo.toml")
    stand_in = PgrxMeasure(0)
    row.monkeypatch.setattr(pgrx_test, "measure", stand_in)
    row.monkeypatch.setenv("ORG_PGRX_MAJOR", "18")
    status, out, err = row.main("pgrx")
    assert status == 0, err
    assert out == "pgrx-pg17 90.5\n"
    assert err == "pgrx-test: 2 suite run(s)\n"
    assert stand_in.seen == [""]
    assert os.environ["ORG_PGRX_MAJOR"] == "18"


def test_a_failed_pgrx_measurement_is_its_status(row: Row) -> None:
    """The measurement's red is the selector's."""
    row.tracks("Cargo.toml")
    failed = 5
    row.monkeypatch.setattr(pgrx_test, "measure", PgrxMeasure(failed))
    assert row.main("pgrx")[0] == failed


def test_selectors_reading_rust_print_nothing_without_a_crate(row: Row) -> None:
    """No Cargo.toml: pgrx, pgrx-majors, rust-branches and rust-export say nothing."""
    row.tracks()
    for selector in ("pgrx", "pgrx-majors", "rust-branches", "rust-export"):
        assert row.main(selector) == (0, "", "")


# The probe: every leg that applies, and the runner it skips by name.


def test_the_probe_names_every_leg_that_applies(row: Row) -> None:
    """go, rust, python, typescript, plpgsql under discovery, then the record."""
    row.tracks("go.mod", "Cargo.toml")
    row.facts(
        python_test=True,
        ts_runner="vitest v8",
        ts_test=True,
        recorded=("rust", "python-branches"),
        test_task=True,
    )
    row.monkeypatch.setenv("ORG_COVERAGE_DISCOVER", "1")
    status, out, err = row.main("probe")
    assert status == 0, err
    assert out == "go\nrust\npython\ntypescript\nplpgsql\nrust\npython\n"


def test_the_probe_skips_another_runner_by_name(row: Row) -> None:
    """Jest is named and skipped; no discovery, no plpgsql."""
    row.tracks()
    row.facts(ts_runner="unsupported jest", test_task=True)
    status, out, err = row.main("probe")
    assert status == 0
    assert not out
    assert err == (
        f"{LABEL}: typescript: jest is not a runner the leg supports (vitest),"
        " skipped\n"
    )


def test_a_git_that_cannot_answer_is_red_by_name(row: Row) -> None:
    """Outside any repository: the one error, never read as no manifest."""
    row.facts()
    row.monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(row.tmp))
    status, _, err = row.main("probe")
    assert status == 1
    # The launcher writes git's words after the label's naming has ended.
    assert ": git could not say whether go.mod is tracked (exit 128): fatal: " in err


def test_the_tree_facts_read_the_tree(row: Row, track: support.Track) -> None:
    """Tracked *.py and a test task: python; a package.json naming none: no runner."""
    (row.tree / "a.py").touch()
    (row.tree / "package.json").write_text("{}")
    track(row.tree)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    (row.tree / ".coverage-floor").write_text(
        "# band: 2\n# derived: v1\n# legs: python\n# python measured: 82.0\n"
        "python 80.0\n"
    )
    assert coverage_measure.tree_facts() == coverage_measure.Tree(
        python_test=True,
        ts_runner="",
        ts_test=False,
        recorded=("python",),
        test_task=True,
    )


# TypeScript: the provider, the summary, the report.


def ts_row(row: Row, provider: str = "v8") -> Path:
    """Plant a vitest tree; the `test` task's reports directory, made.

    Returns:
        The task's directory under the run's typescript (#2407).

    """
    row.tracks()
    row.facts(ts_runner=f"vitest {provider}", ts_test=True)
    ts_dir = row.run / "typescript" / "test"
    ts_dir.mkdir(parents=True)
    return ts_dir


@pytest.mark.parametrize(
    ("provider", "message"),
    [
        (
            "none",
            (
                "vitest runs the suite but the lockfile pins no coverage provider —\n"
                "  add @vitest/coverage-v8 to devDependencies at vitest's own version\n"
                "  (the belt pins no provider: the repository's lockfile owns it,"
                " #1357)\n"
            ),
        ),
        (
            "both",
            (
                "the lockfile pins both @vitest/coverage-v8 and"
                " @vitest/coverage-istanbul —\n"
                "  the leg does not choose between them; keep the one the suite"
                " uses\n"
            ),
        ),
    ],
)
def test_a_provider_the_leg_cannot_choose_is_red(
    row: Row, provider: str, message: str
) -> None:
    """No provider pinned, or both: refused, naming the fix."""
    ts_row(row, provider)
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == f"{LABEL}: {message}"


def test_no_summary_is_no_figure_with_the_remedy(row: Row) -> None:
    """The run measured no TypeScript: no line, the measured command named."""
    ts_row(row)
    status, out, err = row.main()
    assert status == 0
    assert not out
    assert err == (
        f"{LABEL}: typescript: the test run measured no TypeScript —\n"
        '  name vitest on the measured command line: "measured pnpm exec vitest run"\n'
    )


def test_a_vitest_summary_that_is_not_json_is_refused_by_the_loader(
    row: Row,
) -> None:
    """An undecodable summary is refused with the loader's reason (#1676)."""
    ts_dir = ts_row(row)
    (ts_dir / "coverage-summary.json").write_text("not json\n")
    (ts_dir / "lcov.info").write_text("TN:\n")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == f"{LABEL}: the vitest report could not be read: {NOT_JSON}\n"


def test_a_total_over_nothing_is_refused(row: Row) -> None:
    """Vitest's "Unknown" total is no number: refused."""
    ts_dir = ts_row(row)
    (ts_dir / "coverage-summary.json").write_text(
        '{"total": {"lines": {"pct": "Unknown"}, "branches": {"pct": 50}}}'
    )
    (ts_dir / "lcov.info").write_text("TN:\n")
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: could not read a total from the vitest report — a\n{READS_NOTHING}"
    )


def test_a_summary_without_its_lcov_is_refused(row: Row) -> None:
    """The upload is the measured run's own report; none is red."""
    ts_dir = ts_row(row)
    (ts_dir / "coverage-summary.json").write_text(
        '{"total": {"lines": {"pct": 91.5}, "branches": {"pct": 80}}}'
    )
    status, _, err = row.main()
    assert status == 1
    assert err == (
        f"{LABEL}: the vitest run wrote a summary and no lcov.info — the\n"
        "  upload is the measured run's own report\n"
    )


def test_the_typescript_leg_prints_and_keeps_its_report(row: Row) -> None:
    """Both figures as vitest wrote them, the lcov kept under its own name."""
    ts_dir = ts_row(row)
    (ts_dir / "coverage-summary.json").write_text(
        '{"total": {"lines": {"pct": 91.5}, "branches": {"pct": 80}}}'
    )
    (ts_dir / "lcov.info").write_text("TS\n")
    status, out, err = row.main()
    assert status == 0, err
    assert out == "typescript 91.5\ntypescript-branches 80\n"
    kept = row.tmp / "reports" / "lcov-typescript.info"
    assert kept.read_text() == "TS\n"


# Two vitest tasks' tracefiles: a.ts's three lines and its two
# branches, and b.ts's one line, all different files, so the merged
# total is their sum: 3 of 4 lines, 1 of 2 branches.
TS_A = "SF:a.ts\nBRDA:1,0,0,1\nBRDA:1,0,1,0\nDA:1,1\nDA:2,1\nDA:3,0\nend_of_record\n"
TS_B = "SF:b.ts\nDA:1,1\nend_of_record\n"


def test_every_tasks_reports_are_one_figure(row: Row) -> None:
    """Two vitest tasks: their reports merged, one figure, one upload (#2407)."""
    ts_row(row).rmdir()
    for task, text in (("test%3Aa", TS_A), ("test%3Ab", TS_B)):
        ts_dir = row.run / "typescript" / task
        ts_dir.mkdir()
        (ts_dir / "coverage-summary.json").write_text(
            '{"total": {"lines": {"pct": 1}, "branches": {"pct": 1}}}'
        )
        (ts_dir / "lcov.info").write_text(text)
    status, out, err = row.main()
    assert status == 0, err
    assert out == "typescript 75.0\ntypescript-branches 50.0\n"
    kept = (row.tmp / "reports" / "lcov-typescript.info").read_text()
    assert "SF:a.ts" in kept
    assert "SF:b.ts" in kept


def test_a_task_with_no_summary_among_several_is_refused(row: Row) -> None:
    """A task's directory with no summary beside one with: red by name."""
    ts_dir = ts_row(row)
    (ts_dir / "coverage-summary.json").write_text(
        '{"total": {"lines": {"pct": 1}, "branches": {"pct": 1}}}'
    )
    (ts_dir / "lcov.info").write_text(TS_A)
    silent = row.run / "typescript" / "test%3Ab"
    silent.mkdir()
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: the vitest task directories below left no"
        " coverage-summary.json —\n"
        f"  {silent}\n"
        "  every vitest task's report is the figure's, so one missing is red\n"
    )


def test_a_task_with_no_lcov_among_several_is_refused(row: Row) -> None:
    """Every task's report is the upload's: one missing is red."""
    ts_row(row)
    for task in ("test", "test%3Ab"):
        (row.run / "typescript" / task).mkdir(exist_ok=True)
        (row.run / "typescript" / task / "coverage-summary.json").write_text(
            '{"total": {"lines": {"pct": 1}, "branches": {"pct": 1}}}'
        )
    (row.run / "typescript" / "test" / "lcov.info").write_text(TS_A)
    status, _, err = row.main()
    assert status == 1
    assert err == (
        f"{LABEL}: the vitest run wrote a summary and no lcov.info — the\n"
        "  upload is the measured run's own report\n"
    )


# Python: the venv, the run, the merge and the totals.


def py_row(row: Row) -> None:
    """Plant a python tree, its venv the stub on PATH as `python`."""
    row.tracks()
    row.facts(python_test=True)
    row.monkeypatch.setattr(pytest_env, "python", Answer(str(row.stubs / "python")))


def test_a_refused_pytest_environment_is_red(row: Row) -> None:
    """pytest_env's refusal ends the leg."""
    row.tracks()
    row.facts(python_test=True)

    def refused(_label: str) -> str:
        raise findings.RefusedError(PLANTED)

    row.monkeypatch.setattr(pytest_env, "python", refused)
    assert row.main()[0] == 1


def test_a_run_that_measured_no_python_names_the_remedy(row: Row) -> None:
    """No rc file in the run: no figure, `measured` named."""
    py_row(row)
    status, out, err = row.main()
    assert status == 0
    assert not out
    assert err == (
        f"{LABEL}: python: the test run measured no Python — its test command runs\n"
        '  pytest through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}" measured (#1667, #2177): `measured pytest …` or\n'
        "  `measured python3 -m pytest …`; any other Python command is not"
        " measured,\n  or no suite ran under mise\n"
    )


def python_run(row: Row) -> None:
    """Leave the rc file and one data file a measured pytest leaves."""
    (row.run / "python").mkdir(parents=True)
    (row.run / "python" / ".coverage.1").touch()
    (row.run / "coverage.rc").touch()


def test_a_combine_that_fails_is_refused(row: Row) -> None:
    """Coverage could not combine the run: no measured Python."""
    py_row(row)
    python_run(row)
    row.stub("python", "exit 1\n")
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: the test task ran no measured Python — a measurement\n"
        "  that reads nothing must not become a floor\n"
    )


def test_a_python_report_with_no_totals_is_refused(row: Row) -> None:
    """A json report without both totals reads nothing."""
    py_row(row)
    python_run(row)
    row.stub(
        "python",
        '[[ $3 == json ]] && echo \'{"totals": {"percent_statements_covered": 90}}\''
        ' > "${@: -1}"\nexit 0\n',
    )
    status, out, err = row.main()
    assert status == 1
    assert not out
    assert err == (
        f"{LABEL}: could not read a total from the Python report — a\n{READS_NOTHING}"
    )


def test_a_report_that_fails_otherwise_is_coverages_own_words(row: Row) -> None:
    """A failure that names no file: coverage's output, then its refusal."""
    py_row(row)
    python_run(row)
    row.stub(
        "python", '[[ $3 == json ]] && { echo "coverage broke"; exit 2; }\nexit 0\n'
    )
    status, out, err = row.main()
    assert status == 1
    assert not out
    said, refused = err.splitlines()
    assert said == "coverage broke"
    assert refused.startswith(f"{LABEL}: {row.stubs / 'python'} -m coverage json ")
    assert refused.endswith(" exited 2")


# The `reports` selector's floor-named refusal.


def test_a_floor_that_records_a_lost_leg_names_it(row: Row) -> None:
    """Nothing measured under a recorded floor: the leg named, not the generic line."""
    row.tracks()
    row.facts()
    (row.tree / ".coverage-floor").write_text(
        "# band: 2\n# derived: v1\n# legs: go\n# go measured: 82.0\ngo 80.0\n"
    )
    status, out, err = row.main("reports")
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: the floor was derived with go and this run measured none\n"
        "  the go leg needs go.mod; or record the leg's removal on purpose:"
        " `# dropped: go <reason>` in .coverage-floor\n"
    )


def test_the_task_name_is_put_back(row: Row) -> None:
    """The label names the task while it runs, and leaves no trace after."""
    row.tracks()
    row.facts()
    assert row.main()[0] == 0
    assert "MISE_TASK_NAME" not in os.environ


# The tools' runners: what each reads, what each keeps off stdout.


def test_a_query_answers_only_when_its_tool_succeeded(row: Row) -> None:
    """A tool that fails, or is missing, answers nothing; its stderr is dropped."""
    row.stub("answers", "echo answer\necho noise >&2\n")
    row.stub("refuses", "echo partial\necho noise >&2\nexit 3\n")
    row.capfd.readouterr()
    assert coverage_measure.quiet(["answers", "x"]) == "answer\n"
    assert not coverage_measure.quiet(["refuses"])
    assert not coverage_measure.quiet(["org-no-such-tool"])
    assert row.capfd.readouterr() == ("", "")


def test_no_mise_is_red_by_name(row: Row) -> None:
    """Nothing can say whether a test task exists: red, never "none"."""
    row.tracks("go.mod")
    row.facts()
    row.stub("go", "exit 0\n")
    row.monkeypatch.setenv("PATH", str(row.stubs))
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: mise is not on PATH, so 'mise tasks ls --hidden --json' cannot"
        " say which tasks exist\n"
    )


def test_a_finding_names_the_task_mise_named(row: Row) -> None:
    """MISE_TASK_NAME set: the finding is that task's, not the label's."""
    row.tracks("go.mod")
    row.facts()
    row.monkeypatch.setenv("PATH", str(row.stubs))
    row.monkeypatch.setenv("MISE_TASK_NAME", "coverage:check")
    status, _, err = row.main()
    assert status == 1
    assert err == (
        "coverage:check: go.mod present but go missing — pin go in mise.toml\n"
    )
    assert os.environ["MISE_TASK_NAME"] == "coverage:check"


# Go: the run's counters merged, or `go test` run, and the total read.

# `go tool cover -func`: a function's line, then the total's.
COVER_FUNC = "a.go:3:\\tF\\t50.0%%\\ntotal:\\t(statements)\\t81.2%%\\n"


def go_row(row: Row, cover: str = COVER_FUNC) -> Path:
    """Plant a Go tree and a go that logs each call and prints `cover`.

    Returns:
        The log, one argv per line.

    """
    row.tracks("go.mod")
    row.facts()
    log = row.tmp / "go.log"
    row.stub(
        "go",
        f'echo "$*" >> {log}\n[[ $2 == cover ]] && printf "{cover}"\nexit 0\n',
    )
    return log


def test_the_run_counters_are_merged_and_the_total_read(row: Row) -> None:
    """A measured test run: covdata merges its counters into the upload."""
    log = go_row(row)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    (row.run / "go").mkdir(parents=True)
    (row.run / "go" / "covcounters.x").touch()
    status, out, err = row.main()
    assert status == 0, err
    assert out == "go 81.2\n"
    profile = row.tmp / "reports" / "coverage.txt"
    assert log.read_text() == (
        f"tool covdata textfmt -i={row.run / 'go'} -o={profile}\n"
        f"tool cover -func={profile}\n"
    )


def test_no_test_task_measures_go_test_itself(row: Row) -> None:
    """No `test` task: `go test ./...` over every package, said so."""
    log = go_row(row)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    status, out, err = row.main()
    assert status == 0, err
    assert out == "go 81.2\n"
    assert err == f"{LABEL}: go: no test task: measuring `go test ./...`\n"
    profile = row.tmp / "reports" / "coverage.txt"
    assert log.read_text() == (
        f"test ./... -coverpkg=./... -coverprofile={profile} -covermode=atomic\n"
        f"tool cover -func={profile}\n"
    )


def test_a_test_run_that_measured_no_go_is_refused(row: Row) -> None:
    """The run is there but holds no counters: the measured command named."""
    go_row(row)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    (row.run / "go").mkdir(parents=True)
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: the test task ran no measured Go — its test command runs\n"
        f"  through {coverage_measure.MEASURED_START} measured (#1651), or no"
        " suite ran under mise\n"
    )


def test_a_total_line_with_no_percent_is_refused(row: Row) -> None:
    """`total:` with no third word reads nothing."""
    go_row(row, "total:\\t(statements)\\n")
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{LABEL}: could not read a total from the Go profile — a\n{READS_NOTHING}"
    )


def test_a_failed_cover_is_its_status(row: Row) -> None:
    """`go tool cover` failing ends the measurement with its own status."""
    go_row(row)
    failed = 5
    row.stub("go", f"[[ $2 == cover ]] && exit {failed}\nexit 0\n")
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    status, out, _ = row.main()
    assert (status, out) == (failed, "")


# Rust: the report's command and environment, the run it reads.


def logging_cargo(row: Row, report: str) -> Path:
    """Put a cargo on PATH that logs its argv and profile, then writes `report`.

    Returns:
        The log.

    """
    log = row.tmp / "cargo.log"
    row.monkeypatch.delenv("LLVM_PROFILE_FILE", raising=False)
    row.stub(
        "cargo",
        f'echo "$* $LLVM_PROFILE_FILE" > {log}\nprintf "{report}" > "${{@: -1}}"\n',
    )
    return log


def test_an_export_renders_under_the_runs_environment(row: Row) -> None:
    """The row's report is rendered with the profiles the run's cargo wrote."""
    profiles = rust_row(row)
    log = logging_cargo(row, "LF:2\\n")
    status, _, err = row.main("rust-export")
    kept = row.run / "rust-lcov.info"
    assert status == 0, err
    assert log.read_text() == (
        f"llvm-cov report --lcov --output-path {kept} {profiles}/x-%p.profraw\n"
    )


def test_the_report_is_rendered_and_read(row: Row) -> None:
    """The run's profiles rendered into lcov.info, its total the leg's line."""
    profiles = rust_row(row)
    row.monkeypatch.setattr(
        coverage_measure,
        "rust_surface",
        Answer(coverage_measure.Surface(majors=["17"])),
    )
    log = logging_cargo(row, "LF:4\\nLH:3\\n")
    status, out, err = row.main()
    lcov = row.tmp / "reports" / "lcov.info"
    assert status == 0, err
    assert out == "rust 75\n"
    assert err == f"{LABEL}: pgrx-pg17: measured and held by test:pgrx\n"
    assert log.read_text() == (
        f"llvm-cov report --lcov --output-path {lcov} {profiles}/x-%p.profraw\n"
    )


def test_a_report_outside_the_run_is_not_read(row: Row) -> None:
    """No run named: a rust-lcov.info in the tree is not the rows' merge."""
    rust_row(row)
    row.monkeypatch.setenv("ORG_COVERAGE_RUN", "")
    (row.tree / "rust-lcov.info").write_text("LF:4\nLH:1\n")
    row.stub("cargo", "exit 99\n")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: the test task ran no measured Rust — its test command runs\n"
        f"  through {coverage_measure.MEASURED_START} measured (#1653), or no"
        " suite ran under mise\n"
    )


def test_no_profile_file_is_no_measured_rust(row: Row) -> None:
    """An environment naming no profile file: nothing measured, refused."""
    rust_row(row)
    row.monkeypatch.setattr(coverage_run, "rust_env", Answer({}))
    row.monkeypatch.delenv("LLVM_PROFILE_FILE", raising=False)
    row.stub("cargo", "exit 99\n")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err.startswith(f"{LABEL}: the test task ran no measured Rust")


def test_the_environment_names_the_label(row: Row) -> None:
    """Cargo naming no target directory: the environment's refusal, labelled."""
    row.tracks("Cargo.toml")
    row.facts()
    row.monkeypatch.setattr(
        coverage_measure, "rust_surface", Answer(coverage_measure.Surface())
    )
    row.stub("cargo", """echo '{"target_directory": ""}'\n""")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: cargo metadata named no target_directory — nowhere to measure"
        " Rust into\n"
    )


def test_an_exports_environment_names_the_label(row: Row) -> None:
    """The export reads the environment as the task, its refusal labelled."""
    row.tracks("Cargo.toml")
    row.facts()
    row.monkeypatch.setattr(
        coverage_measure, "rust_surface", Answer(coverage_measure.Surface())
    )
    row.stub("cargo", """echo '{"target_directory": ""}'\n""")
    status, out, err = row.main("rust-export")
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: cargo metadata named no target_directory — nowhere to measure"
        " Rust into\n"
    )


def test_coverage_exclude_is_refused_by_name(row: Row) -> None:
    """The removed variable set: red, the command's own exclusion named."""
    row.tracks("Cargo.toml")
    row.facts()
    row.monkeypatch.setenv("COVERAGE_EXCLUDE", "crate-a")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: COVERAGE_EXCLUDE is set (crate-a) — it is removed (#1653):\n"
        "  the rust leg measures what the test task's own command builds, so the"
        " command\n"
        "  says what it leaves out (cargo test --workspace --exclude <member>);"
        " delete\n"
        "  the variable from mise.toml's [env] (a pgrx extension needs no line:"
        " test:pgrx\n"
        "  measures it)\n"
    )


def test_llvm_tools_on_the_stable_pin_is_not_the_nightlys(row: Row) -> None:
    """The stable pin has llvm-tools and the nightly not: the nightly is red."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    row.stub(
        "rustup",
        f'[[ $1 == toolchain ]] && echo "{NIGHTLY}-aarch64-apple-darwin"\n'
        '[[ $* == "component list --installed" ]] && echo llvm-tools\n'
        f'[[ $* == "component list --installed --toolchain {NIGHTLY}" ]]'
        " && echo rust-src\nexit 0\n",
    )
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err.startswith(f"{LABEL}: llvm-tools component missing on {NIGHTLY}")


def test_the_surface_reads_cargos_account(
    row: Row, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo's own account, locked, derived whole."""
    row.tracks("Cargo.toml")
    log = row.tmp / "cargo.log"
    row.stub("cargo", f"echo \"$*\" > {log}\necho '{WORKSPACE}'\n")
    seen: list[object] = []

    def surfaced(document: object) -> list[gate_surface.Crate]:
        seen.append(document)
        return []

    monkeypatch.setattr(gate_surface, "surface", surfaced)
    surface = coverage_measure.pgrx_surface()
    assert log.read_text() == "metadata --no-deps --format-version 1 --locked\n"
    assert seen == [decoded.load_json(WORKSPACE.encode())]
    assert (surface.workspace_root, surface.target_directory) == ("/w", "/w/target")


@pytest.mark.parametrize(
    ("document", "named"),
    [
        ('{"target_directory": "/w/target"}', "workspace_root"),
        ('{"workspace_root": "/w", "target_directory": 7}', "target_directory"),
    ],
)
def test_a_root_that_is_no_string_is_refused_by_the_reader(
    row: Row, document: str, named: str
) -> None:
    """Missing or not a string: the reader's refusal, never a root of "" (#1676)."""
    row.tracks("Cargo.toml")
    row.stub("cargo", f"echo '{document}'\n")
    status, out, err = row.main("pgrx-majors")
    assert (status, out) == (1, "")
    assert err == f"{LABEL}: cargo metadata's {named} is not a string\n"


def test_a_document_that_names_no_workspace_is_red(row: Row) -> None:
    """Not an object: the read's finding and 1, never no extension."""
    row.tracks("Cargo.toml")
    row.stub("cargo", "echo '[]'\n")
    status, _, err = row.main("pgrx-majors")
    assert status == 1
    assert err == f"{LABEL}: cargo metadata is not a JSON object\n"


def test_a_workspace_with_no_crates_has_no_extensions(row: Row) -> None:
    """No member: no extension, no major."""
    row.tracks("Cargo.toml")
    row.stub("cargo", f"echo '{WORKSPACE}'\n")
    surface = coverage_measure.pgrx_surface()
    assert (surface.names, surface.majors, surface.dirs) == ([], [], [])


def test_an_extension_after_one_with_no_directory_is_left_out() -> None:
    """An empty directory is skipped, and the extensions after it still go."""
    surface = coverage_measure.Surface(dirs=["", "crates/a"], workspace_root="/w")
    assert coverage_measure.ignored(surface) == [
        "--ignore-filename-regex",
        "^/w/crates/a/",
    ]


# Rust branches: the nightly declared, its run, the count read.


def test_no_declared_nightly_is_red_with_its_pin(row: Row) -> None:
    """FUZZ_TOOLCHAIN unset: the two lines of mise.toml that declare it."""
    row.tracks("Cargo.toml")
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: FUZZ_TOOLCHAIN is not declared — Rust branch coverage needs a"
        " nightly\n"
        "  (cargo llvm-cov --branch passes -Z flags stable refuses). Declare the"
        " dated\n"
        "  nightly in this repo's mise.toml, both toolchains under one rust pin:\n"
        '    rust = ["1.xx.x", { version = "nightly-YYYY-MM-DD", components ='
        ' "rust-src,llvm-tools" }]\n'
        '    [env] FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"\n'
    )


def test_a_nightly_not_installed_is_red(row: Row) -> None:
    """Declared, absent from rustup's list: it rides the pin, never mid-run."""
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    row.stub("rustup", "echo stable-aarch64-apple-darwin\n")
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: FUZZ_TOOLCHAIN='{NIGHTLY}' is declared but not installed\n"
        "  it rides the rust pin in mise.toml so it installs before tasks run,"
        " never mid-run\n"
    )


def branches_row(row: Row, report: str) -> Path:
    """Plant the nightly, an extension, and a cargo printing `report`.

    Returns:
        Cargo's log: its argv, toolchain and target directory.

    """
    row.tracks("Cargo.toml")
    row.monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    for name in ("RUSTUP_TOOLCHAIN", "CARGO_TARGET_DIR"):
        row.monkeypatch.delenv(name, raising=False)
    row.stub(
        "rustup",
        f'[[ $* == "toolchain list" ]] && echo "{NIGHTLY}-aarch64-apple-darwin"\n'
        "exit 0\n",
    )
    log = row.tmp / "cargo.log"
    row.stub(
        "cargo",
        f'printf "%s\\n" "$*" "$RUSTUP_TOOLCHAIN" "$CARGO_TARGET_DIR" > {log}\n'
        f"echo '{report}'\n",
    )
    surface = coverage_measure.Surface(names=["ext"], target_directory="/w/t")
    row.monkeypatch.setattr(coverage_measure, "rust_surface", Answer(surface))
    return log


def test_the_nightly_measures_branches_into_its_own_target(row: Row) -> None:
    """The nightly's run, extensions out, into a directory named for its rustc."""
    log = branches_row(
        row, '{"data": [{"totals": {"branches": {"count": 8, "percent": 62.5}}}]}'
    )
    asked: list[str | None] = []

    def verbose(env: dict[str, str]) -> str:
        asked.append(env.get("RUSTUP_TOOLCHAIN"))
        return support.rustc_verbose(NIGHTLY)

    row.monkeypatch.setattr(gate_cache_key, "rustc_verbose", verbose)
    status, out, err = row.main("rust-branches")
    assert status == 0, err
    assert out == "rust-branches 62.5\n"
    assert asked == [NIGHTLY]
    digest = gate_cache_key.directory_digest(support.rustc_verbose(NIGHTLY))
    assert log.read_text() == (
        "llvm-cov --workspace --locked --exclude ext --branch --json"
        f" --summary-only\n{NIGHTLY}\n/w/t/llvm-cov-target-{digest}\n"
    )


@pytest.mark.parametrize(
    ("report", "count"),
    [
        ('{"data": []}', "absent"),
        ('{"data": [{"totals": {"branches": {"count": 0, "percent": 0}}}]}', "0"),
        ('{"data": [{"totals": {"branches": {"count": 8}}}]}', "8"),
    ],
)
def test_a_report_that_counted_no_branches_is_refused(
    row: Row, report: str, count: str
) -> None:
    """No run, a zero count, or no percent: never a floor."""
    branches_row(row, report)
    row.monkeypatch.setattr(
        gate_cache_key, "rustc_verbose", Answer(support.rustc_verbose(NIGHTLY))
    )
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: the Rust report counted no branches (count '{count}') — a\n"
        f"{READS_NOTHING}"
    )


def test_a_nightly_rustc_that_fails_is_red_in_its_words(row: Row) -> None:
    """The nightly's rustc refusing its version: its reason, then red."""
    branches_row(row, "{}")

    def refused(_env: dict[str, str]) -> str:
        message = "rustc -vV failed"
        raise ValueError(message)

    row.monkeypatch.setattr(gate_cache_key, "rustc_verbose", refused)
    status, out, err = row.main("rust-branches")
    assert (status, out) == (1, "")
    assert err == f"{LABEL}: rustc -vV failed\n"


# Python: a measured run reported, and the reports' own failures.


def coverage_stub(row: Row, json_report: str) -> None:
    """Put a coverage on PATH: a note always, its banner unless --quiet.

    `json_report` is the shell that writes the json report.
    """
    row.stub(
        "python",
        'quiet=; [[ " $* " == *" --quiet "* ]] && quiet=1\n'
        "case $3 in\n"
        f'  json) [[ $quiet ]] || echo "Wrote JSON report"\n    {json_report} ;;\n'
        '  xml) [[ $quiet ]] || echo "Wrote XML report"\n'
        '    echo "<coverage/>" > "${@: -1}" ;;\n'
        "esac\nexit 0\n",
    )


def test_the_python_leg_reads_its_totals_and_keeps_the_xml(row: Row) -> None:
    """Both totals printed, coverage's notes on stderr, the json gone."""
    py_row(row)
    python_run(row)
    coverage_stub(
        row,
        'echo "coverage: a note"\n    echo \'{"totals": {'
        '"percent_statements_covered": 90.0, "percent_branches_covered": 75.5}}\''
        ' > "${@: -1}"',
    )
    status, out, err = row.main()
    reports = row.tmp / "reports"
    assert status == 0, err
    assert out == "python 90.0\npython-branches 75.5\n"
    assert err == "coverage: a note\n"
    assert not (reports / "coverage.json").exists()
    assert (reports / "coverage.xml").read_text() == "<coverage/>\n"


def test_a_python_report_that_is_not_json_is_refused_by_the_loader(
    row: Row,
) -> None:
    """An undecodable summary is refused with the loader's reason (#1676)."""
    py_row(row)
    python_run(row)
    coverage_stub(row, 'echo not json > "${@: -1}"')
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == f"{LABEL}: the Python report could not be read: {NOT_JSON}\n"


def test_a_report_coverage_never_wrote_reads_nothing(row: Row) -> None:
    """A coverage exiting 0 with no json: no total, refused."""
    py_row(row)
    python_run(row)
    coverage_stub(row, ":")
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: could not read a total from the Python report — a\n{READS_NOTHING}"
    )


def test_a_file_coverage_cannot_find_is_named(row: Row) -> None:
    """A coverage naming a recorded file on stderr: the file and the remedy."""
    py_row(row)
    python_run(row)
    row.stub(
        "python",
        "[[ $3 == json ]] && { echo \"No source for code: '/sub/a.py'.\" >&2;"
        " exit 1; }\nexit 0\n",
    )
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: coverage recorded '/sub/a.py', which no file in the tree"
        " matches —\n"
        "  a test ran a Python child under measurement from a directory other"
        " than the\n"
        "  repository root, and its files were recorded relative to that"
        " directory;\n"
        "  start the child from the repository root\n"
    )


@pytest.mark.parametrize("planted", ["coverage.rc", "python/.coverage.1"])
def test_half_a_measured_run_is_no_python(row: Row, planted: str) -> None:
    """The rc file without data, or data without the rc file: no figure."""
    py_row(row)
    (row.run / planted).parent.mkdir(parents=True, exist_ok=True)
    (row.run / planted).touch()
    status, out, err = row.main()
    assert (status, out) == (0, "")
    assert err.startswith(f"{LABEL}: python: the test run measured no Python")


def test_a_refused_environment_is_the_python_legs(row: Row) -> None:
    """No python3 to build the environment on: the leg's finding, by its label."""
    row.tracks()
    row.facts(python_test=True)
    row.monkeypatch.setenv("PATH", str(row.stubs))
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err == (
        f"{LABEL}: python: python3 missing — the pytest environment is built"
        " on the belt's python pin; run: mise install\n"
    )


# Every leg together, and the reports beside their lines.


def test_every_leg_measured_is_printed_in_order(row: Row) -> None:
    """Go, Rust, Python and TypeScript together, each leg's lines kept."""
    row.tracks("go.mod", "Cargo.toml")
    row.facts(python_test=True, ts_runner="vitest v8", ts_test=True)
    for name, line in (
        ("go_leg", "go 1"),
        ("rust_leg", "rust 2"),
        ("python_leg", "python 3"),
        ("typescript_leg", "typescript 4"),
    ):
        row.monkeypatch.setattr(coverage_measure, name, Answer([line]))
    status, out, err = row.main()
    assert status == 0, err
    assert out == "go 1\nrust 2\npython 3\ntypescript 4\n"


def test_a_plpgsql_run_with_no_function_says_so_labelled(row: Row) -> None:
    """The run's plpgsql reports, read as the task: no function, no line."""
    row.tracks()
    row.facts()
    reports = row.run / "plpgsql-coverage"
    reports.mkdir(parents=True)
    (reports / "db.json").write_text(
        '{"profiler": "on", "preload": "pg_stat_statements,plpgsql,plpgsql_check",'
        ' "functions": []}'
    )
    status, out, err = row.main()
    assert (status, out) == (0, "")
    assert err == f"{LABEL}: plpgsql: the database holds no PL/pgSQL function\n"


class Writes:
    """Stand in for `measure`: write the reports named, answer the lines."""

    def __init__(self, reports: tuple[str, ...], lines: list[str]) -> None:
        """Hold the reports and the lines."""
        self.reports = reports
        self.lines = lines

    def __call__(self, leg: coverage_measure.Leg) -> list[str]:
        """Write each report into the leg's directory.

        Returns:
            The lines.

        """
        for name in self.reports:
            (leg.out / name).write_text(name)
        return self.lines


def test_the_reports_and_figures_are_named(row: Row) -> None:
    """Each report written is named once; the figures kept; plpgsql said."""
    row.tracks()
    lines = ["rust 80.5", "python 70", "plpgsql 60"]
    row.monkeypatch.setattr(
        coverage_measure, "measure", Writes(("lcov.info", "coverage.xml"), lines)
    )
    status, out, err = row.main("reports")
    reports = row.tmp / "reports"
    assert status == 0, err
    assert out == (
        "rust 80.5\npython 70\nplpgsql 60\n"
        f"{LABEL}: upload {reports / 'lcov.info'},{reports / 'coverage.xml'}\n"
    )
    assert err == (
        f"{LABEL}: plpgsql: no upload format, not counted as a report writer\n"
    )
    figures = reports / coverage_measure.FIGURES
    assert figures.read_text() == "rust 80.5\npython 70\nplpgsql 60\n"


def test_a_reports_run_sweeps_the_runs_gone(row: Row) -> None:
    """The run named, a sibling whose process is gone: removed first."""
    row.tracks()
    gone = subprocess.run(
        ["sh", "-c", "echo $$"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    run = row.tmp / f"org-coverage-{os.getpid()}"
    stale = row.tmp / f"org-coverage-{gone}"
    stale.mkdir()
    row.monkeypatch.setenv("ORG_COVERAGE_RUN", str(run))
    row.monkeypatch.setattr(
        coverage_measure, "measure", Writes(("lcov.info",), ["rust 1"])
    )
    status, _, err = row.main("reports")
    assert status == 0, err
    assert not stale.exists()


# The tree's facts: in a work tree or not, the runner, the record.


def test_outside_a_work_tree_there_are_no_suites(row: Row) -> None:
    """No repository: no Python, no runner, whatever mise says."""
    row.monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(row.tmp))
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    facts = coverage_measure.tree_facts()
    assert facts == coverage_measure.Tree(
        python_test=False, ts_runner="", ts_test=False, recorded=(), test_task=False
    )


VITEST_LOCK = (
    "lockfileVersion: '9.0'\npackages:\n"
    "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n"
)


@pytest.mark.parametrize(
    ("discover", "facts"),
    [
        (
            "",
            coverage_measure.Tree(
                python_test=False,
                ts_runner="vitest v8",
                ts_test=True,
                recorded=(),
                test_task=False,
            ),
        ),
        (
            "1",
            coverage_measure.Tree(
                python_test=False,
                ts_runner="vitest v8",
                ts_test=True,
                recorded=(),
                test_task=True,
            ),
        ),
    ],
)
def test_a_vitest_tree_with_a_test_task_measures_typescript(
    row: Row, track: support.Track, discover: str, facts: coverage_measure.Tree
) -> None:
    """No Python, a vitest lockfile and a `test` task; plpgsql under discovery."""
    (row.tree / "package.json").write_text("{}")
    (row.tree / "pnpm-lock.yaml").write_text(VITEST_LOCK)
    track(row.tree)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    row.monkeypatch.setenv("ORG_COVERAGE_DISCOVER", discover)
    assert coverage_measure.tree_facts() == facts


def test_a_floor_that_cannot_be_read_records_no_legs(
    row: Row, track: support.Track
) -> None:
    """An unreadable floor names no leg here, and says nothing: check reads it."""
    (row.tree / ".coverage-floor").write_text("not a floor\n")
    track(row.tree)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    row.capfd.readouterr()
    assert coverage_measure.tree_facts().recorded == ()
    assert row.capfd.readouterr() == ("", "")


def test_another_runner_measures_no_typescript(row: Row, track: support.Track) -> None:
    """Jest named, never measured, even with a `test` task."""
    (row.tree / "package.json").write_text('{"devDependencies": {"jest": "30.0.0"}}')
    track(row.tree)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    facts = coverage_measure.tree_facts()
    assert (facts.ts_runner, facts.ts_test) == ("unsupported jest", False)


def test_a_package_json_that_is_not_json_is_red(row: Row, track: support.Track) -> None:
    """The root package.json unreadable: the runner's refusal ends the facts."""
    (row.tree / "package.json").write_text("{")
    track(row.tree)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=False))
    with pytest.raises(findings.RefusedError) as refused:
        coverage_measure.tree_facts()
    assert refused.value.subject == "package.json"


# The command line: its defaults and its help.


def test_no_arguments_measures_all_under_the_default_label(row: Row) -> None:
    """No label, no selector: `all`, its lines said as coverage:measure's."""
    py_row(row)
    status, out, err = (
        launcher.ended(lambda: coverage_measure.main([])),
        *row.capfd.readouterr(),
    )
    assert (status, out) == (0, "")
    assert err.startswith("coverage:measure: python: the test run measured no Python")


def test_the_help_names_the_command_and_its_label(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help`: the command, the module's first line, the label's meaning."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    selectors = "{all,reports,probe,pgrx,pgrx-majors,rust-branches,rust-export,check}"
    with pytest.raises(SystemExit) as ended:
        coverage_measure.main(["--help"])
    assert ended.value.code == 0
    assert capsys.readouterr() == (
        (
            f"usage: belt coverage-measure [-h] [label] [{selectors}]\n"
            "\n"
            "Measure statement coverage, one line per language leg (#652, #2191).\n"
            "\n"
            "positional arguments:\n"
            "  label                 the caller's name\n"
            f"  {selectors}\n"
            "\n"
            "options:\n"
            "  -h, --help            show this help message and exit\n"
        ),
        "",
    )


# No run named: a directory of the run's name in the tree is not read.


def test_no_run_reads_no_go_directory_in_the_tree(row: Row) -> None:
    """ORG_COVERAGE_RUN unset: the tree's own go/ is not the run's counters."""
    go_row(row)
    row.monkeypatch.setattr(coverage_measure, "test_task", Answer(value=True))
    row.monkeypatch.delenv("ORG_COVERAGE_RUN")
    (row.tree / "go").mkdir()
    (row.tree / "go" / "covcounters.x").touch()
    status, out, err = row.main()
    assert (status, out) == (1, "")
    assert err.startswith(f"{LABEL}: the test task ran no measured Go")


def test_no_run_reads_no_python_run_in_the_tree(row: Row) -> None:
    """ORG_COVERAGE_RUN unset: the tree's coverage.rc and data are not a run."""
    py_row(row)
    row.monkeypatch.delenv("ORG_COVERAGE_RUN")
    (row.tree / "python").mkdir()
    (row.tree / "python" / ".coverage.1").touch()
    (row.tree / "coverage.rc").touch()
    status, out, err = row.main()
    assert (status, out) == (0, "")
    assert err.startswith(f"{LABEL}: python: the test run measured no Python")


def test_no_run_reads_no_typescript_directory_in_the_tree(row: Row) -> None:
    """ORG_COVERAGE_RUN unset: the tree's typescript/ is not a vitest run."""
    ts_row(row)
    row.monkeypatch.delenv("ORG_COVERAGE_RUN")
    task = row.tree / "typescript" / "test"
    task.mkdir(parents=True)
    (task / "coverage-summary.json").write_text(
        '{"total": {"lines": {"pct": 1}, "branches": {"pct": 1}}}'
    )
    (task / "lcov.info").write_text("TS\n")
    status, out, err = row.main()
    assert (status, out) == (0, "")
    assert err.startswith(f"{LABEL}: typescript: the test run measured no TypeScript")


# `check`: coverage:check's one command (#2706). The measurement is a
# stand-in for `upload`, so each row asserts what the check decides of
# the floor and of the lines it was handed.
GO_FLOOR = coverage_floor.render({"go": coverage_floor.fresh(Decimal("92.0"))}, "v1")
UPLOAD = f"{LABEL}: upload /reports/coverage.txt"


class Uploads:
    """Stand in for `upload`: count the calls, answer the row's lines."""

    def __init__(self, *lines: str) -> None:
        """Hold the lines."""
        self.lines = list(lines)
        self.calls = 0

    def __call__(self, _leg: coverage_measure.Leg) -> list[str]:
        """Answer the lines.

        Returns:
            The row's lines.

        """
        self.calls += 1
        return self.lines


def checked(row: Row, floor: str | None, *lines: str) -> tuple[int, str, str, int]:
    """Plant `floor` (none for None), measure `lines`, and run `check`.

    Returns:
        The status, the two streams, and how many measurements ran.

    """
    if floor is not None:
        (row.tree / ".coverage-floor").write_text(floor)
    uploads = Uploads(*lines)
    row.monkeypatch.setattr(coverage_measure, "upload", uploads)
    status, out, err = row.main("check")
    return status, out, err, uploads.calls


def test_check_with_no_floor_skips_unmeasured(row: Row) -> None:
    """No .coverage-floor: coverage:check's skip line, nothing measured."""
    assert checked(row, None, "go 95.0", UPLOAD) == (
        0,
        f"{LABEL}: no .coverage-floor, skipped\n",
        "",
        0,
    )


def test_check_refuses_a_floor_off_its_record_unmeasured(row: Row) -> None:
    """A floor that does not hold to its law is red before anything runs."""
    status, out, err, calls = checked(row, "go 90.0\n", "go 95.0", UPLOAD)
    assert (status, out, calls) == (1, "", 0)
    assert err.startswith(f"{LABEL}: .coverage-floor states no band."), err


def test_check_holds_each_leg_and_prints_the_upload_last(row: Row) -> None:
    """Each leg's line is the floor's to say; the leg lines are not printed."""
    assert checked(row, GO_FLOOR, "go 95.0", UPLOAD) == (
        0,
        f"{LABEL}: go leg holds its floor 90 (95.0%)\n{UPLOAD}\n",
        "",
        1,
    )


def test_check_below_the_floor_is_red_and_uploads_nothing(row: Row) -> None:
    """A leg under its floor is red by name, and no upload line is printed."""
    assert checked(row, GO_FLOOR, "go 89.9", UPLOAD) == (
        1,
        "",
        f"{LABEL}: go: 89.9% is below its derived floor 90%\n",
        1,
    )
