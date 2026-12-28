"""Each unit's measured time, read from what each row recorded (#2664).

    belt shard-times merge <reports> <times>   keep this run's times
    belt shard-times go <out>                  copy go test's output, and time it

A sharded row records each unit's time in the report its runner is
designed to write, beside the shard's report of what it ran
(belt/shard.py): `<stem>.ran.json`, and the runner's own report
`<stem><suffix>`. Only a sharded row records these (ORG_SHARD names n > 1).

    lints    mise's `--report-file`, `lint-<k>-of-<n>.json`: each task's
             `duration_ms`, for a task that ran (`passed` or `failed`);
             a skipped, cached, cancelled or unrun one records nothing.
    pytest   the JUnit report, xunit1: each testcase's `file` and
             `time`, summed per file; the Python property runner's
             (`python-properties`) is the same report.
    nextest  the JUnit report of a profile: each testcase's `classname`
             (the binary id) and `name`, as `<binary> <test>`.
    vitest   the repository's own reporter, at ORG_SHARD_DURATIONS
             (belt/shard_runner.py's protocol): each file's
             milliseconds.
    go test  this module's reader: each package's summary line, `ok`
             or `FAIL`, and its seconds; `(cached)` records nothing.

A Rust test's times are recorded sharded or not (#3466), in
`<stem>.times.jsonl`: `belt limited --times` (belt/limited.py) writes a line
for each test nextest started that passed, its `unit` as the nextest report
names one, and the CPU and the clock seconds it took. They are kept under two
names of their own, CPU and WALL, whatever task ran the test, since the
mutation run that reads them starts the test under none.

`merge` reads every report under <reports> into `{task: {unit:
seconds}}`, and writes it over the times in <times>, the file the
default branch's last push kept: a unit measured this run replaces its
stored time, and every other unit keeps it. Lints are the task
`ci:lint`, the row the plan names them by; every other report's task is
its shard's.

`go` is the reader `measured` starts beside a sharded `go test`
(belt/measured.py): it copies its standard input to its standard output
byte for byte, as it arrives, reads each package's summary line, and at
end of input writes `{package: seconds}` to <out>, `null` for a package
go reported `(cached)`. It ignores TERM, INT, HUP and QUIT, so a signal
reaches `go test` alone and the reader ends with go's output (#2313).

stdlib only.
"""

import argparse
import json
import os
import re
import signal
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from belt import decoded, shard, typed_std

if TYPE_CHECKING:
    from collections.abc import Callable

# The task the lint shards' times are kept under: the plan's lint row.
LINTS = "ci:lint"
# What each Rust test's CPU time and clock time are kept under (#3466).
CPU = "nextest:cpu"
WALL = "nextest:wall"
# Each lint shard's mise report, in the row's reports directory.
LINT_REPORT = re.compile(r"lint-[0-9]+-of-[0-9]+\.json")
# A task that ran, so its duration is its own.
RAN = frozenset({"passed", "failed"})
# go test's summary line for a package (`go help test`): `ok` or `FAIL`,
# the import path, then its seconds, which go writes to three places, or
# `(cached)`.
SUMMARY = re.compile(r"(?:ok|FAIL)\s+(\S+)\s+(?:([0-9]+\.[0-9]{3})s|\(cached\))")
# The signals the go reader leaves to `go test`, by name: Windows has no
# HUP and no QUIT (#3303).
IGNORED = frozenset({"SIGTERM", "SIGINT", "SIGHUP", "SIGQUIT"})
MILLISECONDS = 1000
# The most of go's output the reader takes at once.
CHUNK = 65536
# The reader's own descriptors: go's output in, the copy out.
STDIN = 0
STDOUT = 1

type Times = dict[str, float]


def lint_report(directory: str, k: int, n: int) -> Path:
    """Name a lint shard's mise report, in the row's reports directory.

    Returns:
        `<directory>/lint-<k>-of-<n>.json`, its directory made.

    """
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    return out / f"lint-{k}-of-{n}.json"


