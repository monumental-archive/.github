"""Each runner's own report of each unit's time, read and kept (#2664).

belt/shard_times.py reads every format a sharded row records: one row
per format, each on a report its runner wrote in a real run
(tests/testdata/SOURCE.md says how each was made). Then the merge (a
unit measured this run replaces its stored time; an unmeasured one keeps
it), the reports a run leaves under one directory, and the go reader,
which copies go's output as it reads it.
"""

import json
import os
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, shard, shard_times
from belt.tree import PACKAGE
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

RECORDED = support.CANON / "tests" / "testdata" / "shard-times"


def recorded(name: str) -> bytes:
    """Read one recorded report.

    Returns:
        Its bytes.

    """
    return (RECORDED / name).read_bytes()


# One row per format, on its recorded report.
def test_a_mise_report_times_each_lint_that_ran() -> None:
    """Each task's `duration_ms`, as seconds."""
    got = shard_times.mise_report(recorded("mise-2026.12.2-lints.json"))
    assert got == {"lint:toml": 0.242, "lint:task-shell": 0.233, "lint:go": 0.638}


def test_a_skipped_lint_records_nothing() -> None:
    """`skipped` carries a duration, and it is not the lint's."""
    got = shard_times.mise_report(recorded("mise-2026.12.2-skipped.json"))
    assert got == {"lint:plain": 0.008}


@pytest.mark.parametrize("status", ["passed", "failed"])
def test_a_lint_that_ran_records_its_time(status: str) -> None:
    """A failed lint ran too: its time is its own."""
    report = {"tasks": [{"name": "lint:a", "status": status, "duration_ms": 1500}]}
    assert shard_times.mise_report(json.dumps(report).encode()) == {"lint:a": 1.5}


@pytest.mark.parametrize("status", ["skipped", "cached", "cancelled", "not_run"])
def test_a_lint_that_did_not_run_records_nothing(status: str) -> None:
    """Each status mise documents for a task it did not run to its end."""
    report = {"tasks": [{"name": "lint:a", "status": status, "duration_ms": 9}]}
    assert shard_times.mise_report(json.dumps(report).encode()) == {}


def test_a_pytest_report_times_each_file() -> None:
    """Each file's testcases summed, under the name the share uses."""
    got = shard_times.pytest_report(recorded("pytest-9.2.0-xunit1.xml"))
    assert sorted(got) == ["tests/test_arguments.py", "tests/test_findings.py"]
    assert got["tests/test_arguments.py"] == pytest.approx(0.003)
    assert got["tests/test_findings.py"] == pytest.approx(0.918)


def test_a_nextest_report_times_each_test() -> None:
    """`<binary-id> <test>`, as the nextest adapter's population names it."""
    got = shard_times.nextest_report(recorded("nextest-0.9.152-junit.xml"))
    assert got == {
        "alpha tests::t_one": 0.013,
        "alpha tests::t_two": 0.013,
        "beta tests::t_one": 0.015,
        "beta::it t_four": 0.014,
        "beta::it t_three": 0.014,
    }


def test_the_vitest_durations_report_times_each_file() -> None:
    """Each file's milliseconds, as seconds."""
    got = shard_times.vitest_report(recorded("vitest-5.1.2-durations.json"))
    assert sorted(got) == ["t/b.test.js", "t/merge.test.js"]
    assert got["t/b.test.js"] == pytest.approx(0.023633542)
    assert got["t/merge.test.js"] == pytest.approx(0.023735584)


def test_a_cached_go_package_records_nothing() -> None:
    """`ex/a` was `(cached)`: no time; `ex/b` its seconds."""
    got = shard_times.go_report(recorded("go-1.27.4-reader.json"))
    assert got == {"ex/b": 0.552}


@pytest.mark.parametrize(
    ("read", "source", "message"),
    [
        pytest.param(
            shard_times.mise_report, b"[]", "mise report is not an object", id="mise"
        ),
        pytest.param(
            shard_times.mise_report,
            b'{"tasks": [{"name": "lint:a", "status": "passed"}]}',
            "lint:a: duration_ms is not a number",
            id="mise-duration",
        ),
        pytest.param(
            shard_times.pytest_report,
            b'<testsuite><testcase name="t" time="1"/></testsuite>',
            "a testcase has no file: the report is not xunit1",
            id="pytest-xunit2",
        ),
        pytest.param(
            shard_times.pytest_report,
            b'<testsuite><testcase file="f.py" time="x"/></testsuite>',
            "testcase f.py has no time",
            id="pytest-time",
        ),
        pytest.param(
            shard_times.nextest_report,
            b'<testsuite><testcase classname="b" name="t"/></testsuite>',
            "testcase b t has no time",
            id="nextest-time",
        ),
        pytest.param(
            shard_times.vitest_report,
            b'{"f.test.ts": "9"}',
            "f.test.ts is not a number",
            id="vitest",
        ),
        pytest.param(
            shard_times.go_report, b'{"ex/a": true}', "ex/a is not a number", id="go"
        ),
    ],
)
def test_a_report_off_its_shape_is_refused_by_name(
    read: Callable[[bytes], shard_times.Times], source: bytes, message: str
) -> None:
    """Each reader names what it could not read."""
    with pytest.raises(decoded.UndecodableError) as caught:
        read(source)
    assert str(caught.value) == message


