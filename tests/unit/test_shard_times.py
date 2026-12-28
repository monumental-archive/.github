"""Each runner's own report of each unit's time, read and kept (#2664).

belt/shard_times.py reads every format a sharded row records: one row
per format, each on a report its runner wrote in a real run
(tests/testdata/SOURCE.md says how each was made). Then the merge (a
unit measured this run replaces its stored time; an unmeasured one keeps
it), and the reports a run leaves under one directory. Then the go
reader, which copies go's output as it reads it: what it copies and what
it times. What only a process on a pipe shows, a partial line passed on
at once and a signal left to go, is tests/repo/test_shard_times.py's.
"""

import json
import os
import signal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, shard, shard_times
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

BROKEN_JSON = "Expecting value: line 1 column 7 (char 6)"
BROKEN_XML = "no element found: line 1, column 3"
RECORDED = Path(__file__).resolve().parents[1] / "testdata" / "shard-times"


def recorded(name: str) -> bytes:
    """Read one recorded report.

    Returns:
        Its bytes.

    """
    return (RECORDED / name).read_bytes()


def planted(directory: Path, report: object) -> Path:
    """Write a report as mise writes it.

    Returns:
        Its path.

    """
    path = directory / "lint-1-of-1.json"
    path.write_text(json.dumps(report))
    return path


# One row per format, on its recorded report.
def test_a_mise_report_times_each_lint_that_ran() -> None:
    """Each task's `duration_ms`, as seconds."""
    got = shard_times.mise_report(RECORDED / "mise-2026.12.2-lints.json")
    assert got == {"lint:toml": 0.242, "lint:task-shell": 0.233, "lint:go": 0.638}


def test_a_skipped_lint_records_nothing() -> None:
    """`skipped` carries a duration, and it is not the lint's."""
    got = shard_times.mise_report(RECORDED / "mise-2026.12.2-skipped.json")
    assert got == {"lint:plain": 0.008}


@pytest.mark.parametrize("status", ["passed", "failed"])
def test_a_lint_that_ran_records_its_time(status: str, tmp_path: Path) -> None:
    """A failed lint ran too: its time is its own."""
    report = {"tasks": [{"name": "lint:a", "status": status, "duration_ms": 1500}]}
    assert shard_times.mise_report(planted(tmp_path, report)) == {"lint:a": 1.5}


@pytest.mark.parametrize("status", ["skipped", "cached", "cancelled", "not_run"])
def test_a_lint_that_did_not_run_records_nothing(status: str, tmp_path: Path) -> None:
    """Each status mise documents for a task it did not run to its end."""
    report = {"tasks": [{"name": "lint:a", "status": status, "duration_ms": 9}]}
    assert shard_times.mise_report(planted(tmp_path, report)) == {}


def test_a_pytest_report_times_each_file() -> None:
    """Each file's testcases summed, under the name the share uses."""
    got = shard_times.pytest_report(RECORDED / "pytest-9.2.0-xunit1.xml")
    assert sorted(got) == ["tests/test_arguments.py", "tests/test_findings.py"]
    assert got["tests/test_arguments.py"] == pytest.approx(0.003)
    assert got["tests/test_findings.py"] == pytest.approx(0.918)


def test_a_nextest_report_times_each_test() -> None:
    """`<binary-id> <test>`, as the nextest adapter's population names it."""
    got = shard_times.nextest_report(RECORDED / "nextest-0.9.152-junit.xml")
    assert got == {
        "alpha tests::t_one": 0.013,
        "alpha tests::t_two": 0.013,
        "beta tests::t_one": 0.015,
        "beta::it t_four": 0.014,
        "beta::it t_three": 0.014,
    }


