"""Every gate row's measurement merges to one runner's figure (#2160).

A split test leg measures each task, and each shard of one, on a runner
of its own; belt coverage-merge gathers the rows' run directories
into the one coverage:check reads. These rows plant a two-task,
two-shard layout, measure each of the four rows for real (coverage.py
over pytest, each shard's share of its task's files at 1/2 and 2/2), merge them,
and hold the figure to one runner's over the same suite; then the lcov
merge (the TypeScript and Rust legs) to its union, its totals to
istanbul's own rounding, and each refusal to its message.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_merge, decoded
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# Percentages as coverage_merge.percent writes them: two of three
# truncated to two places, none of none counted whole; three of four
# lines; and the data files the run's two Python processes write.
WHOLE = 100.0
TWO_OF_THREE = 66.66
THREE_OF_FOUR = 75.0
PYTHON_PROCESSES = 2

# coverage.py from the pytest tool venv, as `measured` runs it (#2177).
VENV_PYTHON = str(Path(os.path.realpath(support.tool("pytest"))).parent / "python")
COVERAGE = [VENV_PYTHON, "-m", "coverage"]

CODE = """\
def f(x):
    if x > 0:
        return "up"
    return "down"


def g(x):
    return x * 2


def h(x):
    if x:
        return 1
    return 0
