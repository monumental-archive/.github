"""Every shard's share is its task's whole population, each item once (#2160).

belt/shard.py names a shard (ORG_SHARD=k/n), writes what each shard
ran, and holds the union of every shard's report to the population it
chose from. These rows plant the union's two failures (a shard that
drops an item, one that repeats one) and each of its other refusals, by
message, a report out of shape refused by its field, each report
written or not, and the command line's answers; then hand a pytest
run over a fixture tree its share at 1/2 and 2/2 (shard_runner.py, in
process), run each share for real, and hold what the two shards
reported to the whole suite.
"""

import argparse
import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    launcher,
    pytest_env,
    shard,
    shard_runner,
)
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def doc(
    k: int, n: int, ran: list[str], population: list[str] | None = None
) -> dict[str, object]:
    """Make one shard's report of task `t`, runner `r`.

    Returns:
        The report, as shard.report writes it.

    """
    return {
        "task": "t",
        "runner": "r",
        "scope": "",
        "shard": k,
        "of": n,
        "population": population or ["a", "b", "c", "d"],
        "ran": ran,
    }


# ORG_SHARD is k/n with 1 <= k <= n, or nothing.
def test_good() -> None:
    """1/2, 2/2 and 4/4 name shards; empty names none."""
    assert shard.parse("1/2") == (1, 2)
    assert shard.parse(" 2/2 ") == (2, 2)
    assert shard.parse("4/4") == (4, 4)
    assert shard.parse("") is None


@pytest.mark.parametrize("raw", ["0/2", "3/2", "1/0", "x/2", "1", "1/2/3", "-1/2"])
def test_bad(raw: str) -> None:
    """Zero, k above n, and anything not two numbers: refused by name."""
    with pytest.raises(findings.RefusedError) as caught:
        shard.parse(raw)
    assert (str(caught.value), caught.value.subject, caught.value.status) == (
        f"ORG_SHARD={raw!r} is not a shard (k/n, 1 <= k <= n)",
        "",
        1,
    )


def test_a_named_variable_is_named_in_its_refusal() -> None:
    """Read from MUTANTS_SHARD, a refusal names MUTANTS_SHARD (#2199)."""
    assert shard.parse("4/4", "MUTANTS_SHARD") == (4, 4)
    with pytest.raises(findings.RefusedError) as caught:
        shard.parse("0/4", "MUTANTS_SHARD")
    want = "MUTANTS_SHARD='0/4' is not a shard (k/n, 1 <= k <= n)"
    assert want == str(caught.value)


