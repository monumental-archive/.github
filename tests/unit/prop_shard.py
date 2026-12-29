"""belt/shard.py's names and its union, over plans and reports nobody wrote.

The properties beside `test_shard.py`'s fixed rows (#3663):

- Invariance (V): whatever units a task has and however many shards, the
  reports every shard writes of its deal are one whole union.
- Judgment (J): the union is whole exactly where every planned task's
  shards are its population, each unit on one of them; anything a report
  says otherwise is a line that names the task.
- Refusal (R): a shard's name, a report and a `<task>=<shards>` argument
  are each read or refused, whatever they hold, and end no other way.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import argparse
import contextlib
import io
import json
import re
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, shard
from tests.support import shared as support
from tests.support.prop_json import JSON

# What an environment variable can hold.
VARIABLE = st.text(
    st.characters(exclude_characters="\0", exclude_categories=["Cs"]), max_size=8
)
# More digits than Python reads as a number.
LONG = "1" * 4301
PART = st.integers(0, 12).map(str) | st.just(LONG)
SHARD = st.builds("{}/{}".format, PART, PART)
UNIT = st.text(max_size=6)


def name_of(text: str) -> tuple[int, int] | None:
    """Read a shard's name as its form says it, spaces around it aside.

    Returns:
        (k, n), or None where it is no `k/n` with 1 <= k <= n.

    """
    parts = text.strip().split("/")
    if len(parts) != 2 or LONG in parts:
        return None
    if not all(re.fullmatch(r"[1-9][0-9]*", part) for part in parts):
        return None
    k, n = map(int, parts)
    return (k, n) if k <= n else None


# R: the name a variable holds.
@given(st.sampled_from(["ORG_SHARD", "MUTANTS_SHARD"]), VARIABLE | SHARD)
@example("ORG_SHARD", " 2/3 ")
@example("ORG_SHARD", "²/3")
@example("ORG_SHARD", f"1/{LONG}")
def test_a_name_is_printed_or_refused(variable: str, text: str) -> None:
    """`k n` for a shard, `1 1` for none, else a usage error naming it."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stdout(out):
        patched.setenv(variable, text)
        named = (1, 1) if not text.strip() else name_of(text)
        if named is None:
            with pytest.raises(findings.RefusedError) as refused:
                shard.main(["name", variable])
            assert refused.value.status == support.USAGE
            assert str(refused.value).startswith(f"{variable}={text!r} is not a shard")
            assert not out.getvalue()
            return
        assert shard.main(["name", variable]) == 0
    assert out.getvalue() == "{} {}\n".format(*named)


# R: one argument of `union`.
@given(st.text(max_size=8) | st.builds("{}={}".format, UNIT, PART))
@example("a=b=2")
@example("a=²")
@example(f"a={LONG}")
def test_a_count_is_read_or_refused(text: str) -> None:
    """The last `=` splits it: a task, and a whole number from 1."""
    task, _, shards = text.rpartition("=")
    if task and shards.isdecimal() and shards != LONG and int(shards) > 0:
        assert shard.planned(text) == (task, int(shards))
        return
    with pytest.raises(argparse.ArgumentTypeError):
        shard.planned(text)


# V: what the shards themselves write.
@given(
    st.lists(UNIT, unique=True, min_size=1, max_size=8),
    st.integers(1, 5),
    st.none() | st.dictionaries(UNIT, st.floats(0, 1e6), max_size=4),
)
def test_every_shards_own_reports_are_whole(
    units: list[str], n: int, times: dict[str, float] | None
) -> None:
    """Each shard deals and reports for itself; `union` reads them whole."""
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as env:
        reports = Path(scratch, "reports")
        kept = Path(scratch, "times.json")
        # The default branch may have kept none yet.
        if times is not None:
            kept.write_text(json.dumps({"test:a": times}))
        env.setenv(shard.REPORTS, str(reports))
        env.setenv(shard.TASK, "test:a")
        env.setenv(shard.TIMES, str(kept))
        for k in range(1, n + 1):
            env.setenv(shard.VARIABLE, f"{k}/{n}")
            shard.report("pytest", "tests", units, shard.dealt(units, k, n))
        with contextlib.redirect_stdout(out):
            assert shard.main(["union", str(reports), f"test:a={n}"]) == 0
    sharded = "test:a" if n > 1 else "none sharded"
    assert out.getvalue().endswith(f"is its whole population: {sharded}\n")