"""


def case(name: str, body: str) -> str:
    """Write one test file calling the code.

    Returns:
        The file's text.

    """
    return f"import code_under_test\n\n\ndef test_{name}():\n    {body}\n"


# Two tasks, each two files, each file reaching code the others do not.
TASKS = {
    "one": {
        "test_f_up.py": case("up", "code_under_test.f(1)"),
        "test_g.py": case("g", "code_under_test.g(1)"),
    },
    "two": {
        "test_h_true.py": case("t", "code_under_test.h(1)"),
        "test_f_down.py": case("down", "code_under_test.f(0)"),
    },
}


class Measured:
    """Two tasks on two shards each merge to one runner's figure."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant the code, the two tasks' suites, and the run's rc file."""
        self.make_env = env
        self.base = Path(str(tmp_path))
        self.tree = self.base / "tree"
        self.tree.mkdir()
        (self.tree / "code_under_test.py").write_text(CODE, encoding="utf-8")
        for task, files in TASKS.items():
            (self.tree / task).mkdir()
            for name, body in files.items():
                (self.tree / task / name).write_text(body, encoding="utf-8")
        self.run_dir = self.base / "run"

    def rc(self) -> Path:
        """Write the run's rc file, as `measured` writes it.

        Returns:
            Its path.

        """
        (self.run_dir / "python").mkdir(parents=True, exist_ok=True)
        path = self.run_dir / "coverage.rc"
        path.write_text(
            "[run]\nbranch = true\nparallel = true\n"
            f"source = {self.tree}\ndata_file = {self.run_dir}/python/.coverage\n"
            "relative_files = true\nomit = */test_*.py\n",
            encoding="utf-8",
        )
        return path

    def measure(self, task: str, spec: str) -> None:
        """Run one row: one task's suite, one shard, measured.

        The shard's share is every n-th of the task's sorted files from
        the k-th, as shard_runner.py hands a pytest run its share; "" is
        the whole task, unsharded.
        """
        rc = self.rc()
        k, n = (int(part) for part in (spec or "1/1").split("/"))
        files = sorted(TASKS[task])[k - 1 :: n]
        done = subprocess.run(
            [
                *COVERAGE,
                "run",
                f"--rcfile={rc}",
                *("-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", "."),
                *(f"{task}/{name}" for name in files),
            ],
            cwd=self.tree,
            env=self.make_env(PYTHONPATH=str(self.tree), PYTHONDONTWRITEBYTECODE="1"),
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr

    def figure(self, run: Path) -> tuple[float, float]:
        """Combine a run directory's data and read its totals.

        Returns:
            The statement and branch percentages.

        """
        rc = run / "coverage.rc"
        for args in (
            ["combine", "--keep", "--quiet"],
            ["json", "--quiet", "-o", str(run / "c.json")],
        ):
            done = subprocess.run(
                [*COVERAGE, *args, f"--rcfile={rc}"],
                cwd=self.tree,
                env=self.make_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            assert done.returncode == 0, done.stderr
        doc = decoded.as_object(decoded.load_json((run / "c.json").read_bytes()), "c")
        totals = decoded.as_object(doc.get("totals"), "totals")
        statements = totals.get("percent_statements_covered")
        branches = totals.get("percent_branches_covered")
        if not isinstance(statements, float) or not isinstance(branches, float):
            pytest.fail(f"no totals in {doc}")
        return statements, branches


@fixture
def measured(tmp_path: Path, env: support.Env) -> Measured:
    """Give each row its own Measured.

    Returns:
        The row's Measured.

    """
    return Measured(tmp_path, env=env)


def test_four_rows_merge_to_one_runners_figure(measured: Measured) -> None:
    """Two tasks at 1/2 and 2/2, merged: the one-runner figure, exactly."""
    rows = measured.base / "rows"
    for index, (task, spec) in enumerate((t, s) for t in TASKS for s in ("1/2", "2/2")):
        measured.measure(task, spec)
        # Every row measures at one path, as every gate row does; the
        # artifact carries its row's directory, merged flat (#2178).
        shutil.move(measured.run_dir, rows / f"coverage-run-{index}")
    merged = measured.base / "merged"
    none: list[str] = []
    assert none == coverage_merge.merge(sorted(rows.iterdir()), merged)
    # The merged directory is read at the rows' own path, as the job reads it.
    shutil.move(merged, measured.run_dir)
    split = measured.figure(measured.run_dir)
    shutil.rmtree(measured.run_dir)
    for task in TASKS:
        measured.measure(task, "")
    whole = measured.figure(measured.run_dir)
    assert whole == split
    assert split[1] < WHOLE  # `h(0)` is never run: a branch is missed


def test_one_row_merges_as_one_row(
    measured: Measured, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rows directory holding one `coverage-run-<n>/` is one row.

    The layout a lone match downloads to (#2178): the artifact
    carries its row's directory, so one row is never read as its
    own subdirectories.
    """
    measured.measure("one", "")
    rows = measured.base / "rows"
    rows.mkdir()
    shutil.move(measured.run_dir, rows / "coverage-run-6")
    merged = measured.base / "merged"
    code = coverage_merge.main([str(rows), str(merged)])
    out = capfd.readouterr().out
    assert code == 0
    assert f"coverage_merge: 1 row(s) gathered into {merged}\n" == out
    shutil.move(merged, measured.run_dir)
    split = measured.figure(measured.run_dir)
    shutil.rmtree(measured.run_dir)
    measured.measure("one", "")
    assert measured.figure(measured.run_dir) == split


ONE = """SF:a.ts
BRDA:1,0,0,1
BRDA:1,0,1,0
DA:1,1
DA:2,0
DA:3,1
LF:3
LH:2
end_of_record
"""

TWO = """SF:a.ts
BRDA:1,0,0,0
BRDA:1,0,1,2
DA:1,1
DA:2,1
DA:3,0
LF:3
LH:2
end_of_record
SF:b.ts
DA:1,0
LF:1
LH:0
end_of_record
"""


# The lcov merge: a hit on any row is a hit, totals counted afresh.
def test_two_partials_merge_to_their_union() -> None:
    """Each row covered a different line and branch: the merge has both."""
    data = coverage_merge.read_lcov(ONE)
    coverage_merge.merge_lcov(data, coverage_merge.read_lcov(TWO))
    text = coverage_merge.write_lcov(data)
    assert "SF:a.ts\nBRDA:1,0,0,1\nBRDA:1,0,1,2\nBRF:2\nBRH:2\n" in text
    assert "DA:1,2\nDA:2,1\nDA:3,1\nLF:3\nLH:3\nend_of_record\n" in text
    assert "SF:b.ts\nBRF:0\nBRH:0\nDA:1,0\nLF:1\nLH:0\n" in text


def test_the_summary_is_istanbuls() -> None:
    """Lines 3 of 4 and branches 2 of 2, floored to two places as istanbul does."""
    data = coverage_merge.read_lcov(ONE)
    coverage_merge.merge_lcov(data, coverage_merge.read_lcov(TWO))
    got = coverage_merge.summary(data)
    want = {
        "total": {
            "lines": {"total": 4, "covered": 3, "pct": 75.0},
            "branches": {"total": 2, "covered": 2, "pct": 100.0},
        }
    }
    assert want == got
    assert coverage_merge.percent(2, 3) == TWO_OF_THREE
    assert coverage_merge.percent(0, 0) == WHOLE


def test_rows_are_merged_by_leg() -> None:
    """TypeScript and Rust reports merge; Python and Go files sit side by side."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        for index, text in enumerate((ONE, TWO)):
            row = base / "rows" / f"r{index}"
            (row / "typescript" / "test").mkdir(parents=True)
            (row / "typescript" / "test" / "lcov.info").write_text(text, "utf-8")
            (row / "rust-lcov.info").write_text(text, "utf-8")
            (row / "go").mkdir()
            (row / "go" / f"covcounters.x.{index}").write_text("c", "utf-8")
            (row / "go" / "covmeta.x").write_text("m", "utf-8")
            (row / "python").mkdir()
            (row / "python" / f".coverage.host.{index}").write_text("d", "utf-8")
        run = base / "run"
        none: list[str] = []
        assert none == coverage_merge.merge(sorted((base / "rows").iterdir()), run)
        assert ts_lines(run / "typescript" / "test") == THREE_OF_FOUR
        assert "LH:3" in (run / "rust-lcov.info").read_text("utf-8")
        assert (run / "rust").is_dir()
        got = sorted(p.name for p in (run / "go").iterdir())
        want: list[str] = ["covcounters.x.0", "covcounters.x.1", "covmeta.x"]
        assert want == got
        assert len(list((run / "python").iterdir())) == PYTHON_PROCESSES


def ts_lines(task: Path) -> object:
    """Read the lines percentage of one task's merged summary.

    Returns:
        The summary's `total.lines.pct`.

    """
    summary = decoded.load_json((task / "coverage-summary.json").read_bytes())
    total = decoded.as_object(decoded.as_object(summary, "s").get("total"), "t")
    return decoded.as_object(total.get("lines"), "lines").get("pct")


def test_each_vitest_task_merges_into_its_own_directory() -> None:
    """Two tasks, one sharded over two rows: each merged apart (#2407).

    The run directory has the shape one runner's run leaves, one
    directory per task, for coverage:check to read into one figure.
    """
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        planted = (("r0", "test%3Aa", ONE), ("r1", "test%3Aa", TWO))
        for row, task, text in (*planted, ("r1", "test%3Ab", TWO)):
            (base / "rows" / row / "typescript" / task).mkdir(parents=True)
            (base / "rows" / row / "typescript" / task / "lcov.info").write_text(
                text, "utf-8"
            )
        run = base / "run"
        none: list[str] = []
        assert none == coverage_merge.merge(sorted((base / "rows").iterdir()), run)
        got = sorted(p.name for p in (run / "typescript").iterdir())
        want: list[str] = ["test%3Aa", "test%3Ab"]
        assert want == got
        assert ts_lines(run / "typescript" / "test%3Aa") == THREE_OF_FOUR
        assert ts_lines(run / "typescript" / "test%3Ab") == WHOLE / 2


def test_a_clash_is_red() -> None:
    """One name, two contents: red by name, never overwritten."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        for index in range(2):
            (base / "rows" / f"r{index}" / "go").mkdir(parents=True)
            (base / "rows" / f"r{index}" / "go" / "covmeta.x").write_text(
                str(index), "utf-8"
            )
        got = coverage_merge.merge(sorted((base / "rows").iterdir()), base / "run")
        want: list[str] = ["covmeta.x: rows r0 and r1 wrote it with different contents"]
        assert want == got


def test_two_rows_plpgsql_reports_reach_one_directory() -> None:
    """Each row's reports, both shapes, side by side for #2163's merge."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        (base / "rows" / "r0" / "plpgsql-coverage").mkdir(parents=True)
        (base / "rows" / "r0" / "plpgsql-coverage" / "db-a.json").write_text(
            "{}", "utf-8"
        )
        (base / "rows" / "r1").mkdir(parents=True)
        (base / "rows" / "r1" / "plpgsql-coverage.json").write_text("[]", "utf-8")
        run = base / "run"
        none: list[str] = []
        got = coverage_merge.merge(sorted((base / "rows").iterdir()), run)
        assert none == got
        files: list[str] = sorted(p.name for p in (run / "plpgsql-coverage").iterdir())
        want: list[str] = ["db-a.json", "r1.json"]
        assert want == files
        assert not (run / "plpgsql-coverage.json").exists()


def test_one_single_report_is_kept_as_the_file() -> None:
    """One row wrote the single report: kept as it is, and in the directory."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        (base / "rows" / "r0").mkdir(parents=True)
        (base / "rows" / "r0" / "plpgsql-coverage.json").write_text("{}", "utf-8")
        (base / "rows" / "r1").mkdir(parents=True)
        run = base / "run"
        none: list[str] = []
        assert none == coverage_merge.merge(sorted((base / "rows").iterdir()), run)
        assert (run / "plpgsql-coverage.json").read_text("utf-8") == "{}"
        assert (run / "plpgsql-coverage" / "r0.json").is_file()


def test_the_command_line() -> None:
    """Two directories, or argparse's usage exit."""
    with pytest.raises(SystemExit) as ended:
        coverage_merge.main([])
    assert ended.value.code == support.USAGE
    with tempfile.TemporaryDirectory() as scratch:
        assert coverage_merge.main([scratch, f"{scratch}/run"]) == 0


# A tracefile as vitest's lcov reporter writes one, with what the
# reader passes over: a test name, functions, a checksum, a branch
# never reached, and records outside any file's.
VITEST = """DA:7,9
TN:
SF:src/a:b.ts
FN:1,f
FNF:1
FNH:1
FNDA:3,f
DA:1,3,0f3c
DA:2,0
DA:1,2
BRDA:10,0,0,1
BRDA:9,0,0,-
BRDA:9,0,1,2,extra
BRDA:9,0,1,1
BRF:3
BRH:2
LF:2
LH:1
end_of_record
DA:2,5
BRDA:9,0,0,4
"""


def test_a_tracefile_is_read_as_its_writer_means_it() -> None:
    """Each line and branch of the file's record, and nothing outside it."""
    want: coverage_merge.Lcov = {
        "src/a:b.ts": (
            {1: 5, 2: 0},
            {("10", "0", "0"): 1, ("9", "0", "0"): 0, ("9", "0", "1"): 3},
        )
    }
    assert want == coverage_merge.read_lcov(VITEST)


def test_a_merge_into_nothing_is_the_tracefile() -> None:
    """Merged into an empty one, a tracefile's hits are its own."""
    data: coverage_merge.Lcov = {}
    coverage_merge.merge_lcov(data, coverage_merge.read_lcov(ONE))
    assert data == coverage_merge.read_lcov(ONE)


def test_branches_are_written_in_line_order() -> None:
    """Line 9 before line 10: a number, never text."""
    text = coverage_merge.write_lcov(coverage_merge.read_lcov(VITEST))
    assert text == (
        "SF:src/a:b.ts\n"
        "BRDA:9,0,0,0\nBRDA:9,0,1,3\nBRDA:10,0,0,1\nBRF:3\nBRH:2\n"
        "DA:1,5\nDA:2,0\nLF:2\nLH:1\nend_of_record\n"
    )


def plant(base: Path, files: dict[str, str]) -> list[Path]:
    """Write each row's files under `base/rows`.

    Returns:
        The rows, in order.

    """
    for name, text in files.items():
        (base / "rows" / name).parent.mkdir(parents=True, exist_ok=True)
        (base / "rows" / name).write_text(text, "utf-8")
    return sorted((base / "rows").iterdir())


def test_the_typescript_merge_is_written_whole() -> None:
    """The merged tracefile and its summary, byte for byte (#1872)."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        rows = plant(
            base,
            {"r0/typescript/t/lcov.info": ONE, "r1/typescript/t/lcov.info": TWO},
        )
        none: list[str] = []
        assert none == coverage_merge.merge(rows, base / "run")
        task = base / "run" / "typescript" / "t"
        assert (task / "lcov.info").read_text("utf-8") == (
            "SF:a.ts\nBRDA:1,0,0,1\nBRDA:1,0,1,2\nBRF:2\nBRH:2\n"
            "DA:1,2\nDA:2,1\nDA:3,1\nLF:3\nLH:3\nend_of_record\n"
            "SF:b.ts\nBRF:0\nBRH:0\nDA:1,0\nLF:1\nLH:0\nend_of_record\n"
        )
        assert (task / "coverage-summary.json").read_text("utf-8") == (
            '{"total": {"branches": {"covered": 2, "pct": 100.0, "total": 2},'
            ' "lines": {"covered": 3, "pct": 75.0, "total": 4}}}'
        )


def test_a_merge_run_again_is_whole() -> None:
    """The same rows into the same run directory: nothing red, nothing lost."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        rows = plant(
            base,
            {
                "r0/typescript/t/lcov.info": ONE,
                "r0/rust/profile": "p",
                "r0/rust-lcov.info": ONE,
                "r1/rust/profile": "q",
                "r1/rust-lcov.info": TWO,
                "r1/go/covmeta.x": "m",
            },
        )
        none: list[str] = []
        for _ in range(2):
            assert none == coverage_merge.merge(rows, base / "run")
        got = sorted(str(p.relative_to(base / "run")) for p in base.glob("run/**/*"))
        want: list[str] = [
            "go",
            "go/covmeta.x",
            "rust",
            "rust-lcov.info",
            "typescript",
            "typescript/t",
            "typescript/t/coverage-summary.json",
            "typescript/t/lcov.info",
        ]
        assert want == got


def test_a_rust_row_with_no_tracefile_still_makes_the_directory() -> None:
    """Each row's `rust/` is gathered as the one directory the leg reads."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        rows = plant(base, {"r0/rust/profile": "p", "r1/rust/profile": "q"})
        none: list[str] = []
        assert none == coverage_merge.merge(rows, base / "run")
        assert [p.name for p in (base / "run").iterdir()] == ["rust"]


# Each clash says what clashed: two rows, one row twice, or a row and
# the run directory. Before #1872 every one read "two rows wrote it".
@pytest.mark.parametrize(
    ("files", "clash"),
    [
        pytest.param(
            {"r0/coverage.rc": "a", "r1/coverage.rc": "b"},
            "coverage.rc: rows r0 and r1 wrote it with different contents",
            id="rc file",
        ),
        pytest.param(
            {
                "r0/plpgsql-coverage/db.json": "{}",
                "r1/plpgsql-coverage/db.json": "[]",
            },
            "db.json: rows r0 and r1 wrote it with different contents",
            id="plpgsql directory",
        ),
        pytest.param(
            {
                "r0/plpgsql-coverage/r0.json": "{}",
                "r0/plpgsql-coverage.json": "[]",
            },
            "r0.json: row r0 wrote it twice, with different contents",
            id="plpgsql single",
        ),
    ],
)
def test_every_clash_is_red_by_name(files: dict[str, str], clash: str) -> None:
    """Each place a row's file lands refuses other bytes under its name."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        got = coverage_merge.merge(plant(base, files), base / "run")
        want: list[str] = [clash]
        assert want == got


def test_a_single_report_never_overwrites_the_run() -> None:
    """The run already holds other bytes as the single report: red."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        rows = plant(base, {"r0/plpgsql-coverage.json": "{}"})
        (base / "run").mkdir()
        (base / "run" / "plpgsql-coverage.json").write_text("[]", "utf-8")
        got = coverage_merge.merge(rows, base / "run")
        want: list[str] = [
            (
                "plpgsql-coverage.json: the run directory already held it,"
                " and row r0 wrote other bytes"
            )
        ]
        assert want == got


def test_a_clash_is_found_by_content_not_by_size_and_time() -> None:
    """The run holds a file alike in size and modification time, not bytes."""
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        rows = plant(base, {"r0/go/covmeta.x": "a"})
        held = base / "run" / "go" / "covmeta.x"
        held.parent.mkdir(parents=True)
        held.write_text("b", "utf-8")
        for path in (rows[0] / "go" / "covmeta.x", held):
            os.utime(path, (0, 0))
        got = coverage_merge.merge(rows, base / "run")
        want: list[str] = [
            "covmeta.x: the run directory already held it, and row r0 wrote other bytes"
        ]
        assert want == got


def test_a_clash_on_the_command_line_is_red(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """Each defect named as a finding, and 1."""
    as_task("coverage:merge")
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        plant(base, {"r0/go/covmeta.x": "a", "r1/go/covmeta.x": "b"})
        status = coverage_merge.main([str(base / "rows"), str(base / "run")])
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            (
                "coverage:merge: covmeta.x:"
                " rows r0 and r1 wrote it with different contents\n"
            ),
        ),
    )


def test_no_rows_directory_gathers_none_into_a_new_run(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No rows arrived: none gathered, the run directory made, parents too."""
    with tempfile.TemporaryDirectory() as scratch:
        run = Path(scratch) / "a" / "b" / "run"
        assert coverage_merge.main([f"{scratch}/rows", str(run)]) == 0
        assert run.is_dir()
    assert capfd.readouterr().out == f"coverage_merge: 0 row(s) gathered into {run}\n"


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog, its description, and its two directories (#1872)."""
    with pytest.raises(SystemExit) as ended:
        coverage_merge.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said == (
        "usage: belt coverage-merge [-h] ROWS_DIR RUN_DIR Gather the rows"
        " positional arguments: ROWS_DIR RUN_DIR"
        " options: -h, --help show this help message and exit"
    )