@pytest.mark.parametrize(
    ("raw", "want"), [(None, "1 1\n"), ("", "1 1\n"), ("3/4", "3 4\n")]
)
def test_name_prints_k_and_n(
    raw: str | None,
    want: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`belt shard name <VARIABLE>`: `k n`, and `1 1` unset or empty."""
    if raw is None:
        monkeypatch.delenv("MUTANTS_SHARD", raising=False)
    else:
        monkeypatch.setenv("MUTANTS_SHARD", raw)
    assert launcher.ended(lambda: shard.main(["name", "MUTANTS_SHARD"])) == 0
    assert capfd.readouterr() == (want, "")


def test_name_refuses_a_malformed_shard(
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Malformed: nothing on stdout, the reader's finding, exit 2."""
    as_task("audit:mutants")
    monkeypatch.setenv("MUTANTS_SHARD", "0/4")
    assert (
        launcher.ended(lambda: shard.main(["name", "MUTANTS_SHARD"])) == support.USAGE
    )
    want = "audit:mutants: MUTANTS_SHARD='0/4' is not a shard (k/n, 1 <= k <= n)\n"
    assert capfd.readouterr() == ("", want)


# The union check, planted: each defect red by name.
def test_whole() -> None:
    """Two shards that split the population exactly: green."""
    got = shard.union([doc(1, 2, ["a", "c"]), doc(2, 2, ["b", "d"])], {"t": 2})
    assert got == []


def test_a_shard_drops_an_item() -> None:
    """`d` ran nowhere: red, naming it."""
    got = shard.union([doc(1, 2, ["a", "c"]), doc(2, 2, ["b"])], {"t": 2})
    assert got == ["t: r: ran on no shard: d"]


def test_a_shard_repeats_an_item() -> None:
    """`c` ran on both: red, naming it."""
    got = shard.union([doc(1, 2, ["a", "c"]), doc(2, 2, ["b", "c", "d"])], {"t": 2})
    assert got == ["t: r: ran on more than one shard: c"]


def test_a_shard_reported_nothing() -> None:
    """Shard 2 of 2 is missing: red, naming it, and what it would have run."""
    got = shard.union([doc(1, 2, ["a", "c"])], {"t": 2})
    want = ["t: r: shard(s) 2 of 2 reported nothing", "t: r: ran on no shard: b, d"]
    assert want == got


def test_shards_disagree_on_the_population() -> None:
    """Two shards that chose from different lists: red."""
    got = shard.union(
        [doc(1, 2, ["a"], ["a", "b"]), doc(2, 2, ["b"], ["a", "b", "c"])], {"t": 2}
    )
    assert got == ["t: r: the shards chose from 2 different populations"]


def test_an_item_outside_the_population() -> None:
    """A shard ran what it did not choose from: red."""
    got = shard.union([doc(1, 2, ["a", "c", "z"]), doc(2, 2, ["b", "d"])], {"t": 2})
    assert got == ["t: r: ran but is not in the population: z"]


def test_a_sharded_task_with_no_runner_that_takes_a_share() -> None:
    """A task planned on 3 shards that nothing reported for: red."""
    got = shard.union([], {"t": 3, "ci:lint": 1})
    want = [
        (
            "t: planned on 3 shards, and no shard reported what it ran:"
            " its command runs no runner that takes a share"
        )
    ]
    assert want == got


def test_a_task_the_plan_did_not_shard() -> None:
    """A report from a task the plan gave one runner: red."""
    got = shard.union([doc(1, 2, ["a", "b", "c", "d"])], {})
    assert got == ["t: r: reported by a task the plan did not shard"]


def test_each_defect_of_the_union_is_a_finding(
    as_task: Callable[[str], None], tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Red: every defect written by name, nothing on stdout, exit 1."""
    as_task("gate")
    (tmp_path / "t.ran.json").write_text(json.dumps(doc(1, 2, ["a", "b", "c"])))
    assert launcher.ended(lambda: shard.main(["union", str(tmp_path), "t=2"])) == 1
    want = (
        "gate: t: r: shard(s) 2 of 2 reported nothing\ngate: t: r: ran on no shard: d\n"
    )
    assert capfd.readouterr() == ("", want)


def test_the_unions_refusals_say_what_they_share(tmp_path: Path) -> None:
    """The group is named for the check, its refusals one per defect."""
    (tmp_path / "t.ran.json").write_text(json.dumps(doc(1, 2, ["a", "b", "c"])))
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError, match=r"^t: r: shard\(s\) 2 of 2 reported nothing$"
        ),
        pytest.RaisesExc(findings.RefusedError, match=r"^t: r: ran on no shard: d$"),
        match=r"^a shard's share is not its population$",
    ):
        shard.main(["union", str(tmp_path), "t=2"])


def test_a_whole_union_names_every_sharded_task(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Green: each task planned on more than one shard, named; one shard is not."""
    for task in ("a", "b"):
        for k, ran in ((1, ["a", "c"]), (2, ["b", "d"])):
            report = doc(k, 2, ran) | {"task": task}
            (tmp_path / f"{task}.{k}.ran.json").write_text(json.dumps(report))
    assert (
        launcher.ended(
            lambda: shard.main(["union", str(tmp_path), "a=2", "b=2", "c=1"])
        )
        == 0
    )
    want = "shard: every shard's share is its whole population: a, b\n"
    assert capfd.readouterr() == (want, "")


def test_no_report_names_none_sharded(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Green with every task on one shard: none is named."""
    assert launcher.ended(lambda: shard.main(["union", str(tmp_path), "t=1"])) == 0
    want = "shard: every shard's share is its whole population: none sharded\n"
    assert capfd.readouterr() == (want, "")


def test_a_report_that_is_no_object_is_refused_by_name(tmp_path: Path) -> None:
    """The reader names the file whose document is not an object."""
    (tmp_path / "sub").mkdir()
    path = tmp_path / "sub" / "r.ran.json"
    path.write_text("[]")
    with pytest.raises(decoded.UndecodableError) as caught:
        shard.load(tmp_path)
    assert str(caught.value) == f"{path} is not an object"


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("task", 1, "task is not a string"),
        ("runner", 1, "runner is not a string"),
        ("scope", 1, "scope is not a string"),
        ("shard", "1", "shard is not an integer"),
        ("of", "2", "of is not an integer"),
        ("population", "a", "population is not a list"),
        ("population", [1], "population is not a string"),
        ("ran", "a", "ran is not a list"),
        ("ran", [1], "ran is not a string"),
    ],
)
def test_a_malformed_report_is_refused_by_its_field(
    key: str, value: object, message: str
) -> None:
    """Each field of a report read by name, so a refusal names the field."""
    with pytest.raises(decoded.UndecodableError) as caught:
        shard.union([doc(1, 1, ["a", "b", "c", "d"]) | {key: value}], {"t": 1})
    assert str(caught.value) == message


def test_a_scope_is_named_beside_its_runner() -> None:
    """A runner's scope, when it has one, is said with its name."""
    report = doc(1, 2, ["a", "b", "c", "d"]) | {"scope": "src"}
    got = shard.union([report], {"t": 2})
    assert got == ["t: r (src): shard(s) 2 of 2 reported nothing"]


def test_every_defect_of_every_task_is_said() -> None:
    """A task that reported nothing, one the plan did not shard, and a gap."""
    stray = doc(1, 2, ["a"]) | {"task": "a"}
    got = shard.union([stray, doc(1, 2, ["a", "b", "c", "d"])], {"t": 2, "u": 2})
    want = [
        (
            "u: planned on 2 shards, and no shard reported what it ran:"
            " its command runs no runner that takes a share"
        ),
        "a: r: reported by a task the plan did not shard",
        "t: r: shard(s) 2 of 2 reported nothing",
    ]
    assert want == got


def test_the_first_shard_missing_is_named() -> None:
    """Shard 1 of 2 is missing: red, naming it."""
    got = shard.union([doc(2, 2, ["a", "b", "c", "d"])], {"t": 2})
    assert got == ["t: r: shard(s) 1 of 2 reported nothing"]


def test_each_missing_shard_is_named() -> None:
    """Shards 2 and 3 of 3 are missing: red, naming both."""
    got = shard.union([doc(1, 3, ["a", "b", "c", "d"])], {"t": 3})
    assert got == ["t: r: shard(s) 2, 3 of 3 reported nothing"]


def test_each_item_repeated_or_foreign_is_named() -> None:
    """Every repeated item, and every item outside the population."""
    got = shard.union(
        [doc(1, 2, ["a", "c", "y"]), doc(2, 2, ["a", "b", "c", "d", "z"])], {"t": 2}
    )
    want = [
        "t: r: ran on more than one shard: a, c",
        "t: r: ran but is not in the population: y, z",
    ]
    assert want == got


def test_a_shard_of_another_count_is_red() -> None:
    """A shard that names itself of 3 in a task planned on 2: red."""
    got = shard.union([doc(1, 3, ["a", "c"]), doc(2, 2, ["b", "d"])], {"t": 2})
    assert got == ["t: r: a shard named itself of 3, not 2"]


@pytest.mark.parametrize(
    ("text", "want"), [("t=2", ("t", 2)), ("ci:x=y=3", ("ci:x=y", 3))]
)
def test_a_count_is_after_the_last_equals_sign(
    text: str, want: tuple[str, int]
) -> None:
    """The task is everything before the last `=`."""
    assert shard.planned(text) == want


@pytest.mark.parametrize("text", ["t", "=2", "t=", "t=x", "t=0"])
def test_a_count_that_is_not_task_equals_shards_is_refused(text: str) -> None:
    """No `=`, no task, no count, or a count below 1: refused by name."""
    with pytest.raises(argparse.ArgumentTypeError) as caught:
        shard.planned(text)
    assert str(caught.value) == f"{text!r} is not <task>=<shards>"


def test_a_malformed_shard_ends_the_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    """ORG_SHARD=0/2: the reader's refusal, by name, status 1."""
    monkeypatch.setenv("ORG_SHARD", "0/2")
    with pytest.raises(findings.RefusedError) as refused:
        shard.read()
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "ORG_SHARD='0/2' is not a shard (k/n, 1 <= k <= n)",
        "",
        1,
    )


@pytest.mark.parametrize(("raw", "want"), [("", None), ("1/1", None), ("2/3", (2, 3))])
def test_the_reader_names_a_shard_other_than_one_of_one(
    raw: str, want: tuple[int, int] | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, empty or 1/1 is no shard; any other share is (k, n)."""
    monkeypatch.setenv("ORG_SHARD", raw)
    assert shard.read() == want


class Reported:
    """A row's environment for `report`: where it writes, and what."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in an empty directory with no report variable set."""
        self.root = tmp_path
        self.monkeypatch = monkeypatch
        for name in (
            "ORG_SHARD",
            "ORG_SHARD_REPORTS",
            "ORG_SHARD_TASK",
            "ORG_SHARD_TIMES",
            "ORG_TEST_TIMES",
        ):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.chdir(tmp_path)

    def set(self, **values: str) -> None:
        """Set each variable the row names."""
        for name, value in values.items():
            self.monkeypatch.setenv(name, value)

    def written(self) -> list[str]:
        """List every file under the row's directory.

        Returns:
            Their paths from the directory, sorted.

        """
        return sorted(
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
            if path.is_file()
        )


@pytest.fixture
def reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Reported:
    """Give each row its own Reported.

    Returns:
        The row's Reported.

    """
    return Reported(tmp_path, monkeypatch)


def test_a_report_is_written_where_the_row_names(reported: Reported) -> None:
    """Below a directory not yet made, named for the task, shard and runner."""
    reported.set(
        ORG_SHARD="1/2", ORG_SHARD_REPORTS="out/deep", ORG_SHARD_TASK="Test:Py"
    )
    shard.report("go test", "./...", ["b", "a"], ["b"])
    name = f"out/deep/Test_Py.1-of-2.go_test.{os.getpid()}.ran.json"
    assert reported.written() == [name]
    assert decoded.load_json((reported.root / name).read_bytes()) == {
        "task": "Test:Py",
        "runner": "go test",
        "scope": "./...",
        "shard": 1,
        "of": 2,
        "population": ["a", "b"],
        "ran": ["b"],
    }


def test_a_report_with_no_task_named_is_still_written(reported: Reported) -> None:
    """No ORG_SHARD_TASK: the task is empty, and the file name keeps a `_`."""
    reported.set(ORG_SHARD="2/2", ORG_SHARD_REPORTS="out")
    shard.report("pytest", "", [], [])
    name = f"out/_.2-of-2.pytest.{os.getpid()}.ran.json"
    assert reported.written() == [name]
    assert decoded.load_json((reported.root / name).read_bytes()) == {
        "task": "",
        "runner": "pytest",
        "scope": "",
        "shard": 2,
        "of": 2,
        "population": [],
        "ran": [],
    }


def test_only_a_shards_report_is_read_as_one(tmp_path: Path) -> None:
    """A runner's own report beside it is not a shard's (#2664)."""
    (tmp_path / "t.1-of-2.pytest.9.ran.json").write_text(json.dumps(doc(1, 2, ["a"])))
    (tmp_path / "t.1-of-2.vitest.9.vitest.json").write_text("{}")
    (tmp_path / "lint-1-of-2.json").write_text("{}")
    assert shard.load(tmp_path) == [doc(1, 2, ["a"])]


def test_a_runners_record_sits_beside_its_report(reported: Reported) -> None:
    """The report's stem, the runner's suffix, the directory made."""
    reported.set(ORG_SHARD="2/3", ORG_SHARD_REPORTS="out/deep", ORG_SHARD_TASK="t:a")
    got = shard.recording("go test", ".go.json")
    want = reported.root / f"out/deep/t_a.2-of-3.go_test.{os.getpid()}.go.json"
    assert got is not None
    assert got.absolute() == want
    assert want.parent.is_dir()


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({"ORG_SHARD": "1/2"}, id="no-directory"),
        pytest.param({"ORG_SHARD": "1/1", "ORG_SHARD_REPORTS": "out"}, id="one-of-one"),
    ],
)
def test_nothing_is_recorded_without_a_directory_and_a_shard(
    values: dict[str, str], reported: Reported
) -> None:
    """No file named, and no directory made."""
    reported.set(**values)
    assert shard.recording("pytest", ".pytest.xml") is None
    assert reported.written() == []


@pytest.mark.parametrize(
    ("named", "shard_of"),
    [(None, "1-of-1"), ("1/1", "1-of-1"), ("2/3", "2-of-3")],
    ids=["unset", "one of one", "a shard"],
)
def test_a_rows_times_are_named_sharded_or_not(
    named: str | None, shard_of: str, reported: Reported
) -> None:
    """The report's stem, in the directory the row names, made (#3466)."""
    reported.set(ORG_TEST_TIMES="out/deep", ORG_SHARD_TASK="t:a")
    if named is not None:
        reported.set(ORG_SHARD=named)
    got = shard.timing("nextest")
    stem = f"t_a.{shard_of}.nextest.{os.getpid()}"
    want = reported.root / f"out/deep/{stem}.times.jsonl"
    assert got is not None
    assert got.absolute() == want
    assert want.parent.is_dir()


@pytest.mark.parametrize("values", [{}, {"ORG_TEST_TIMES": ""}], ids=["unset", "empty"])
def test_a_row_that_keeps_no_times_names_no_file(
    values: dict[str, str], reported: Reported
) -> None:
    """A pull request's, whose times nothing keeps."""
    reported.set(ORG_SHARD="1/2", ORG_SHARD_REPORTS="out", **values)
    assert shard.timing("nextest") is None
    assert reported.written() == []


# The deal (#2664): longest first, to the least-loaded shard.
def test_the_longest_go_to_the_least_loaded() -> None:
    """Each unit to the shard with the least dealt, the longest first."""
    measured = {"a": 9.0, "b": 5.0, "c": 4.0, "d": 3.0, "e": 1.0}
    assert shard.deal(sorted(measured), 3, measured) == [["a"], ["b", "e"], ["c", "d"]]


def test_ties_go_by_name_then_shard_number() -> None:
    """Equal times in name order; equal loads to the lower shard."""
    measured = dict.fromkeys(["d", "b", "c", "a"], 2.0)
    assert shard.deal(["d", "b", "c", "a"], 2, measured) == [["a", "c"], ["b", "d"]]


def test_a_unit_with_no_time_costs_the_mean() -> None:
    """`new` weighs (6 + 2) / 2 = 4: above `b`, so it is dealt second.

    The mean is of the population's times: `gone`, kept but no longer
    there, does not move it.
    """
    measured = {"a": 6.0, "b": 2.0, "gone": 100.0}
    assert shard.deal(["a", "b", "new"], 2, measured) == [["a"], ["b", "new"]]
    assert shard.deal(["a", "new", "b"], 2, measured) == [["a"], ["b", "new"]]


def test_the_mean_weighs_a_unit_between_the_longer_and_the_shorter() -> None:
    """`x` and `y` weigh 4: dealt after `a`, before `b`.

    A cost below `b`'s would leave `a` alone on its shard, one above
    `a`'s would deal `x` and `y` to a shard each.
    """
    measured = {"a": 6.0, "b": 2.0}
    assert shard.deal(["a", "b", "x", "y"], 2, measured) == [["a", "b"], ["x", "y"]]


def test_no_times_is_a_count_deal() -> None:
    """Every unit costs 1: dealt in name order, round the shards."""
    assert shard.deal(["e", "d", "c", "b", "a"], 3, {}) == [
        ["a", "d"],
        ["b", "e"],
        ["c"],
    ]


def test_more_shards_than_units() -> None:
    """A shard dealt nothing is empty, never an error."""
    assert shard.deal(["a"], 2, {}) == [["a"], []]


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_every_shards_deal_is_one_partition(n: int) -> None:
    """Each shard's own deal of the same times: the union is the population."""
    units = [f"u{i:02}" for i in range(23)]
    measured = {u: float(i % 7) for i, u in enumerate(units) if i % 3}
    hands = [shard.deal(units, n, measured)[k] for k in range(n)]
    dealt = [u for hand in hands for u in hand]
    assert sorted(dealt) == units
    assert len(dealt) == len(set(dealt))
    assert hands == shard.deal(list(reversed(units)), n, measured)


@pytest.mark.parametrize(
    "building",
    [["lint:msrv", "lint:pg", "lint:rust"], ["lint:go", "lint:go-tidy", "lint:go-x"]],
    ids=["a lint of the rust environment", "a lint of the go environment"],
)
def test_a_lint_that_builds_keeps_its_shard_when_the_times_change(
    building: list[str],
) -> None:
    """Seated units go one to a shard in turn, by name, whatever they took (#3465)."""
    first, second, third = building
    timed = [
        {first: 1.0, second: 2.0, third: 9.0, "lint:a": 5.0},
        {first: 9.0, second: 1.0, third: 2.0, "lint:a": 5.0},
        {},
    ]
    for measured in timed:
        hands = shard.deal(["lint:a", "lint:b", *building], 2, measured, building)
        kept = [[u for u in hand if u in building] for hand in hands]
        assert kept == [[first, third], [second]]


def test_the_rest_are_dealt_over_what_the_seated_left() -> None:
    """Shard 1 holds 2 + 3 = 5 and shard 2 holds 4, so `x` goes to shard 2.

    Then `y` finds 5 against 6, and goes to shard 1.
    """
    measured = {"r1": 2.0, "r2": 4.0, "r3": 3.0, "x": 2.0, "y": 1.0}
    assert shard.deal(sorted(measured), 2, measured, {"r1", "r2", "r3"}) == [
        ["r1", "r3", "y"],
        ["r2", "x"],
    ]


def test_a_row_deals_its_tasks_stored_times(reported: Reported, tmp_path: Path) -> None:
    """ORG_SHARD_TASK's table of the file ORG_SHARD_TIMES names."""
    times = tmp_path / "shard-times.json"
    kept: dict[str, dict[str, float]] = {"t:a": {"x": 5, "y": 1.5}, "t:b": {"z": 9.0}}
    times.write_text(json.dumps(kept))
    reported.set(ORG_SHARD_TIMES=str(times), ORG_SHARD_TASK="t:a")
    assert shard.times("t:a") == {"x": 5.0, "y": 1.5}
    assert shard.times("t:c") == {}
    assert shard.dealt(["w", "x", "y"], 1, 2) == ["x"]
    assert shard.dealt(["w", "x", "y"], 2, 2) == ["w", "y"]


def test_a_row_with_no_task_deals_the_times_kept_for_none(
    reported: Reported, tmp_path: Path
) -> None:
    """No ORG_SHARD_TASK: the empty task's table, as its report names it."""
    times = tmp_path / "shard-times.json"
    times.write_text(json.dumps({"": {"x": 5.0, "y": 1.5}}))
    reported.set(ORG_SHARD_TIMES=str(times))
    assert shard.dealt(["w", "x", "y"], 1, 2) == ["x"]
    assert shard.dealt(["w", "x", "y"], 2, 2) == ["w", "y"]


def test_no_unit_to_deal_is_refused(reported: Reported) -> None:
    """A listing that named nothing is no suite with nothing in it (#3074)."""
    reported.set(ORG_SHARD_TASK="t")
    with pytest.raises(findings.RefusedError) as caught:
        shard.dealt([], 1, 2)
    assert str(caught.value) == "the runner listed no unit to deal over 2 shards"


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({}, id="unset"),
        pytest.param({"ORG_SHARD_TIMES": ""}, id="empty"),
        pytest.param({"ORG_SHARD_TIMES": "none.json"}, id="no-file"),
    ],
)
def test_no_stored_times_is_no_time(values: dict[str, str], reported: Reported) -> None:
    """The default branch kept none yet: every unit costs alike."""
    reported.set(**values)
    assert shard.times("t") == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param("[]", "{path} is not an object", id="document"),
        pytest.param('{"t": 1}', "{path}: t is not an object", id="task"),
        pytest.param('{"t": {"u": "1"}}', "{path}: t: u is not a number", id="time"),
        pytest.param('{"t": {"u": true}}', "{path}: t: u is not a number", id="bool"),
    ],
)
def test_stored_times_off_their_shape_are_refused_by_name(
    text: str, message: str, tmp_path: Path
) -> None:
    """Each level of `{task: {unit: seconds}}`, read by name."""
    path = tmp_path / "shard-times.json"
    path.write_text(text)
    with pytest.raises(decoded.UndecodableError) as caught:
        shard.stored(path)
    assert str(caught.value) == message.format(path=path)


