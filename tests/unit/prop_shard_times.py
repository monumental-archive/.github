"""belt/shard_times.py's readers, over reports no runner wrote.

The properties beside `test_shard_times.py`'s fixed rows (#3663):

- Round trip (T): each runner's report, whatever it names and however long
  each unit took, is read as those units and their seconds; what `merge`
  keeps, the next run reads.
- Refusal (R): any document is the times it holds or the decoder's
  refusal, never a time the kept file could not hold.
- Copy (C): the go reader writes on every byte it reads, wherever its
  reads break the output, and names each package's summary.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import math
import signal
import tempfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, shard, shard_times
from tests.support import shared as support
from tests.support.ended import captured
from tests.support.prop_json import JSON

# What an XML attribute can hold.
WORD = st.text(
    st.characters(
        min_codepoint=0x20, exclude_categories=["Cs"], exclude_characters="\ufffe\uffff"
    ),
    max_size=6,
)
SECONDS = st.floats(0, 1e6)
STEM = "t.1-of-2.x.1"


def document(cases: list[dict[str, str]]) -> bytes:
    """Write a JUnit report of these testcases.

    Returns:
        The report.

    """
    written = (
        " ".join(f"{name}={quoteattr(value)}" for name, value in case.items())
        for case in cases
    )
    body = "".join(f"<testcase {attributes}/>" for attributes in written)
    return f"<testsuites><testsuite>{body}</testsuite></testsuites>".encode()


def taken(text: str) -> float | None:
    """Read a testcase's `time` as a number of seconds.

    Returns:
        The seconds, or None where it is no finite number.

    """
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


CASE = st.fixed_dictionaries(
    {},
    optional={
        "file": WORD,
        "classname": WORD,
        "name": WORD,
        "time": st.floats().map(repr) | WORD,
    },
)


# T, R: the two JUnit dialects.
@given(st.lists(CASE, max_size=4))
@example([{"file": "a", "time": "nan"}])
@example([{"classname": "b", "name": "t", "time": "1e999"}])
@example([{"file": "a", "time": "0.5"}, {"file": "a", "time": "0.25"}])
@example([{"file": "a", "time": "1e308"}, {"file": "a", "time": "1e308"}])
def test_a_junit_report_is_its_times_or_refused(cases: list[dict[str, str]]) -> None:
    """Each file's sum and each test's seconds, where every case says both."""
    timed = [taken(case.get("time", "")) for case in cases]
    for read, keys in (
        (shard_times.pytest_report, ("file",)),
        (shard_times.nextest_report, ("classname", "name")),
    ):
        whole = all(key in case for case in cases for key in keys)
        want: dict[str, float] = {}
        # What a file's cases add up to, which can pass what a float holds.
        sums = [0.0]
        for case, seconds in zip(cases, timed, strict=True):
            if whole and seconds is not None:
                unit = " ".join(case[key] for key in keys)
                before = want.get(unit, 0.0) if keys == ("file",) else 0.0
                want[unit] = before + seconds
                sums.append(want[unit])
        if None in timed or not whole or not all(map(math.isfinite, sums)):
            with pytest.raises(decoded.UndecodableError):
                support.from_file(read, document(cases))
            continue
        assert support.from_file(read, document(cases)) == want


@given(st.binary(max_size=60) | WORD.map(str.encode))
def test_any_bytes_are_a_junit_report_or_refused(source: bytes) -> None:
    """No testcase and no time, or the decoder's refusal."""
    for read in (shard_times.pytest_report, shard_times.nextest_report):
        with contextlib.suppress(decoded.UndecodableError):
            assert support.from_file(read, source) == {}


STATUS = st.sampled_from(["passed", "failed", "skipped", "cached", "cancelled"])
TIMED = st.fixed_dictionaries({
    "name": WORD,
    "status": STATUS,
    "duration_ms": st.integers(0, 10**9),
})
TASK = TIMED | st.fixed_dictionaries({
    "name": WORD | JSON,
    "status": STATUS | JSON,
    "duration_ms": st.integers(0, 10**9) | JSON,
})