TASKS = st.sampled_from(["a", "b"])
ITEMS = ["p", "q", "r"]
type Report = dict[str, object]


def report(
    task: str, runner: str, scope: str, shard_of: tuple[int, int], held: list[list[str]]
) -> Report:
    """Write a report as a shard does.

    Returns:
        Its document.

    """
    k, n = shard_of
    population, ran = held
    names = {"task": task, "runner": runner, "scope": scope}
    return {**names, "shard": k, "of": n, "population": population, "ran": ran}


POPULATION = st.sampled_from([["p", "q"], ITEMS])
RAN = st.lists(st.sampled_from([*ITEMS, "z"]), max_size=3)
REPORT = st.builds(
    report,
    TASKS,
    st.sampled_from(["pytest", "vitest"]),
    st.sampled_from(["", "s"]),
    st.sampled_from([(1, 1), (1, 2), (2, 2)]),
    st.tuples(POPULATION, RAN).map(list),
)


def whole(reports: list[Report], planned: dict[str, int]) -> bool:
    """Judge the reports by the module's own rule, on its words.

    Returns:
        True where every planned task's shards are its whole population.

    """
    groups: dict[tuple[object, object, object], list[Report]] = {}
    for doc in reports:
        key = (doc["task"], doc["runner"], doc["scope"])
        groups.setdefault(key, []).append(doc)
    reported = {key[0] for key in groups}
    if any(n > 1 and task not in reported for task, n in planned.items()):
        return False
    for (task, _, _), docs in groups.items():
        n = planned.get(str(task))
        ran = Counter(
            str(item) for doc in docs for item in decoded.as_array(doc["ran"], "ran")
        )
        populations = [doc["population"] for doc in docs]
        if (
            n is None
            or {doc["of"] for doc in docs} != {n}
            or not set(range(1, n + 1)) <= {doc["shard"] for doc in docs}
            or any(each != populations[0] for each in populations)
            or ran != Counter(decoded.as_array(populations[0], "population"))
        ):
            return False
    return True


# J: green where the rule holds, and nowhere else.
@given(
    st.lists(REPORT, max_size=4),
    st.dictionaries(TASKS, st.integers(1, 2), max_size=2),
)
@example(
    [
        report("a", "pytest", "", (1, 2), [ITEMS, ["p", "q"]]),
        report("a", "pytest", "", (2, 2), [ITEMS, ["r"]]),
    ],
    {"a": 2, "b": 1},
)
@example(
    [
        report("a", "pytest", "", (1, 2), [ITEMS, ["p", "q"]]),
        report("a", "pytest", "", (2, 2), [ITEMS, ["q", "r"]]),
    ],
    {"a": 2},
)
@example([report("a", "pytest", "s", (1, 1), [ITEMS, [*ITEMS, "z"]])], {"a": 1})
def test_a_union_is_whole_exactly_where_its_rule_holds(
    reports: list[Report], planned: dict[str, int]
) -> None:
    """No line where it holds; else lines, each beginning with its task."""
    red = shard.union(reports, planned)
    assert (red == []) is whole(reports, planned)
    named = {*planned, *(str(doc["task"]) for doc in reports)}
    assert all(line.partition(":")[0] in named for line in red)


# R: a report another program wrote.
FIELDS = ("task", "runner", "scope", "shard", "of", "population", "ran")
GOOD = report("a", "pytest", "", (1, 1), [["p"], ["p"]])


@given(
    st.one_of(
        JSON,
        st.sampled_from(FIELDS).flatmap(
            lambda field: JSON.map(lambda value: {**GOOD, field: value})
        ),
    )
)
@example(GOOD)
def test_a_report_is_judged_or_refused(document: object) -> None:
    """A document of any shape: green, defects or the decoder's refusal."""
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch, f"x{shard.RAN}").write_text(json.dumps(document))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                shard.hold(Path(scratch), {"a": 1})
        except decoded.UndecodableError:
            assert document != GOOD
        except ExceptionGroup as group:
            assert document != GOOD
            kinds = {type(each) for each in group.exceptions}
            assert kinds == {findings.RefusedError}