def test_stored_times_that_do_not_decode_carry_their_file(tmp_path: Path) -> None:
    """A times file that is not JSON is named by its path (#3116)."""
    path = tmp_path / "shard-times.json"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        shard.stored(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


def test_a_report_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """A shard's report that is not JSON is named by its path (#3116)."""
    path = tmp_path / f"x{shard.RAN}"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        shard.load(tmp_path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({"ORG_SHARD": "1/2"}, id="no-directory"),
        pytest.param({"ORG_SHARD": "1/2", "ORG_SHARD_REPORTS": ""}, id="empty"),
        pytest.param({"ORG_SHARD_REPORTS": "out"}, id="not-sharded"),
        pytest.param({"ORG_SHARD": "1/1", "ORG_SHARD_REPORTS": "out"}, id="one-of-one"),
    ],
)
def test_no_report_without_a_directory_and_a_shard(
    values: dict[str, str], reported: Reported
) -> None:
    """A laptop's run, or one not sharded, writes nothing anywhere."""
    reported.set(**values)
    shard.report("pytest", "", ["a"], ["a"])
    assert reported.written() == []


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        (
            ["union", ".", "t=0"],
            (
                "belt shard union: error: argument TASK=SHARDS: 't=0' is not"
                " <task>=<shards>"
            ),
        ),
        (
            ["union"],
            (
                "belt shard union: error: the following arguments are required:"
                " REPORTS_DIR"
            ),
        ),
        ([], "belt shard: error: the following arguments are required: mode"),
        (
            ["name"],
            "belt shard name: error: the following arguments are required: VARIABLE",
        ),
    ],
)
def test_a_malformed_command_line_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A count that is no positive number, or no directory: argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        shard.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt shard"), err
    assert err.splitlines()[-1] == error