# The merge: this run over what the default branch kept.
def test_a_measured_unit_replaces_its_stored_time() -> None:
    """`a` measured again: its new time."""
    got = shard_times.merge({"t": {"a": 2.0}}, {"t": {"a": 9.0}})
    assert got == {"t": {"a": 2.0}}


def test_an_unmeasured_unit_keeps_its_stored_time() -> None:
    """`b` not measured this run (a cached package): kept; `c` new."""
    got = shard_times.merge(
        {"t": {"c": 1.0}, "new": {"x": 3.0}},
        {"t": {"b": 4.0}, "old": {"y": 5.0}},
    )
    assert got == {"new": {"x": 3.0}, "old": {"y": 5.0}, "t": {"b": 4.0, "c": 1.0}}


def plant(directory: Path, stem: str, runner: str, task: str) -> None:
    """Write a shard's report, as belt/shard.py names it.

    Each test row is a task of its own here: the reports of one run sit
    side by side in the coverage job's directory.
    """
    report = {"task": task, "runner": runner, "scope": "", "shard": 1, "of": 2}
    (directory / f"{stem}{shard.RAN}").write_text(
        json.dumps(report | {"population": [], "ran": []})
    )


def test_a_run_s_reports_are_collected_by_task(tmp_path: Path) -> None:
    """Every runner's report beside its shard's, and every lint shard's."""
    (tmp_path / "row-1").mkdir()
    plant(tmp_path / "row-1", "test_py.1-of-2.pytest.7", "pytest", "test:py")
    (tmp_path / "row-1" / "test_py.1-of-2.pytest.7.pytest.xml").write_bytes(
        recorded("pytest-9.2.0-xunit1.xml")
    )
    plant(tmp_path, "test_rs.1-of-2.nextest.8", "nextest", "test:rs")
    (tmp_path / "test_rs.1-of-2.nextest.8.nextest.xml").write_bytes(
        recorded("nextest-0.9.152-junit.xml")
    )
    plant(tmp_path, "test_ts.1-of-2.vitest.9", "vitest", "test:ts")
    (tmp_path / "test_ts.1-of-2.vitest.9.vitest.json").write_bytes(
        recorded("vitest-5.1.2-durations.json")
    )
    plant(tmp_path, "test_go.1-of-2.go_test.10", "go test", "test:go")
    (tmp_path / "test_go.1-of-2.go_test.10.go.json").write_bytes(
        recorded("go-1.27.4-reader.json")
    )
    (tmp_path / "lint-3-of-4.json").write_bytes(recorded("mise-2026.12.2-lints.json"))
    got = shard_times.collect(tmp_path)
    assert sorted(got) == ["ci:lint", "test:go", "test:py", "test:rs", "test:ts"]
    assert got["ci:lint"] == {
        "lint:toml": 0.242,
        "lint:task-shell": 0.233,
        "lint:go": 0.638,
    }
    assert got["test:go"] == {"ex/b": 0.552}
    assert sorted(got["test:py"]) == [
        "tests/test_arguments.py",
        "tests/test_findings.py",
    ]
    assert sorted(got["test:rs"]) == [
        "alpha tests::t_one",
        "alpha tests::t_two",
        "beta tests::t_one",
        "beta::it t_four",
        "beta::it t_three",
    ]
    assert sorted(got["test:ts"]) == ["t/b.test.js", "t/merge.test.js"]


@pytest.mark.parametrize(
    ("runner", "suffix", "source", "units"),
    [
        (
            "python-properties",
            ".pytest.xml",
            "pytest-9.2.0-xunit1.xml",
            ["tests/test_arguments.py", "tests/test_findings.py"],
        ),
        (
            "typescript-properties",
            ".vitest.json",
            "vitest-5.1.2-durations.json",
            ["t/b.test.js", "t/merge.test.js"],
        ),
    ],
)
def test_a_property_runner_s_times_are_collected(
    runner: str, suffix: str, source: str, units: list[str], tmp_path: Path
) -> None:
    """Each property runner's report beside its shard's: its files' times."""
    stem = f"test_p.1-of-2.{runner}.7"
    plant(tmp_path, stem, runner, "test:p")
    (tmp_path / f"{stem}{suffix}").write_bytes(recorded(source))
    got = shard_times.collect(tmp_path)
    assert sorted(got) == ["test:p"]
    assert sorted(got["test:p"]) == units


