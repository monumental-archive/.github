"""belt/typescript_properties.py, over what vitest leaves behind.

The properties beside `test_typescript_properties.py`'s fixed rows (#3663):

- Round trip (T): vitest's report and listing and fast-check's records
  are read as the files and the runs they hold.
- Judgment (J): a run is green only where every property file ran, was
  recorded, and kept its seed and its count; whatever vitest answers, the
  end is vitest's status or a refusal by name.
- Refusal (R): a document of any other shape, a seed or a shard that is
  none, is refused, and ends no other way.

vitest is answered in this process (tests/support/answering.py).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import dataclasses
import json
import operator
import os
import tempfile
from contextlib import chdir
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, pnpm_lock, shard, tracked
from belt import typescript_properties as tp
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

FILE = st.from_regex(r"[a-z]{1,3}(/[a-z]{1,3})?\.prop\.test\.ts", fullmatch=True)
VERSION = st.from_regex(r"[0-9]\.[0-9]{1,2}", fullmatch=True)


# T: the lockfile's entries.
PINNED = {
    "fast-check": "fast-check",
    "@fast-check/vitest": "fast-check",
    "vitest": "vitest",
    "@vitest/coverage-v8": "",
    "vitest-mock": "",
    "x-fast-check": "",
}


@given(
    st.lists(st.tuples(st.sampled_from(sorted(PINNED)), VERSION, st.booleans())),
    st.lists(st.sampled_from(["    vitest@4.1:", "  fast-check:", "packages:"])),
)
def test_the_lockfile_carries_what_its_entries_name(
    entries: list[tuple[str, str, bool]], noise: list[str]
) -> None:
    """An entry's own key, quoted or not, and no name that only holds it."""
    lines = [
        f"  '{name}@{version}':" if quoted else f"  {name}@{version}:"
        for name, version, quoted in entries
    ]
    got = tp.carried("\n".join([*noise, *lines]))
    assert got == {PINNED[name] for name, _, _ in entries} - {""}


# T, R: vitest's report.
RESULT = st.fixed_dictionaries(
    {}, optional={"name": FILE | JSON, "assertionResults": st.lists(JSON) | JSON}
)


@given(
    st.fixed_dictionaries({}, optional={"testResults": st.lists(RESULT) | JSON}) | JSON
)
@example({"testResults": [{"name": "a\0b"}]})
def test_a_report_is_its_files_and_counts_or_refused(report: object) -> None:
    """Each named file's count of tests; what vitest leaves out is none."""
    got = outcome(lambda: tp.report_runs(report))
    if isinstance(got, findings.RefusedError):
        assert isinstance(got, decoded.UndecodableError)
        return
    results = decoded.as_object(report, "report").get("testResults") or []
    want: dict[str, int] = {}
    for item in decoded.as_array(results, "testResults"):
        result = decoded.as_object(item, "a result")
        if name := result.get("name"):
            tests = decoded.as_array(result.get("assertionResults") or [], "tests")
            want[os.path.relpath(os.path.realpath(str(name)))] = len(tests)
    assert got == want


@given(st.lists(FILE), st.none() | JSON | JSON.map(lambda held: {"file": held}))
def test_a_listing_is_its_files_or_refused(files: list[str], odd: object) -> None:
    """Every file by its whole path; an entry that names none is refused."""
    entries: list[object] = [{"file": file} for file in files]
    listing = [*entries, *([] if odd is None else [odd])]
    got = outcome(lambda: tp.listed_files(listing))
    if isinstance(got, findings.RefusedError):
        assert odd is not None
        return
    whole = {os.path.realpath(file) for file in files}
    assert whole <= got
    assert len(got - whole) <= (odd is not None)


# T, R: fast-check's records.
FIELDS: dict[str, st.SearchStrategy[object]] = {
    "file": FILE,
    "test": st.text(max_size=5),
    "runs": st.integers(),
    "seed": st.integers(),
    "interrupted": st.booleans(),
    "examples": st.text(max_size=5),
    "failed": st.booleans(),
    "path": st.none() | st.text(max_size=5),
}
RECORD = st.fixed_dictionaries(FIELDS)


@given(st.lists(RECORD, max_size=4))
@example([
    {
        "file": "a.prop.test.ts",
        "test": "path",
        "runs": 0,
        "seed": 0,
        "interrupted": False,
        "examples": "",
        "failed": False,
        "path": None,
    }
])
def test_every_record_is_read_whole_and_in_one_order(
    records: list[dict[str, object]],
) -> None:
    """Whichever ended first: by file, then test, then examples."""
    source = "".join(f"{json.dumps(record)}\n" for record in records)
    got = tp.recorded(source.encode())
    read = [dataclasses.asdict(record) for record in got]
    in_order = operator.itemgetter("file", "test", "examples", "runs", "seed")
    assert sorted(read, key=in_order) == sorted(records, key=in_order)
    keys = [(record.file, record.test, record.examples) for record in got]
    assert keys == sorted(keys)
    for record in got:
        assert f": {record.runs} runs, seed {record.seed}," in record.line()
        path = "" if record.path is None else f", path: {json.dumps(record.path)}"
        assert record.replay() == (
            f"failed: {record.file}: {record.test}: replay with"
            f" {{ seed: {record.seed}{path} }}"
        )