SUITE = {f"test_{name}.py": "def test_it():\n    pass\n" for name in "abcde"}
# The suite's pytest run, as the task hands it to `measured`.
PYTEST_RUN = ["pytest", "-q", "-p", "no:cacheprovider", "suite"]


class Guarded:
    """A pytest run takes a share, run for real at 1/2 and 2/2."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant five test files and a reports directory."""
        self.make_env = env
        self.root = tmp_path
        (self.root / "suite").mkdir()
        for name, body in SUITE.items():
            (self.root / "suite" / name).write_text(body)
        self.reports = self.root / "reports"

    def enter(self, monkeypatch: pytest.MonkeyPatch, spec: str) -> None:
        """Hand the suite's pytest run the shard `spec`, in the planted tree."""
        for name, value in {
            "ORG_SHARD": spec,
            "ORG_SHARD_TASK": "test:py",
            "ORG_SHARD_REPORTS": str(self.reports),
        }.items():
            monkeypatch.setenv(name, value)
        # The environment this suite runs in stands in for the belt's (#2498).
        monkeypatch.setattr(pytest_env, "python", lambda: sys.executable)
        monkeypatch.chdir(self.root)

    def share(self, k: int, n: int) -> subprocess.CompletedProcess[str]:
        """Run the share the runner is handed, as `measured` does.

        Returns:
            The share's run.

        """
        handed = shard_runner.share(PYTEST_RUN, k, n)
        return subprocess.run(
            shard_runner.pytest_command(handed.command),
            cwd=self.root,
            env=self.make_env(),
            capture_output=True,
            text=True,
        )