def mise_report(path: Path) -> Times:
    """Read the lints a mise `--report-file` timed.

    Returns:
        Each task that ran, its seconds.

    """
    doc = decoded.as_object(decoded.json_file(path), "mise report")
    out: Times = {}
    for entry in decoded.as_array(doc.get("tasks"), "tasks"):
        task = decoded.as_object(entry, "task")
        name = decoded.as_str(task.get("name"), "name")
        if decoded.as_str(task.get("status"), f"{name}: status") in RAN:
            ms = decoded.as_number(task.get("duration_ms"), f"{name}: duration_ms")
            out[name] = ms / MILLISECONDS
    return out


def testcases(path: Path) -> list[dict[str, str]]:
    """Read a JUnit report's testcases.

    Returns:
        Each testcase's attributes, in document order.

    """
    return [attrs for name, attrs in decoded.xml_file(path) if name == "testcase"]


def seconds(case: dict[str, str], key: str) -> float:
    """Read one testcase's `time`.

    Returns:
        Its seconds.

    Raises:
        UndecodableError: it has none, or it is not a number.

    """
    try:
        return float(case["time"])
    except KeyError, ValueError:
        msg = f"testcase {key} has no time"
        raise decoded.UndecodableError(msg) from None


def pytest_report(path: Path) -> Times:
    """Read a pytest xunit1 JUnit report, per test file.

    Returns:
        Each file's seconds, its testcases summed.

    Raises:
        UndecodableError: a testcase names no file: the report is not
            xunit1.

    """
    out: Times = {}
    for case in testcases(path):
        file = case.get("file")
        if file is None:
            msg = "a testcase has no file: the report is not xunit1"
            raise decoded.UndecodableError(msg)
        out[file] = out.get(file, 0.0) + seconds(case, file)
    return out


def nextest_report(path: Path) -> Times:
    """Read a nextest JUnit report, per test.

    Returns:
        `<binary-id> <test>`, as the adapter's population names it, its
        seconds.

    Raises:
        UndecodableError: a testcase does not name its binary and its
            test: the report is not nextest's.

    """
    out: Times = {}
    for case in testcases(path):
        if not case.keys() >= {"classname", "name"}:
            msg = "a testcase has no classname and name: the report is not nextest's"
            raise decoded.UndecodableError(msg)
        unit = f"{case['classname']} {case['name']}"
        out[unit] = seconds(case, unit)
    return out


def timed_report(path: Path) -> dict[str, Times]:
    """Read what `belt limited --times` wrote of a row's Rust tests (#3466).

    Returns:
        Each test's CPU seconds under CPU, and its clock seconds under WALL.

    """
    out: dict[str, Times] = {CPU: {}, WALL: {}}
    for line in decoded.text_file(path).splitlines():
        entry = decoded.as_object(decoded.load_json(line.encode()), "a test's times")
        unit = decoded.as_str(entry.get("unit"), "unit")
        out[CPU][unit] = decoded.as_number(entry.get("cpu"), f"{unit}: cpu")
        out[WALL][unit] = decoded.as_number(entry.get("wall"), f"{unit}: wall")
    return out


def vitest_report(path: Path) -> Times:
    """Read the vitest durations report (belt/shard_runner.py's protocol).

    Returns:
        Each file's seconds.

    """
    doc = decoded.as_object(decoded.json_file(path), "vitest durations")
    return {
        file: decoded.as_number(ms, file) / MILLISECONDS for file, ms in doc.items()
    }


def go_report(path: Path) -> Times:
    """Read the go reader's report.

    Returns:
        Each package go timed, its seconds; a cached one is left out.

    """
    doc = decoded.as_object(decoded.json_file(path), "go durations")
    return {
        package: decoded.as_number(taken, package)
        for package, taken in doc.items()
        if taken is not None
    }