@given(
    st.sampled_from(sorted(FIELDS)).flatmap(
        lambda field: st.builds(lambda held, odd: {**held, field: odd}, RECORD, JSON)
    )
    | JSON,
    st.none() | st.integers(1, 40),
)
def test_any_record_is_read_or_refused_by_its_number(
    record: object, cut: int | None
) -> None:
    """A field of another shape, or a line cut short: refused, no other end."""
    line = json.dumps(record).encode()[:cut]
    got = outcome(lambda: tp.recorded(line))
    if isinstance(got, findings.RefusedError):
        assert isinstance(got, decoded.UndecodableError)
        assert str(got).startswith("property record 1")
        return
    assert len(got) == 1


# J: the whole command, over what vitest does.
class Vitest(NamedTuple):
    """What the repository's vitest does with each file, and how it ends."""

    # The files its own config collects, each a second run with no seed.
    collects: list[str]
    # Of the property files: those it does not run, does not record, or
    # records with `field` not as it was dealt.
    skips: list[str]
    unrecorded: list[str]
    broken: list[str]
    field: str
    # What it leaves of its listing and its report, and how each start ends:
    # no status is a vitest that cannot be started.
    listed: bytes | None
    listing: int | None
    report: bytes | None
    status: int | None


FILES = ["a.prop.test.ts", "b/c.prop.test.mts"]
SOME = st.lists(st.sampled_from(FILES), unique=True)
FEW = st.just(list[str]()) | SOME
LEFT = st.just(b"whole") | st.none() | st.binary(max_size=4)
STATUS = st.sampled_from([0, 0, 0, 0, 1, 134, None])
VITEST = st.builds(
    Vitest,
    FEW,
    FEW,
    FEW,
    FEW,
    st.sampled_from(["runs", "seed", "interrupted"]),
    LEFT,
    STATUS,
    LEFT,
    STATUS,
)
QUIET = Vitest([], [], [], [], "runs", b"whole", 0, b"whole", 0)


def vitest(does: Vitest) -> Callable[[Call], Answer]:
    """Answer as this vitest: its listing, or its run with what that writes.

    Returns:
        The answers.

    """

    def named(file: str) -> str:
        return str(Path.cwd() / file)

    def ending(status: int | None) -> Answer:
        if status is None:
            raise PermissionError(13, "Permission denied")
        return Answer(status, b"said\n")

    def leave(path: str, left: bytes | None, whole: object) -> None:
        if left is not None:
            held = json.dumps(whole).encode() if left == b"whole" else left
            Path(path).write_bytes(held)

    def answer(call: Call) -> Answer:
        assert call.program == "vitest"
        if call.argv[1] == "list":
            listed = [{"file": named(file)} for file in does.collects]
            leave(call.after("--json"), does.listed, listed)
            return ending(does.listing)
        ran = [file for file in call.argv if file in FILES and file not in does.skips]
        runs = int(call.env["ORG_PROPERTY_RUNS"])
        with Path(call.env["ORG_PROPERTY_RECORDS"]).open("a") as records:
            for file in ran:
                if file in does.unrecorded:
                    continue
                broken = file in does.broken
                record = {
                    "file": named(file),
                    "test": "holds",
                    "runs": runs - (broken and does.field == "runs"),
                    "seed": int(call.env["ORG_PROPERTY_SEED"])
                    + (broken and does.field == "seed"),
                    "interrupted": broken and does.field == "interrupted",
                    "examples": "0f",
                    "failed": does.status == 1,
                    "path": None,
                }
                records.write(f"{json.dumps(record)}\n")
        results = [{"name": named(f), "assertionResults": [{}]} for f in ran]
        leave(call.env["ORG_PROPERTY_REPORT"], does.report, {"testResults": results})
        return ending(does.status)

    return answer


def collects_nothing(does: Vitest) -> bool:
    """Say whether the gate may run the files: no other run collects them.

    Returns:
        True for a listing vitest ended well and that names none of them.

    """
    if does.listing != 0 or does.listed is None:
        return False
    if does.listed == b"whole":
        return not does.collects
    listed = does.listed
    held = outcome(lambda: tp.listed_files(decoded.load_json(listed)))
    return not isinstance(held, findings.RefusedError)