def test_an_unsplit_nextest_row_keeps_each_tests_cpu_and_wall_time(
    tmp_path: Path,
) -> None:
    """Kept over the stored ones, under no task's name (#3466).

    The row is no shard, so it left no report of what it ran, and its
    platform's directory holds this alone.
    """
    row = tmp_path / "reports" / "linux-x64"
    row.mkdir(parents=True)
    (row / "test__default.1-of-1.nextest.7.times.jsonl").write_text(
        '{"unit": "alpha tests::a", "cpu": 0.5, "wall": 0.25}\n'
        '{"unit": "alpha::it b", "cpu": 0.01, "wall": 2}\n'
    )
    times = tmp_path / "shard-times.json"
    stored = {"nextest:cpu": {"alpha tests::a": 9.0, "alpha tests::old": 1.0}}
    times.write_text(json.dumps(stored))
    assert shard_times.main(["merge", str(tmp_path / "reports"), str(times)]) == 0
    assert shard.stored(times) == {
        "nextest:cpu": {
            "alpha tests::a": 0.5,
            "alpha tests::old": 1.0,
            "alpha::it b": 0.01,
        },
        "nextest:wall": {"alpha tests::a": 0.25, "alpha::it b": 2},
    }


def test_the_times_of_every_row_are_collected_together(tmp_path: Path) -> None:
    """Two shards of a nextest run: every test of each."""
    for shard_of, unit in (("1-of-2", "a"), ("2-of-2", "b")):
        (tmp_path / f"t.{shard_of}.nextest.7.times.jsonl").write_text(
            json.dumps({"unit": unit, "cpu": 1.0, "wall": 2.0}) + "\n"
        )
    assert shard_times.collect(tmp_path) == {
        "nextest:cpu": {"a": 1.0, "b": 1.0},
        "nextest:wall": {"a": 2.0, "b": 2.0},
    }


def test_the_vitest_durations_report_times_each_file() -> None:
    """Each file's milliseconds, as seconds."""
    got = shard_times.vitest_report(RECORDED / "vitest-5.1.2-durations.json")
    assert sorted(got) == ["t/b.test.js", "t/merge.test.js"]
    assert got["t/b.test.js"] == pytest.approx(0.023633542)
    assert got["t/merge.test.js"] == pytest.approx(0.023735584)


def test_a_cached_go_package_records_nothing() -> None:
    """`ex/a` was `(cached)`: no time; `ex/b` its seconds."""
    got = shard_times.go_report(RECORDED / "go-1.27.4-reader.json")
    assert got == {"ex/b": 0.552}


@pytest.mark.parametrize(
    ("read", "source", "message"),
    [
        pytest.param(
            shard_times.mise_report, b"[]", "mise report is not an object", id="mise"
        ),
        pytest.param(
            shard_times.mise_report, b"{}", "tasks is not a list", id="mise-tasks"
        ),
        pytest.param(
            shard_times.mise_report,
            b'{"tasks": [1]}',
            "task is not an object",
            id="mise-task",
        ),
        pytest.param(
            shard_times.mise_report,
            b'{"tasks": [{"status": "passed"}]}',
            "name is not a string",
            id="mise-name",
        ),
        pytest.param(
            shard_times.mise_report,
            b'{"tasks": [{"name": "lint:a"}]}',
            "lint:a: status is not a string",
            id="mise-status",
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
            shard_times.nextest_report,
            b'<testsuite><testcase name="t" time="1"/></testsuite>',
            "a testcase has no classname and name: the report is not nextest's",
            id="nextest-classname",
        ),
        pytest.param(
            shard_times.nextest_report,
            b'<testsuite><testcase classname="b" time="1"/></testsuite>',
            "a testcase has no classname and name: the report is not nextest's",
            id="nextest-name",
        ),
        pytest.param(
            shard_times.timed_report,
            b"[]\n",
            "a test's times is not an object",
            id="timed-shape",
        ),
        pytest.param(
            shard_times.timed_report, b"{}\n", "unit is not a string", id="timed-unit"
        ),
        pytest.param(
            shard_times.timed_report,
            b'{"unit": "b t"}\n',
            "b t: cpu is not a number",
            id="timed-cpu",
        ),
        pytest.param(
            shard_times.timed_report,
            b'{"unit": "b t", "cpu": 1}\n',
            "b t: wall is not a number",
            id="timed-wall",
        ),
        pytest.param(
            shard_times.vitest_report,
            b"[]",
            "vitest durations is not an object",
            id="vitest-shape",
        ),
        pytest.param(
            shard_times.vitest_report,
            b'{"f.test.ts": "9"}',
            "f.test.ts is not a number",
            id="vitest",
        ),
        pytest.param(
            shard_times.go_report,
            b"[]",
            "go durations is not an object",
            id="go-shape",
        ),
        pytest.param(
            shard_times.go_report, b'{"ex/a": true}', "ex/a is not a number", id="go"
        ),
    ],
)
def test_a_report_off_its_shape_is_refused_by_name(
    read: Callable[[Path], shard_times.Times],
    source: bytes,
    message: str,
    tmp_path: Path,
) -> None:
    """Each reader names what it could not read."""
    report = tmp_path / "report"
    report.write_bytes(source)
    with pytest.raises(decoded.UndecodableError) as caught:
        read(report)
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