def as_seconds(value: object) -> float:
    """Read a decoded number of milliseconds as seconds.

    Returns:
        The seconds.

    """
    return decoded.as_number(value, "ms") / 1000


# R: mise's report.
@given(
    st.fixed_dictionaries({
        "tasks": st.lists(TIMED, max_size=3) | st.lists(TASK, max_size=3) | JSON
    })
    | JSON
)
@example({"tasks": [{"name": "lint:a", "status": "passed", "duration_ms": 10**400}]})
def test_mises_report_is_its_times_or_refused(report: object) -> None:
    """Each task that ran and its seconds; every other is left out."""
    try:
        got = support.from_file(shard_times.mise_report, json.dumps(report).encode())
    except decoded.UndecodableError:
        return
    listed = decoded.as_array(decoded.as_object(report, "report")["tasks"], "tasks")
    entries = [decoded.as_object(entry, "task") for entry in listed]
    assert got == {
        str(entry["name"]): as_seconds(entry["duration_ms"])
        for entry in entries
        if entry["status"] in {"passed", "failed"}
    }


# R: the two reports that are one object of numbers.
@given(st.dictionaries(WORD, st.none() | st.integers() | SECONDS | JSON) | JSON)
@example({"a": 10**400})
@example({"a": None})
@example({"a": True})
def test_an_object_of_times_is_read_or_refused(report: object) -> None:
    """Milliseconds of vitest's, and go's seconds with a cached one left out."""
    source = json.dumps(report).encode()
    table = report if decoded.is_object(report) else None

    def whole(values: list[object]) -> bool:
        return all(
            isinstance(v, int | float) and not isinstance(v, bool) and abs(v) < 1e300
            for v in values
        )

    for read, skipped, per in (
        (shard_times.vitest_report, False, 1000),
        (shard_times.go_report, True, 1),
    ):
        try:
            got = support.from_file(read, source)
        except decoded.UndecodableError:
            held = [] if table is None else [*table.values()]
            kept = [v for v in held if not (skipped and v is None)]
            assert table is None or not whole(kept)
            continue
        assert table is not None
        assert got == {
            unit: decoded.as_number(value, unit) / per
            for unit, value in table.items()
            if value is not None
        }


RUNNERS = st.sampled_from([*shard_times.FORMATS, "typescript-properties", "another"])


def own_report(runner: str, units: dict[str, float]) -> bytes:
    """Write what a runner leaves of its units' times.

    Returns:
        The report, in the runner's own format.

    """
    if runner == "nextest":
        return document([
            {"classname": "b", "name": unit, "time": repr(seconds)}
            for unit, seconds in units.items()
        ])
    if shard_times.FORMATS[runner][0].endswith(".xml"):
        return document([
            {"file": unit, "time": repr(seconds)} for unit, seconds in units.items()
        ])
    return json.dumps(units).encode()