def reads(report: bytes | None) -> bool:
    """Say whether what vitest left is a report.

    Returns:
        True for the whole one, and for any other the reader reads.

    """
    if report is None:
        return False
    if report == b"whole":
        return True
    held = outcome(lambda: tp.report_runs(decoded.load_json(report)))
    return not isinstance(held, findings.RefusedError)


LOCK = "packages:\n\n  fast-check@4.9.0:\n    x\n\n  vitest@4.1.12:\n    x\n"
# More digits than Python reads as a number.
LONG = "1" * 4301
SEED = st.none() | st.sampled_from(["", "7", "-1", "x", "²", LONG, str(2**31)])
SHARD = st.sampled_from(["", "1/1", "1/3", "3/3", "4/3", "x", f"1/{LONG}"])


@given(
    name=st.sampled_from(["gate", "audit"]),
    does=VITEST,
    seed=SEED,
    named=SHARD,
    config=st.booleans(),
)
@example(name="gate", does=QUIET, seed=None, named="", config=True)
@example(
    name="gate", does=QUIET._replace(listing=None), seed=None, named="", config=False
)
@example(name="gate", does=QUIET._replace(status=1), seed=None, named="", config=False)
@example(name="audit", does=QUIET, seed="7", named="3/3", config=False)
@example(name="audit", does=QUIET._replace(status=1), seed="7", named="", config=False)
@example(
    name="audit",
    does=QUIET._replace(broken=FILES, field="interrupted"),
    seed="7",
    named="",
    config=False,
)
def test_a_run_is_green_only_where_every_property_held(
    *, name: str, does: Vitest, seed: str | None, named: str, config: bool
) -> None:
    """Ran, recorded, at its seed and its count, and collected nowhere else."""

    def tracks(path: str) -> bool:
        return config and path == tp.CONFIGS[0]

    env = {} if seed is None else {"ORG_PROPERTY_SEED": seed}
    label = tp.PROFILES[name].label
    with tempfile.TemporaryDirectory() as scratch, chdir(scratch):
        runner = Path(tp.RUNNER)
        runner.parent.mkdir(parents=True)
        runner.touch(0o755)
        with (
            answering(vitest(does), **env, **{shard.VARIABLE: named}) as tools,
            pytest.MonkeyPatch.context() as patched,
        ):
            patched.setattr(pnpm_lock, "read", lambda: LOCK)
            patched.setattr(tracked, "files", lambda *_: FILES)
            patched.setattr(tracked, "has", tracks)
            done = ended(label, lambda: tp.main([name]))
    starts = [call.argv[1] for call in tools.calls]
    malformed = named in {"4/3", "x", f"1/{LONG}"} or (
        name == "audit" and seed in {"-1", "x", "²", LONG, str(2**31)}
    )
    if malformed:
        assert (done.status, starts) == (support.USAGE, [])
        return
    if name == "gate" and not collects_nothing(does):
        unstarted = does.listing is None
        assert (done.status, starts) == (126 if unstarted else 1, ["list"])
        return
    assert starts == (["list", "run"] if name == "gate" else ["run"])
    if does.status is None:
        assert done.status == 126
        return
    if does.status:
        assert done.status == does.status
        finished = "did not finish" not in done.err
        assert name == "gate" or finished is reads(does.report)
        return
    clean = does.report == b"whole" and not {
        *does.skips,
        *does.unrecorded,
        *does.broken,
    }
    assert done.status == (0 if clean else 1)
    assert (f"{label}: every property file held\n" in done.out) is clean


@given(
    lock=st.sampled_from([
        None,
        "",
        "packages:\n\n  vitest@4.1:\n",
        "\n  fast-check@4.9:\n",
        LOCK,
    ]),
    files=st.sampled_from([[], FILES]),
    installed=st.booleans(),
)
def test_a_tree_with_no_property_is_a_skip_and_one_with_no_vitest_is_red(
    *, lock: str | None, files: list[str], installed: bool
) -> None:
    """No fast-check or no file: a skip. No vitest to run them: a refusal."""
    with tempfile.TemporaryDirectory() as scratch, chdir(scratch):
        if installed:
            Path(tp.RUNNER).parent.mkdir(parents=True)
            Path(tp.RUNNER).touch(0o755)
        with (
            answering(vitest(QUIET)) as tools,
            pytest.MonkeyPatch.context() as patched,
        ):
            patched.setattr(pnpm_lock, "read", lambda: lock)
            patched.setattr(tracked, "files", lambda *_: files)
            patched.setattr(tracked, "has", lambda _: False)
            done = ended("t", lambda: tp.run("gate"))
    carried = set[str]() if lock is None else tp.carried(lock)
    if "fast-check" not in carried or not files:
        assert (done.status, tools.calls) == (0, [])
        assert done.out.endswith(", skipped\n")
    elif "vitest" not in carried or not installed:
        assert (done.status, tools.calls) == (1, [])
    else:
        assert done.status == 0