def test_the_python_property_runner_s_times_are_collected(tmp_path: Path) -> None:
    """Its report beside its shard's: its files' times."""
    stem = "test_p.1-of-2.python-properties.7"
    plant(tmp_path, stem, "python-properties", "test:p")
    source = recorded("pytest-9.2.0-xunit1.xml")
    (tmp_path / f"{stem}.pytest.xml").write_bytes(source)
    got = shard_times.collect(tmp_path)
    assert sorted(got) == ["test:p"]
    assert sorted(got["test:p"]) == [
        "tests/test_arguments.py",
        "tests/test_findings.py",
    ]


def test_the_typescript_properties_owe_no_times() -> None:
    """Dealt by runs, which take no time to deal by (#3057)."""
    assert "typescript-properties" not in shard_times.FORMATS


def test_the_shards_of_one_task_are_collected_together(tmp_path: Path) -> None:
    """Two shards of a test task, and two of the lints: every unit of each."""
    for shard_of, source in (("1-of-2", {"ex/a": 1.0}), ("2-of-2", {"ex/b": 2.0})):
        plant(tmp_path, f"test_go.{shard_of}.go_test.7", "go test", "test:go")
        (tmp_path / f"test_go.{shard_of}.go_test.7.go.json").write_text(
            json.dumps(source)
        )
    (tmp_path / "lint-1-of-2.json").write_bytes(recorded("mise-2026.12.2-lints.json"))
    (tmp_path / "lint-2-of-2.json").write_bytes(recorded("mise-2026.12.2-skipped.json"))
    assert shard_times.collect(tmp_path) == {
        "test:go": {"ex/a": 1.0, "ex/b": 2.0},
        "ci:lint": {
            "lint:toml": 0.242,
            "lint:task-shell": 0.233,
            "lint:go": 0.638,
            "lint:plain": 0.008,
        },
    }


def test_a_report_with_no_times_beside_it_adds_none(tmp_path: Path) -> None:
    """A runner with no format of its own, and one that recorded nothing.

    Each is passed over, and the shard read after them still counts.
    """
    plant(tmp_path, "test_a.1-of-2.stryker.8", "stryker", "test:a")
    plant(tmp_path, "test_b.1-of-2.pytest.7", "pytest", "test:b")
    plant(tmp_path, "test_c.1-of-2.go_test.9", "go test", "test:c")
    (tmp_path / "test_c.1-of-2.go_test.9.go.json").write_text('{"ex/a": 1.0}')
    (tmp_path / "lint-notes.json").write_text("{}")
    assert shard_times.collect(tmp_path) == {"test:c": {"ex/a": 1.0}}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("[]", " is not an object"),
        ('{"task": "test:go"}', ": runner is not a string"),
        ('{"runner": "go test"}', ": task is not a string"),
    ],
)
def test_a_shards_report_off_its_shape_is_refused_by_file(
    source: str, message: str, tmp_path: Path
) -> None:
    """The refusal names the shard's report and what it lacks."""
    path = tmp_path / f"test_go.1-of-2.go_test.7{shard.RAN}"
    path.write_text(source)
    (tmp_path / "test_go.1-of-2.go_test.7.go.json").write_text("{}")
    with pytest.raises(decoded.UndecodableError) as caught:
        shard_times.collect(tmp_path)
    assert str(caught.value) == f"{path}{message}"