@pytest.fixture
def guarded(tmp_path: Path, env: support.Env) -> Guarded:
    """Give each row its own Guarded.

    Returns:
        The row's Guarded.

    """
    return Guarded(tmp_path, env=env)


def test_two_shards_run_the_whole_suite_once(
    guarded: Guarded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1/2 and 2/2 between them run every file, none twice."""
    for k in (1, 2):
        guarded.enter(monkeypatch, f"{k}/2")
        done = guarded.share(k, 2)
        assert done.returncode == 0, done.stderr
    reports = shard.load(guarded.reports)
    # Two shards ran, each writing its report.
    assert len(reports) == 2
    ran = sorted(
        decoded.as_str(r, "ran")
        for d in reports
        for r in decoded.as_array(d["ran"], "ran")
    )
    want = [f"suite/test_{n}.py" for n in "abcde"]
    assert want == ran
    assert shard.union(reports, {"test:py": 2}) == []


def test_one_shard_alone_is_red(
    guarded: Guarded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only 1/2 ran: the union names shard 2 and every file it held."""
    guarded.enter(monkeypatch, "1/2")
    assert guarded.share(1, 2).returncode == 0
    got = shard.union(shard.load(guarded.reports), {"test:py": 2})
    assert len(got) == 2, got
    assert "shard(s) 2 of 2 reported nothing" in got[0]
    assert "ran on no shard: " in got[1]