def test_a_report_with_no_times_beside_it_adds_none(tmp_path: Path) -> None:
    """A runner that recorded nothing, and one with no format of its own."""
    plant(tmp_path, "test_py.1-of-2.pytest.7", "pytest", "test:py")
    plant(tmp_path, "test_m.1-of-2.stryker.8", "stryker", "test:m")
    (tmp_path / "lint-notes.json").write_text("{}")
    assert shard_times.collect(tmp_path) == {}


def test_merge_writes_the_kept_times_over_the_stored(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`belt shard-times merge`: the file the save step keeps."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "lint-1-of-2.json").write_bytes(recorded("mise-2026.12.2-skipped.json"))
    times = tmp_path / "shard-times.json"
    kept: dict[str, dict[str, float]] = {
        "ci:lint": {"lint:fresh": 40.0, "lint:plain": 9.0}
    }
    times.write_text(json.dumps(kept))
    assert shard_times.main(["merge", str(reports), str(times)]) == 0
    assert shard.stored(times) == {"ci:lint": {"lint:fresh": 40.0, "lint:plain": 0.008}}
    assert capfd.readouterr() == ("shard-times: 2 units in 1 tasks\n", "")


def test_merge_with_nothing_stored_writes_this_runs(tmp_path: Path) -> None:
    """The default branch's first save: no file restored."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "lint-1-of-2.json").write_bytes(recorded("mise-2026.12.2-lints.json"))
    times = tmp_path / "shard-times.json"
    assert shard_times.main(["merge", str(reports), str(times)]) == 0
    assert shard.stored(times) == {
        "ci:lint": {"lint:go": 0.638, "lint:task-shell": 0.233, "lint:toml": 0.242}
    }


def test_a_lint_report_is_named_for_its_shard(tmp_path: Path) -> None:
    """`lint-<k>-of-<n>.json`, its directory made."""
    got = shard_times.lint_report(str(tmp_path / "deep"), 3, 4)
    assert got == tmp_path / "deep" / "lint-3-of-4.json"
    assert got.parent.is_dir()


# The go reader, run as `measured` starts it: a process on a pipe.
def reader(out: Path) -> subprocess.Popen[bytes]:
    """Start `belt shard-times go`, its input a pipe.

    Returns:
        The reader.

    """
    return subprocess.Popen(
        [sys.executable, "-I", str(PACKAGE), "shard-times", "go", str(out)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=support.environment(),
    )


@pytest.mark.belt_child
def test_the_reader_copies_gos_output_and_times_each_package(tmp_path: Path) -> None:
    """Its output is go's, byte for byte; its file names every summary line."""
    output = recorded("go-1.27.4-test.txt") + b"--- FAIL: TestC\nFAIL\tex/c\t1.250s\n"
    out = tmp_path / "times.json"
    with reader(out) as proc:
        copied, _ = proc.communicate(output)
    assert copied == output
    assert decoded.load_json(out.read_bytes()) == {
        "ex/a": None,
        "ex/b": 0.552,
        "ex/c": 1.25,
    }


@pytest.mark.belt_child
def test_the_reader_passes_a_partial_line_on_at_once(tmp_path: Path) -> None:
    """A chunk is written on as it arrives, not held for its newline."""
    with reader(tmp_path / "times.json") as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(b"=== RUN   TestA")
        proc.stdin.flush()
        assert os.read(proc.stdout.fileno(), 64) == b"=== RUN   TestA"
        proc.stdin.close()
        assert proc.wait() == 0


@pytest.mark.belt_child
@pytest.mark.parametrize(
    "number", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT]
)
def test_the_reader_leaves_a_signal_to_go(number: int, tmp_path: Path) -> None:
    """Signalled, it reads on to the end of go's output."""
    out = tmp_path / "times.json"
    with reader(out) as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(b"ok  \tex/a\t0.100s\n")
        proc.stdin.flush()
        assert proc.stdout.readline() == b"ok  \tex/a\t0.100s\n"
        proc.send_signal(number)
        proc.stdin.write(b"ok  \tex/b\t0.200s\n")
        proc.stdin.close()
        assert proc.stdout.read() == b"ok  \tex/b\t0.200s\n"
        assert proc.wait() == 0
    assert decoded.load_json(out.read_bytes()) == {"ex/a": 0.1, "ex/b": 0.2}


def test_usage(capfd: pytest.CaptureFixture[str]) -> None:
    """No mode is a usage error, exit 2."""
    with pytest.raises(SystemExit) as ended:
        shard_times.main([])
    assert ended.value.code == support.USAGE
    assert "the following arguments are required: mode" in capfd.readouterr().err