def test_a_shards_report_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """A shard's report that is not JSON, named by its path (#3116)."""
    path = tmp_path / f"x{shard.RAN}"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        shard_times.collect(tmp_path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


@pytest.mark.parametrize(
    ("runner", "name", "source", "said"),
    [
        ("vitest", "x.vitest.json", '{"a": ', BROKEN_JSON),
        ("go test", "x.go.json", '{"a": ', BROKEN_JSON),
        (None, "lint-1-of-2.json", '{"a": ', BROKEN_JSON),
        ("pytest", "x.pytest.xml", "<a>", BROKEN_XML),
        ("nextest", "x.nextest.xml", "<a>", BROKEN_XML),
    ],
)
def test_a_time_report_that_does_not_decode_carries_its_file(
    runner: str | None, name: str, source: str, said: str, tmp_path: Path
) -> None:
    """The runner's own report is the subject, not the shard's (#3116)."""
    if runner is not None:
        ran = tmp_path / f"x{shard.RAN}"
        ran.write_text(json.dumps({"runner": runner, "task": "t"}))
    path = tmp_path / name
    path.write_text(source)
    with pytest.raises(decoded.UndecodableError) as caught:
        shard_times.collect(tmp_path)
    assert (caught.value.subject, str(caught.value)) == (str(path), said)


def test_merge_writes_the_kept_times_over_the_stored(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`belt shard-times merge`: the file the save step keeps, its keys sorted."""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "lint-1-of-2.json").write_bytes(recorded("mise-2026.12.2-skipped.json"))
    times = tmp_path / "shard-times.json"
    kept: dict[str, dict[str, float]] = {
        "test:go": {"ex/b": 2.0, "ex/a": 1.0},
        "ci:lint": {"lint:plain": 9.0, "lint:fresh": 40.0},
    }
    times.write_text(json.dumps(kept))
    assert shard_times.main(["merge", str(reports), str(times)]) == 0
    assert times.read_text() == (
        '{"ci:lint": {"lint:fresh": 40.0, "lint:plain": 0.008},'
        ' "test:go": {"ex/a": 1.0, "ex/b": 2.0}}'
    )
    assert capfd.readouterr() == ("shard-times: 4 units in 2 tasks\n", "")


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


def test_merge_with_no_report_keeps_the_stored(tmp_path: Path) -> None:
    """No row of the push left a time, so no artifact made the directory."""
    times = tmp_path / "shard-times.json"
    times.write_text('{"ci:lint": {"lint:toml": 0.2}}')
    assert shard_times.main(["merge", str(tmp_path / "reports"), str(times)]) == 0
    assert shard.stored(times) == {"ci:lint": {"lint:toml": 0.2}}


def test_a_lint_report_is_named_for_its_shard(tmp_path: Path) -> None:
    """`lint-<k>-of-<n>.json`, its directory made, or there already."""
    where = tmp_path / "a" / "deep"
    assert shard_times.lint_report(str(where), 3, 4) == where / "lint-3-of-4.json"
    assert where.is_dir()
    assert shard_times.lint_report(str(where), 4, 4) == where / "lint-4-of-4.json"


# The go reader: go's output copied on, each package's summary line read.
@pytest.mark.parametrize(
    ("output", "times"),
    [
        pytest.param(
            b"ok  \tex/a\t0.100s\nFAIL\tex/b\t12.250s\nok  \tex/c\t(cached)\n",
            {"ex/a": 0.1, "ex/b": 12.25, "ex/c": None},
            id="summaries",
        ),
        pytest.param(
            b"ok  \tex/a\t0.100s\tcoverage: 50.0% of statements\n",
            {"ex/a": 0.1},
            id="a-coverage-figure-after-it",
        ),
        pytest.param(
            b"FAIL\tex/a [build failed]\n?   \tex/b\t[no test files]\n",
            {},
            id="no-summary",
        ),
        pytest.param(
            b"ok  \t1.2.3\t1.2.3s\nok  \tex/a\t0.100s\n",
            {"ex/a": 0.1},
            id="a-tests-own-line-is-not-gos-seconds",
        ),
        pytest.param(
            b"\xff\xfe printed by a test\nok  \tex/a\t0.100s\n",
            {"ex/a": 0.1},
            id="bytes-that-are-not-utf-8",
        ),
        pytest.param(
            b"-" * (shard_times.CHUNK - 5) + b"\nok  \tex/a\t0.100s\n",
            {"ex/a": 0.1},
            id="a-summary-over-two-chunks",
        ),
        pytest.param(b"", {}, id="nothing"),
    ],
)
def test_the_go_reader_copies_every_byte_and_times_each_package(
    output: bytes, times: dict[str, float | None], tmp_path: Path
) -> None:
    """The copy is whole before the sink is closed: each chunk is flushed."""
    source = tmp_path / "go.txt"
    source.write_bytes(output)
    copy = tmp_path / "copy.txt"
    with source.open("rb") as given, copy.open("wb") as sink:
        assert shard_times.follow(given.fileno(), sink) == times
        assert copy.read_bytes() == output


@pytest.fixture
def handlers() -> Iterator[None]:
    """Put back the signal handlers the go reader replaces."""
    held = {number: signal.getsignal(number) for number in shard_times.ignored()}
    yield
    for number, handler in held.items():
        signal.signal(number, handler)


@pytest.mark.usefixtures("handlers")
def test_go_copies_its_input_and_writes_the_times(
    tmp_path: Path,
    capfdbinary: pytest.CaptureFixture[bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`belt shard-times go`: go's output on, its times in the file named.

    It ignores the four signals, and leaves standard output open.
    """
    source = tmp_path / "go.txt"
    source.write_bytes(recorded("go-1.27.4-test.txt"))
    out = tmp_path / "times.json"
    with source.open("rb") as given:
        monkeypatch.setattr(shard_times, "STDIN", given.fileno())
        assert shard_times.main(["go", str(out)]) == 0
    os.write(shard_times.STDOUT, b"after\n")
    assert capfdbinary.readouterr() == (
        recorded("go-1.27.4-test.txt") + b"after\n",
        b"",
    )
    assert decoded.load_json(out.read_bytes()) == decoded.load_json(
        recorded("go-1.27.4-reader.json")
    )
    ignored = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)
    assert [signal.getsignal(number) for number in ignored] == [signal.SIG_IGN] * 4


# The command line.
def test_usage(capfd: pytest.CaptureFixture[str]) -> None:
    """No mode is a usage error, exit 2."""
    with pytest.raises(SystemExit) as ended:
        shard_times.main([])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr() == (
        "",
        (
            "usage: belt shard-times [-h] {merge,go} ...\n"
            "belt shard-times: error: the following arguments are required: mode\n"
        ),
    )


def test_the_reader_ignores_each_of_the_four_the_platform_has() -> None:
    """Every platform the canon's tests run on has them all."""
    four = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT}
    assert set(shard_times.ignored()) == four


def test_a_platform_without_hup_and_quit_ignores_term_and_int(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows' `signal` has neither (#3303)."""
    lacks = {"SIGHUP", "SIGQUIT"}
    windows = [each for each in signal.Signals if each.name not in lacks]
    monkeypatch.setattr(signal, "Signals", windows)
    assert set(shard_times.ignored()) == {signal.SIGTERM, signal.SIGINT}