# Each runner's report beside its shard's, and its reader.
FORMATS: dict[str, tuple[str, Callable[[Path], Times]]] = {
    "pytest": (".pytest.xml", pytest_report),
    "nextest": (".nextest.xml", nextest_report),
    "vitest": (".vitest.json", vitest_report),
    "go test": (".go.json", go_report),
    "python-properties": (".pytest.xml", pytest_report),
}


def collect(directory: Path) -> dict[str, Times]:
    """Read every unit's time the reports under a directory recorded.

    Returns:
        `{task: {unit: seconds}}`.

    """
    out: dict[str, Times] = {}
    for path in sorted(directory.rglob(f"*{shard.RAN}")):
        doc = decoded.as_object(decoded.json_file(path), str(path))
        runner = decoded.as_str(doc.get("runner"), f"{path}: runner")
        if runner not in FORMATS:
            continue
        suffix, read = FORMATS[runner]
        recorded = path.with_name(path.name.removesuffix(shard.RAN) + suffix)
        if recorded.is_file():
            task = decoded.as_str(doc.get("task"), f"{path}: task")
            out.setdefault(task, {}).update(read(recorded))
    for path in sorted(directory.rglob(f"*{shard.TIMED}")):
        for name, taken in timed_report(path).items():
            out.setdefault(name, {}).update(taken)
    for path in sorted(directory.rglob("lint-*.json")):
        if LINT_REPORT.fullmatch(path.name):
            out.setdefault(LINTS, {}).update(mise_report(path))
    return out


def merge(measured: dict[str, Times], previous: dict[str, Times]) -> dict[str, Times]:
    """Lay this run's times over the stored ones.

    Returns:
        Every task's units: a unit measured this run at its new time,
        every other unit at its stored one.

    """
    return {
        task: previous.get(task, {}) | measured.get(task, {})
        for task in previous.keys() | measured.keys()
    }


def follow(source: int, sink: BinaryIO) -> dict[str, float | None]:
    """Copy go test's output byte for byte, reading each package's summary.

    `source` is a file descriptor, read as its bytes arrive: each chunk
    is written on at once, not held for its line.

    Returns:
        Each package that printed a summary line, its seconds, or None
        for `(cached)`.

    """
    out: dict[str, float | None] = {}
    pending = b""
    while chunk := os.read(source, CHUNK):
        sink.write(chunk)
        sink.flush()
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            if found := SUMMARY.match(line.decode(errors="replace")):
                taken = typed_std.group(found, 2)
                out[typed_std.required(found, 1)] = (
                    None if taken is None else float(taken)
                )
    return out


def ignored() -> list[signal.Signals]:
    """Name the signals the go reader ignores that this platform has.

    Returns:
        Each of IGNORED that `signal` knows.

    """
    return [each for each in signal.Signals if each.name in IGNORED]


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed; each mode sets its own."""

    mode: str
    reports: str
    times: str
    out: str


def main(argv: list[str]) -> int:
    """Keep this run's times, or read go test's.

    Returns:
        0, or 2 for a malformed command line.

    """
    parser = argparse.ArgumentParser(
        prog="belt shard-times", description="Keep each unit's measured time"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    merging = modes.add_parser("merge", help="keep this run's times over the stored")
    merging.add_argument("reports", metavar="REPORTS_DIR")
    merging.add_argument("times", metavar="TIMES")
    modes.add_parser("go", help="copy go test's output and time it").add_argument(
        "out", metavar="OUT"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "go":
        for number in ignored():
            signal.signal(number, signal.SIG_IGN)
        with (
            open(
                STDOUT,
                "wb",
                closefd=False,  # pragma: no mutate -- open reads closefd for its truth, and None is false: the descriptor stays open either way
            ) as sink
        ):
            taken = follow(STDIN, sink)
        Path(args.out).write_text(json.dumps(taken))
        return 0
    path = Path(args.times)
    kept = merge(collect(Path(args.reports)), shard.stored(path))
    path.write_text(json.dumps(kept, sort_keys=True))
    print(f"shard-times: {sum(map(len, kept.values()))} units in {len(kept)} tasks")
    return 0