# T: a run's reports, kept over the last one's.
@given(
    runner=RUNNERS,
    units=st.dictionaries(WORD, SECONDS, max_size=3),
    stored=st.dictionaries(WORD, SECONDS, max_size=3),
    recorded=st.booleans(),
    lint=st.sampled_from([
        "lint-1-of-2.json",
        "lint-x.json",
        "deep/lint-2-of-2.json",
    ]),
)
def test_what_a_run_keeps_the_next_run_reads(
    *,
    runner: str,
    units: dict[str, float],
    stored: dict[str, float],
    recorded: bool,
    lint: str,
) -> None:
    """New times over the stored, a report that is not there passed over."""
    known = runner in shard_times.FORMATS and recorded
    with tempfile.TemporaryDirectory() as scratch:
        reports, kept = Path(scratch, "reports"), Path(scratch, "times.json")
        (reports / "deep").mkdir(parents=True)
        kept.write_text(json.dumps({"test:a": stored}))
        named = {"task": "test:a", "runner": runner}
        (reports / f"{STEM}{shard.RAN}").write_text(json.dumps(named))
        if known:
            suffix = shard_times.FORMATS[runner][0]
            (reports / f"{STEM}{suffix}").write_bytes(own_report(runner, units))
        timed = {"name": "lint:x", "status": "passed", "duration_ms": 1500}
        (reports / lint).write_text(json.dumps({"tasks": [timed]}))
        merged = ["merge", str(reports), str(kept)]
        said = captured(lambda: shard_times.main(merged))
        read = shard.stored(kept)
        measured = {
            unit: decoded.as_number(seconds, unit) for unit, seconds in units.items()
        }
    if runner == "vitest":
        measured = {unit: seconds / 1000 for unit, seconds in measured.items()}
    if runner == "nextest":
        measured = {f"b {unit}": seconds for unit, seconds in measured.items()}
    want = {"test:a": stored | (measured if known else {})}
    if "of" in lint:
        want["ci:lint"] = {"lint:x": 1.5}
    assert read == want
    count = sum(map(len, want.values()))
    done = f"shard-times: {count} units in {len(want)} tasks\n"
    assert (said.returned, said.out) == (0, done)


PACKAGE = st.from_regex(r"[a-z]{1,4}(/[a-z]{1,4}){0,2}", fullmatch=True)


def summary(verdict: str, package: str, milliseconds: int | None) -> tuple[bytes, str]:
    """Write a package's summary line as go does.

    Returns:
        The line, and the package it names.

    """
    said = "(cached)" if milliseconds is None else f"{milliseconds / 1000:.3f}s"
    return f"{verdict}\t{package}\t{said}\n".encode(), package


SUMMARY = st.builds(
    summary,
    st.sampled_from(["ok  ", "FAIL"]),
    PACKAGE,
    st.none() | st.integers(0, 10**7),
)
# A test's own output, which never opens as a summary does.
NOISE = st.binary(max_size=12).map(
    lambda said: (b"| " + said.replace(b"\n", b" ") + b"\n", "")
)


# C: go's output, however the reads cut it.
@given(st.lists(SUMMARY | NOISE, max_size=6), st.binary(max_size=5), st.integers(1, 40))
def test_the_go_reader_copies_and_times(
    said: list[tuple[bytes, str]], tail: bytes, chunk: int
) -> None:
    """Every byte out as it came, and each summary's last word on a package."""
    output = b"".join(line for line, _ in said) + b"| " + tail.replace(b"\n", b"")
    want: dict[str, float | None] = {}
    for line, package in said:
        if package:
            word = line.split()[-1].decode()
            want[package] = None if word == "(cached)" else float(word[:-1])
    left: list[str] = []
    with (
        tempfile.TemporaryDirectory() as scratch,
        Path(scratch, "in").open("wb+") as source,
        Path(scratch, "copy").open("wb+") as sink,
        pytest.MonkeyPatch.context() as patched,
    ):
        source.write(output)
        source.seek(0)
        patched.setattr(shard_times, "CHUNK", chunk)
        patched.setattr(shard_times, "STDIN", source.fileno())
        patched.setattr(shard_times, "STDOUT", sink.fileno())
        # This process's own signals stay as they are.
        patched.setattr(signal, "signal", lambda each, _: left.append(each.name))
        times = Path(scratch, "times.json")
        assert shard_times.main(["go", str(times)]) == 0
        assert Path(scratch, "copy").read_bytes() == output
        assert decoded.json_file(times) == want
        assert shard_times.go_report(times) == {
            package: seconds for package, seconds in want.items() if seconds is not None
        }
    # A signal that ends go test leaves the reader to read its last lines.
    assert set(left) == shard_times.IGNORED & signal.Signals.__members__.keys()
