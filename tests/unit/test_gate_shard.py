"""The gate's plan: the repository's split, its counts, the lint deal.

belt/gate_shard.py lays out the gate's rows from the repository's own
tasks (#2160), its counts in GATE_SHARDS (#3245) and its platforms in
shards.toml (#2932), and deals the `lint:*` tasks across the lint shards
by the times the default branch kept (#2664). These rows hold the plan
to the split (one row per task, a count per task, today's matrix where
nothing is split), every refusal of the variable to its message (the
file's are tests/unit/test_gate_table.py's), and the lint deal to the
stored times (the deal itself is belt/shard.py's, held in
tests/unit/test_shard.py). The rows that read
the canon's own tree are tests/repo/test_gate_shard.py's.
"""

import hashlib
import json
import os
import re
import subprocess
from functools import partial
from typing import TYPE_CHECKING

import pytest

from belt import (
    coverage_measure,
    coverage_run,
    decoded,
    findings,
    gate_shard,
    gate_table,
    launcher,
    mise_config,
    shard,
    shard_times,
)
from belt.tracked import tracked
from belt.tree import ROOT
from tests.support.gate_shard import legs
from tests.support.workflow_command import Runner, read_back

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from belt.mise_tasks import Task
    from tests.support import shared as support
    from tests.support import standins

# Every command here writes to the files its runner names.
pytestmark = pytest.mark.usefixtures("runner")


X64, ARM = "linux-x64", "linux-arm64"
# Planted labels, never the delivered table's (#2940).
IMAGES = {X64: "an-x64-image", ARM: "an-arm-image"}
COSTS = gate_shard.Costs(
    platforms=[X64],
    images=IMAGES,
    lint_shards=4,
    ceiling=128,
    languages={
        "mutants": {"rust": 4, "go": 4, "python": 48, "typescript": 1},
        "deep-tests": {"python": 8, "typescript": 1},
    },
)


# A `test` that is three suites, each a task of its own (#2160): one runs
# one pytest and one vitest through `measured`, one cargo test.
THREE = """
[tasks.test]
depends = ["test:py", "test:ts", { task = "test:rs", optional = true }]

[tasks."test:py"]
run = "python3 -I . measured pytest tests"

[tasks."test:ts"]
run = "python3 -I . measured pnpm exec vitest run"

[tasks."test:rs"]
run = "python3 -I . measured cargo test --workspace"
"""


LINT_ROWS: list[tuple[object, ...]] = [("lint", "ci:lint", i, 4) for i in range(1, 5)]
PROPERTIES_ROW: tuple[object, ...] = ("properties", "ci:properties", 1, 1)


# A lockfile that carries fast-check, in pnpm's shape.
FAST_CHECK = "packages:\n\n  fast-check@4.9.0:\n    x\n"


def own_tasks(files: list[str], root: Path) -> dict[str, Task]:
    """Read the tasks a planted tree defines itself, the belt's left out.

    Returns:
        Each task by name.

    """
    belt = mise_config.belt_tasks()
    table = mise_config.task_table(files, root)
    return {name: task for name, task in table.items() if task != belt.get(name)}


class Planted:
    """A tracked tree the row stands in, and the counts its plan is handed.

    The plan reads the configs from the tree it is given, and asks each
    property task's command in the working directory (#2885).
    """

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Track the empty tree; `plant` and `hold` add to it."""
        self.tree = tree
        self.track = track
        self.counts = ""
        # The lock the plan holds each named platform to (#2932).
        (tree / "mise.lock").touch()
        track(tree)

    def hold(self, files: dict[str, str]) -> None:
        """Write and track files a command's first step reads."""
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.track(self.tree)

    def plant(
        self, config: str, counts: str = "", file: str | None = None
    ) -> list[str]:
        """Plant `mise.toml` and, given, GATE_SHARDS' text and shards.toml.

        Returns:
            The tracked files.

        """
        (self.tree / "mise.toml").write_text(config)
        self.counts = counts
        if file is None:
            return ["mise.toml"]
        (self.tree / gate_table.FILE).write_text(file)
        return ["mise.toml", gate_table.FILE]

    def plan(self, files: list[str]) -> list[dict[str, object]]:
        """Plan the tree's tracked files on the counts planted.

        Returns:
            The plan's rows.

        """
        return gate_shard.plan(COSTS, self.counts, files)

    def red(
        self,
        config: str,
        counts: str = "",
        file: str | None = None,
    ) -> list[str]:
        """Plan a planted tree that must be refused.

        Returns:
            The plan's refusals, one line each, the subject before its words.

        """
        files = self.plant(config, counts, file)
        try:
            self.plan(files)
        except findings.RefusedError as refused:
            return [f"{refused.subject}: {refused}"]
        except ExceptionGroup as group:
            return [str(refusal) for refusal in group.exceptions]
        pytest.fail("the plan was not refused")


@pytest.fixture
def planted_state(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Planted:
    """Give each row its own Planted, the working directory.

    Returns:
        The row's Planted.

    """
    monkeypatch.chdir(tmp_path)
    return Planted(tmp_path, track)


class Plan(Planted):
    """The matrix: the repository's tasks, sharded by its own counts (#2160)."""

    def properties(self, files: list[str]) -> list[tuple[object, ...]]:
        """Plan the planted tree and keep its properties rows.

        Returns:
            The properties leg's (leg, task, shard, of).

        """
        rows = legs(self.plan(files))
        return [r for r in rows if r[0] == "properties"]


@pytest.fixture
def plan_state(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Plan:
    """Give each row its own Plan, the working directory.

    Returns:
        The row's Plan.

    """
    monkeypatch.chdir(tmp_path)
    return Plan(tmp_path, track)


def test_one_run_line_is_todays_matrix(plan_state: Plan) -> None:
    """One `test` run line, no count: lint shards, ci:test, ci:properties."""
    files = plan_state.plant('[tasks.test]\nrun = "echo t"\n')
    want = [*LINT_ROWS, ("test", "ci:test", 1, 1), PROPERTIES_ROW]
    assert want == legs(plan_state.plan(files))


def test_no_test_task_is_todays_matrix(plan_state: Plan) -> None:
    """No `test` at all: ci:test, whose `test` is optional, as today."""
    want = [*LINT_ROWS, ("test", "ci:test", 1, 1), PROPERTIES_ROW]
    assert want == legs(plan_state.plan([]))


def test_three_tasks_plan_three_rows(plan_state: Plan) -> None:
    """`test` depends on three tasks: one row each, by name."""
    files = plan_state.plant(THREE)
    want = [
        *LINT_ROWS,
        ("test", "test:py", 1, 1),
        ("test", "test:rs", 1, 1),
        ("test", "test:ts", 1, 1),
        PROPERTIES_ROW,
    ]
    assert want == legs(plan_state.plan(files))


def test_a_count_of_four_plans_six(plan_state: Plan) -> None:
    """The variable shards one of the three on four runners: six test rows."""
    files = plan_state.plant(THREE, '[test]\n"test:py" = 4\n')
    rows = [r for r in legs(plan_state.plan(files)) if r[0] == "test"]
    assert [
        *(("test", "test:py", k, 4) for k in range(1, 5)),
        ("test", "test:rs", 1, 1),
        ("test", "test:ts", 1, 1),
    ] == rows


def test_tests_own_run_is_a_row_too(plan_state: Plan) -> None:
    """A `test` with a run line and depends: its run is a row of its own."""
    config = THREE.replace(
        'depends = ["test:py"', 'run = "echo own"\ndepends = ["test:py"'
    )
    rows = legs(plan_state.plan(plan_state.plant(config)))
    assert ("test", "test", 1, 1) in rows
    # THREE's test rows with the own run added: its run, test:py,
    # test:rs and test:ts.
    assert sum(r[0] == "test" for r in rows) == 4


def test_the_variable_sets_each_count(plan_state: Plan) -> None:
    """A lint count, a test and a properties task's, and each language's (#3245)."""
    counts = (
        'lint = 2\n[test]\n"test:py" = 3\n[properties]\n"test:python-properties" = 2\n'
        "[mutants]\npython = 12\n[deep-tests]\ntypescript = 5\n"
    )
    files = plan_state.plant(THREE, counts)
    plan_state.hold({"tests/prop_codec.py": ""})
    assert legs(plan_state.plan(files)) == [
        *(("lint", "ci:lint", k, 2) for k in (1, 2)),
        *(("test", "test:py", k, 3) for k in (1, 2, 3)),
        ("test", "test:rs", 1, 1),
        ("test", "test:ts", 1, 1),
        *(("properties", "test:python-properties", k, 2) for k in (1, 2)),
    ]
    assert gate_shard.plan_languages("mutants", COSTS, counts) == {
        **COSTS.languages["mutants"],
        "python": 12,
    }
    assert gate_shard.plan_languages("deep-tests", COSTS, counts) == {
        **COSTS.languages["deep-tests"],
        "typescript": 5,
    }


def test_properties_no_population_is_one_row(plan_state: Plan) -> None:
    """No property file tracked: no task applies, today's ci:properties."""
    assert plan_state.properties(plan_state.plant(THREE)) == [PROPERTIES_ROW]


def test_one_languages_properties_is_todays_matrix(plan_state: Plan) -> None:
    """Only Python properties: one applies, one row, today's ci:properties.

    The TypeScript task's population is not tracked, so it plans no row.
    """
    files = plan_state.plant(THREE)
    plan_state.hold({
        "pnpm-lock.yaml": FAST_CHECK,
        "pkg/prop_codec.py": "",
        "vendor/x/a.prop.test.ts": "",
    })
    assert plan_state.properties(files) == [PROPERTIES_ROW]
    whole = legs(plan_state.plan(files))
    assert [*LINT_ROWS, PROPERTIES_ROW] == [r for r in whole if r[0] != "test"]


def test_both_languages_properties_plan_two_rows(plan_state: Plan) -> None:
    """Python and TypeScript properties tracked: a row each."""
    files = plan_state.plant(THREE)
    plan_state.hold({
        "pnpm-lock.yaml": FAST_CHECK,
        "prop_codec.py": "",
        "web/codec.prop.test.mts": "",
    })
    assert plan_state.properties(files) == [
        ("properties", "test:python-properties", 1, 1),
        ("properties", "test:typescript-properties", 1, 1),
    ]


def test_a_named_properties_task_is_sharded(plan_state: Plan) -> None:
    """A count on an applying properties task shards it; the other has no row."""
    files = plan_state.plant(THREE, '[properties]\n"test:python-properties" = 2\n')
    plan_state.hold({"tests/prop_codec.py": ""})
    assert plan_state.properties(files) == [
        ("properties", "test:python-properties", 1, 2),
        ("properties", "test:python-properties", 2, 2),
    ]


def test_an_untracked_config_is_not_read(plan_state: Plan) -> None:
    """Only a tracked config plans: the gate reads tracked files only."""
    plan_state.plant(THREE, file=BOTH)
    want = [*LINT_ROWS, ("test", "ci:test", 1, 1), PROPERTIES_ROW]
    assert want == legs(plan_state.plan([]))


@pytest.mark.parametrize(
    ("row", "want"),
    [
        (("lint", "ci:lint", 2, 4), "lint 2/4"),
        (("test", "ci:test", 1, 1), "test"),
        (("test", "test", 1, 1), "test"),
        (("test", "test", 3, 8), "test 3/8"),
        (("test", "test:unit", 1, 1), "test:unit"),
        (("test", "test:unit", 3, 4), "test:unit 3/4"),
        (("lint", "lint-platform:rust", 1, 1), "lint-platform:rust"),
        (("properties", "test", 1, 1), "properties test"),
    ],
)
def test_a_row_is_named_for_its_job(row: tuple[str, str, int, int], want: str) -> None:
    """Its task where that says more, else its leg; its shard where sharded.

    A task that begins with its leg's name says its leg once (#2407).
    """
    leg, task, at, of = row
    cell = {"leg": leg, "task": task, "shard": at, "of": of, "job": "legs"}
    assert gate_shard.label({**cell, "platform": X64}, X64) == want
    assert gate_shard.label({**cell, "platform": ARM}, X64) == f"{want} on {ARM}"


def test_a_row_names_its_build_caches(plan_state: Plan) -> None:
    """The leg; its task where split; its shard where it has several (#3158)."""
    whole = plan_state.plan([])
    assert [r["slot"] for r in whole] == [
        *("lint-1", "lint-2", "lint-3", "lint-4"),
        "test",
        "properties",
    ]
    files = plan_state.plant(THREE, 'lint = 1\n[test]\n"test:py" = 2\n')
    split = plan_state.plan(files)
    assert [r["slot"] for r in split] == [
        "lint",
        "test-test:py-1",
        "test-test:py-2",
        "test-test:rs-1",
        "test-test:ts-1",
        "properties",
    ]


def packed_rows(rows: list[dict[str, object]]) -> list[tuple[object, ...]]:
    """Keep the rows that build a packed task or run it (#3384).

    Returns:
        Each one's job, label and archive, and whether it is a first row.

    """
    return [
        (r["job"], r["label"], r["archive"], r["first"])
        for r in rows
        if r["job"] != "legs"
    ]


def test_a_split_nextest_task_plans_a_build_row_a_platform(plan_state: Plan) -> None:
    """One build on each platform, and that platform's shards name it (#3384).

    The build is its leg's first row where its task is, and never a shard.
    """
    config = '[tasks.test]\nrun = "measured cargo nextest run"\n'
    files = plan_state.plant(config, "[test]\ntest = 2\n", BOTH)
    plan_state.hold(CRATE)
    rows = plan_state.plan(files)
    assert packed_rows(rows) == [
        ("builds", "test build", f"test-build-{X64}", True),
        ("shards", "test 1/2", f"test-build-{X64}", False),
        ("shards", "test 2/2", f"test-build-{X64}", False),
        ("builds", f"test build on {ARM}", f"test-build-{ARM}", True),
        ("shards", f"test 1/2 on {ARM}", f"test-build-{ARM}", False),
        ("shards", f"test 2/2 on {ARM}", f"test-build-{ARM}", False),
    ]
    # One cache of the build on each platform, which each of its shards names.
    assert [r["slot"] for r in rows if r["leg"] == "test"] == ["test-build"] * 6
    assert not [r for r in rows if r["leg"] == "test" and r["job"] == "legs"]


# Three test tasks, each a file, and the line that packs one (#4014).
MARK = "# gate: platform-build\n"
SUITE = '[tasks.test]\ndepends = ["test:a", "test:b", "test:c"]\n'
TASKS = ("test:a", "test:b", "test:c")


def task_files(*marked: str) -> dict[str, str]:
    """Write TASKS as files of a repository's own, these of them marked.

    Returns:
        Each file's text, by its path.

    """
    return {
        f"mise-tasks/{name.replace(':', '/')}": (
            f"#!/usr/bin/env bash\n{MARK if name in marked else ''}x\n"
        )
        for name in TASKS
    }


def test_marked_tasks_on_one_runner_each_share_their_platforms_build(
    plan_state: Plan,
) -> None:
    """Three on two platforms: one build row each, every task a shard of it (#4014)."""
    config = [*plan_state.plant(SUITE, file=BOTH), *task_files()]
    plan_state.hold({**CRATE, **task_files(*TASKS)})
    rows = [r for r in plan_state.plan(config) if r["leg"] == "test"]
    assert [
        (r["job"], r["task"], r["shard"], r["of"], r["slot"], r["archive"])
        for r in rows
    ] == [
        (job, task, 1, 1, "test-build", f"test-build-{at}")
        for at in (X64, ARM)
        for job, task in (("builds", "test:a"), *(("shards", t) for t in TASKS))
    ]
    assert [r["label"] for r in rows[:4]] == ["test build", *TASKS]
    assert [r["label"] for r in rows if r["first"]] == [
        "test build",
        f"test build on {ARM}",
    ]
    plan_state.hold(task_files())
    plain = [r for r in plan_state.plan(config) if r["leg"] == "test"]
    assert [(r["job"], r["task"], r["platform"], r["slot"]) for r in plain] == [
        ("legs", task, at, f"test-{task}-1") for at in (X64, ARM) for task in TASKS
    ]


def test_a_marked_task_shares_the_build_of_a_split_one(plan_state: Plan) -> None:
    """One build on the platform for both, made by the first of them (#4014).

    The task before them compiles its own, and is the leg's first row.
    """
    files = [*plan_state.plant(SUITE, '[test]\n"test:b" = 2\n'), *task_files()]
    plan_state.hold({**CRATE, **task_files("test:c")})
    rows = [r for r in plan_state.plan(files) if r["leg"] == "test"]
    assert [(r["job"], r["label"], r["task"], r["slot"]) for r in rows] == [
        ("legs", "test:a", "test:a", "test-test:a-1"),
        ("builds", "test build", "test:b", "test-build"),
        ("shards", "test:b 1/2", "test:b", "test-build"),
        ("shards", "test:b 2/2", "test:b", "test-build"),
        ("shards", "test:c", "test:c", "test-build"),
    ]
    assert [r["first"] for r in rows] == [True, False, False, False, False]


def test_a_marked_task_needs_no_count_and_no_crate_at_the_root(
    plan_state: Plan,
) -> None:
    """Its line alone packs it: what it runs is asked where its build is."""
    files = [*plan_state.plant(SUITE), *task_files()]
    plan_state.hold(task_files("test:b"))
    assert packed_rows(plan_state.plan(files)) == [
        ("builds", "test build", f"test-build-{X64}", False),
        ("shards", "test:b", f"test-build-{X64}", False),
    ]


def test_a_marked_task_that_is_the_whole_leg_is_ci_test(plan_state: Plan) -> None:
    """One row in all: there is no other to share a build with."""
    files = [*plan_state.plant(""), "mise-tasks/test"]
    plan_state.hold({**CRATE, "mise-tasks/test": f"#!/usr/bin/env bash\n{MARK}"})
    rows = plan_state.plan(files)
    assert packed_rows(rows) == []
    assert [r["task"] for r in rows if r["leg"] == "test"] == ["ci:test"]


def test_a_packed_test_task_is_not_packed_in_the_properties_leg(
    plan_state: Plan,
) -> None:
    """A property task `test` depends on too, split in both legs (#4014)."""
    name = "test:python-properties"
    config = f'[tasks.test]\ndepends = ["{name}"]\n'
    counts = f'[test]\n"{name}" = 2\n[properties]\n"{name}" = 2\n'
    files = plan_state.plant(config, counts)
    plan_state.hold({**CRATE, "tests/prop_codec.py": ""})
    rows = [r for r in plan_state.plan(files) if r["task"] == name]
    assert [(r["leg"], r["job"], r["slot"]) for r in rows] == [
        ("test", "builds", "test-build"),
        *[("test", "shards", "test-build")] * 2,
        ("properties", "legs", f"properties-{name}-1"),
        ("properties", "legs", f"properties-{name}-2"),
    ]


def test_an_unsplit_one_plans_none(plan_state: Plan) -> None:
    """Three tasks on one runner each, a properties count, a crate: no build row."""
    files = plan_state.plant(THREE, '[properties]\n"test:python-properties" = 2\n')
    plan_state.hold({**CRATE, "tests/prop_codec.py": ""})
    assert packed_rows(plan_state.plan(files)) == []


def test_a_split_task_in_a_tree_with_no_crate_plans_no_build(plan_state: Plan) -> None:
    """There is no Rust to build: its shards are the gate job's, as before."""
    files = plan_state.plant(THREE, '[test]\n"test:py" = 2\n')
    assert packed_rows(plan_state.plan(files)) == []


def test_the_plan_marks_each_legs_first_row(plan_state: Plan) -> None:
    """One a leg, on each platform: `run` never plans to find it (#3245)."""
    files = plan_state.plant(THREE, '[test]\n"test:py" = 2\n', BOTH)
    assert [r["label"] for r in plan_state.plan(files) if r["first"] is True] == [
        "lint 1/4",
        "test:py 1/2",
        f"test:py 1/2 on {ARM}",
        "properties",
    ]
    assert {r["first"] for r in plan_state.plan(files)} == {True, False}


BOTH = f'platforms = ["{X64}", "{ARM}"]\n'


def test_two_platforms_run_the_whole_test_leg_each(plan_state: Plan) -> None:
    """Two named: every test task and shard on both, each on its image (#2932)."""
    files = plan_state.plant(THREE, 'lint = 1\n[test]\n"test:py" = 2\n', BOTH)
    rows = plan_state.plan(files)
    assert [(r["label"], r["platform"], r["image"]) for r in rows] == [
        ("lint", X64, IMAGES[X64]),
        ("test:py 1/2", X64, IMAGES[X64]),
        ("test:py 2/2", X64, IMAGES[X64]),
        ("test:rs", X64, IMAGES[X64]),
        ("test:ts", X64, IMAGES[X64]),
        (f"test:py 1/2 on {ARM}", ARM, IMAGES[ARM]),
        (f"test:py 2/2 on {ARM}", ARM, IMAGES[ARM]),
        (f"test:rs on {ARM}", ARM, IMAGES[ARM]),
        (f"test:ts on {ARM}", ARM, IMAGES[ARM]),
        ("properties", X64, IMAGES[X64]),
    ]


def test_naming_windows_plans_a_test_row_on_windows(plan_state: Plan) -> None:
    """On the delivered table and lock: the image is the canon's (#3303)."""
    files = plan_state.plant(
        '[tasks.test]\nrun = "echo t"\n', file='platforms = ["windows-x64"]'
    )
    rows = gate_shard.plan(gate_shard.load(), "", files)
    assert [
        (r["task"], r["platform"], r["image"]) for r in rows if r["leg"] == "test"
    ] == [("ci:test", "windows-x64", "windows-2025")]


def test_several_platforms_have_one_first_lint_row(plan_state: Plan) -> None:
    """The row ci.yml runs its once-per-run steps on, whatever is named (#3303).

    A crate's clippy rows on the other platforms are none of it (#3361).
    """
    files = plan_state.plant(THREE, 'lint = 3\n[test]\n"test:py" = 2\n', BOTH)
    plan_state.hold(CRATE)
    first = [
        (r["label"], r["platform"])
        for r in plan_state.plan(files)
        if r["task"] == "ci:lint" and r["shard"] == 1
    ]
    assert first == [("lint 1/3", X64)]


CRATE = {"Cargo.toml": "[workspace]\n"}
FOUR = ["linux-x64", "linux-arm64", "macos-arm64", "windows-x64"]


def clippy_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Keep the lint leg's rows that are no share of `ci:lint`.

    Returns:
        The clippy rows, in the plan's order.

    """
    return [r for r in rows if r["leg"] == "lint" and r["task"] != "ci:lint"]


def test_a_rust_tree_gets_a_clippy_row_on_each_other_platform(
    plan_state: Plan,
) -> None:
    """Four platforms named: three rows, each whole, on its image (#3361)."""
    files = plan_state.plant(THREE, file=f"platforms = {json.dumps(FOUR)}")
    plan_state.hold(CRATE)
    costs = gate_shard.load()
    rows = gate_shard.plan(costs, "lint = 2", files)
    task = "lint-platform:rust"
    assert clippy_rows(rows) == [
        {
            "leg": "lint",
            "task": task,
            "shard": 1,
            "of": 1,
            "first": True,
            "platform": platform,
            "image": costs.images[platform],
            "job": "legs",
            "archive": "",
            "slot": f"lint-{task}-1",
            "label": f"{task} on {platform}",
        }
        for platform in FOUR[1:]
    ]
    assert [r["label"] for r in rows][:3] == [
        "lint 1/2",
        "lint 2/2",
        f"{task} on {FOUR[1]}",
    ]


def test_a_crate_in_a_directory_gets_its_clippy_row(plan_state: Plan) -> None:
    """The tree is asked as the task asks it: a manifest at any depth (#3361)."""
    files = plan_state.plant(THREE, file=f'platforms = ["{ARM}"]')
    plan_state.hold({"rust/Cargo.toml": "[workspace]\n"})
    rows = clippy_rows(plan_state.plan(files))
    assert [r["platform"] for r in rows] == [ARM]


def test_a_tree_with_no_crate_gets_no_clippy_row(plan_state: Plan) -> None:
    """Two platforms, and only a vendored manifest: the task would skip (#3361)."""
    files = plan_state.plant(THREE, file=BOTH)
    plan_state.hold({"vendor/up/Cargo.toml": "[package]\n"})
    assert clippy_rows(plan_state.plan(files)) == []


@pytest.mark.parametrize("file", [None, f'platforms = ["{X64}"]'], ids=["none", "own"])
def test_the_canons_platform_gets_no_clippy_row(
    file: str | None, plan_state: Plan
) -> None:
    """The canon's own alone, named or not: `ci:lint` runs clippy there (#3361)."""
    files = plan_state.plant(THREE, file=file)
    plan_state.hold(CRATE)
    assert clippy_rows(plan_state.plan(files)) == []


@pytest.mark.parametrize("file", [None, ""], ids=["no file", "no platforms"])
def test_naming_no_platform_is_todays_matrix(
    file: str | None, plan_state: Plan
) -> None:
    """No `platforms`: today's cells and labels, each on the canon's own."""
    files = plan_state.plant(THREE, file=file)
    rows = plan_state.plan(files)
    assert legs(rows) == [
        *LINT_ROWS,
        ("test", "test:py", 1, 1),
        ("test", "test:rs", 1, 1),
        ("test", "test:ts", 1, 1),
        PROPERTIES_ROW,
    ]
    assert [r["label"] for r in rows] == [
        *(f"lint {k}/4" for k in range(1, 5)),
        "test:py",
        "test:rs",
        "test:ts",
        "properties",
    ]
    assert {(r["platform"], r["image"]) for r in rows} == {(X64, IMAGES[X64])}


def test_one_task_on_two_platforms_is_a_split_leg(plan_state: Plan) -> None:
    """No row runs `ci:test`: the coverage job judges the floor over both."""
    files = plan_state.plant('[tasks.test]\nrun = "echo t"\n', file=BOTH)
    rows = plan_state.plan(files)
    assert [(r["task"], r["label"]) for r in rows if r["leg"] == "test"] == [
        ("test", "test"),
        ("test", f"test on {ARM}"),
    ]


def test_as_many_shards_as_platforms_is_a_split_leg(plan_state: Plan) -> None:
    """Two tasks on two platforms: four rows, none of them `ci:test`."""
    tasks = (
        '[tasks.test]\ndepends = ["test:a", "test:b"]\n'
        '[tasks."test:a"]\nrun = "echo a"\n[tasks."test:b"]\nrun = "echo b"\n'
    )
    files = plan_state.plant(tasks, file=BOTH)
    rows = plan_state.plan(files)
    assert [(r["task"], r["platform"]) for r in rows if r["leg"] == "test"] == [
        ("test:a", X64),
        ("test:b", X64),
        ("test:a", ARM),
        ("test:b", ARM),
    ]


def test_the_one_platform_named_runs_ci_test(plan_state: Plan) -> None:
    """Arm alone: one row, whole, there; lint and properties stay on x64."""
    files = plan_state.plant(
        '[tasks.test]\nrun = "echo t"\n', file=f'platforms = ["{ARM}"]'
    )
    rows = plan_state.plan(files)
    assert [(r["task"], r["platform"]) for r in rows] == [
        *[("ci:lint", X64)] * 4,
        ("ci:test", ARM),
        ("ci:properties", X64),
    ]


def test_no_test_task_runs_ci_test_on_each_platform(plan_state: Plan) -> None:
    """No `test` to split: `ci:test` whole on both, never a leg of no row."""
    files = plan_state.plant("", file=BOTH)
    rows = plan_state.plan(files)
    assert [(r["task"], r["platform"]) for r in rows if r["leg"] == "test"] == [
        ("ci:test", X64),
        ("ci:test", ARM),
    ]


def test_a_platform_the_lock_does_not_cover(planted_state: Planted) -> None:
    """The tree's lock holds two tools for x64 alone: arm is red, by name (#2932).

    A tool the lock covers there, and one the config no longer names,
    are not in the finding.
    """
    tools = '[tools]\njq = "1.8.1"\nnode = "26.5.1"\nuv = "0.9.1"\n'
    platform = '[tools.{0}."platforms.{1}"]\nurl = "u"\n'
    (planted_state.tree / "mise.lock").write_text(
        '[[tools.jq]]\nversion = "1.8.1"\n'
        + platform.format("jq", "linux-x64")
        + '[[tools.node]]\nversion = "26.5.1"\n'
        + platform.format("node", "linux-x64")
        + platform.format("node", "linux-arm64")
        + '[[tools.uv]]\nversion = "0.9.1"\n'
        + platform.format("uv", "linux-x64")
        + '[[tools.gone]]\nversion = "1.0.0"\n'
        + platform.format("gone", "linux-x64")
    )
    planted_state.hold({"mise.toml": ""})
    assert planted_state.red(THREE + tools, file=BOTH) == [
        (
            f"shards.toml: platforms: {ARM}: mise.lock has no entry there for"
            " jq@1.8.1, uv@0.9.1"
        )
    ]


def test_a_platform_an_environments_lock_does_not_cover(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every lock is held, each named; an environment with none owes none (#3460)."""
    lock = '[[tools.{0}]]\nversion = "1.0.0"\n[tools.{0}."platforms.{1}"]\nurl = "u"\n'
    for name, text in {
        "mise.toml": '[tools]\njq = "1.0.0"\n',
        "mise.lock": lock.format("jq", ARM),
        "mise.rust.toml": '[tools]\nrust = "1.0.0"\n',
        "mise.rust.lock": lock.format("rust", X64),
        "mise.pgrx.toml": "[tools]\n",
        "mise.sql.toml": '[tools]\nsqlfluff = "1.0.0"\n',
        "mise.sql.lock": lock.format("sqlfluff", X64),
    }.items():
        (tmp_path / name).write_text(text)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert gate_shard.unlocked([ARM], mise_config.tree_configs()) == [
        f"shards.toml: platforms: {ARM}: {held} has no entry there for {tool}@1.0.0"
        for held, tool in (("mise.rust.lock", "rust"), ("mise.sql.lock", "sqlfluff"))
    ]


def test_a_property_file_with_no_lockfile_plans_no_row(plan_state: Plan) -> None:
    """The TypeScript task skips there, so the plan gives it no row (#2885)."""
    files = plan_state.plant(THREE)
    plan_state.hold({"prop_codec.py": "", "web/codec.prop.test.mts": ""})
    assert plan_state.properties(files) == [PROPERTIES_ROW]


@pytest.mark.parametrize(
    ("held", "why"),
    [
        (
            {"web/codec.prop.test.mts": ""},
            "no fast-check in a tracked lockfile",
        ),
        (
            {"pnpm-lock.yaml": FAST_CHECK},
            "no *.prop.test.{ts,tsx,mts,cts} tracked",
        ),
    ],
    ids=["no lockfile", "no property file"],
)
def test_a_count_on_a_task_the_tree_gives_nothing_to_run(
    held: dict[str, str], why: str, planted_state: Planted
) -> None:
    """TypeScript properties counted, and the task would skip: red, in its words."""
    planted_state.hold(held)
    got = planted_state.red(THREE, '[properties]\n"test:typescript-properties" = 2\n')
    assert got == [
        (
            f"GATE_SHARDS: [properties] test:typescript-properties: {why},"
            " so it has no row to shard"
        )
    ]


def test_a_count_is_planned_whatever_the_command(plan_state: Plan) -> None:
    """The plan reads no command: the shard refuses one no runner takes (#3094)."""
    files = plan_state.plant(THREE, '[test]\n"test:rs" = 2\n')
    rows = legs(plan_state.plan(files))
    assert [r for r in rows if r[1] == "test:rs"] == [
        ("test", "test:rs", 1, 2),
        ("test", "test:rs", 2, 2),
    ]


def test_a_command_over_two_lines_takes_its_count(plan_state: Plan) -> None:
    """`measured` on one line and its command on the next, as edtf's task (#3094)."""
    plan_state.hold({
        "mise-tasks/test": (
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            "mise run belt -- measured \\\n"
            "  cargo nextest run --workspace\n"
        )
    })
    files = [*plan_state.plant("", "[test]\ntest = 2\n"), "mise-tasks/test"]
    rows = legs(plan_state.plan(files))
    assert [r for r in rows if r[0] == "test"] == [
        ("test", "test", 1, 2),
        ("test", "test", 2, 2),
    ]


def test_a_count_on_a_leg_with_no_task(planted_state: Planted) -> None:
    """No `test` at all: the leg's tasks are none, said so."""
    got = planted_state.red("", '[test]\n"test:py" = 2\n')
    want = ["GATE_SHARDS: [test] test:py: not a task of the test leg (none)"]
    assert want == got


def test_a_count_above_the_ceiling(planted_state: Planted) -> None:
    """129 against a ceiling of 128: red, by name."""
    got = planted_state.red(THREE, '[test]\n"test:py" = 129\n')
    want = [
        ("GATE_SHARDS: [test] test:py = 129 is not from 1 to the canon's ceiling, 128")
    ]
    assert want == got


def test_a_count_of_zero(planted_state: Planted) -> None:
    """Zero shards: red, by name."""
    got = planted_state.red(THREE, "lint = 0\n")
    assert got == ["GATE_SHARDS: lint = 0 is not from 1 to the canon's ceiling, 128"]


def test_one_and_the_ceiling_are_counts() -> None:
    """Both ends of the range are counts; nothing past them is."""
    red: list[str] = []
    got = [gate_shard.count(n, "lint", 8, red) for n in (1, 8)]
    assert (got, red) == ([1, 8], [])


def test_no_text_holds_no_count() -> None:
    """Empty text is no count at all: the canon's defaults stand."""
    assert gate_shard.read_counts("", 128) == gate_shard.Counts()


def test_every_unknown_language_is_named(planted_state: Planted) -> None:
    """Two that are not languages: two lines, not the first alone."""
    got = planted_state.red(THREE, "[mutants]\ncobol = 2\nzig = 2\n")
    known = "(rust, go, python, typescript)"
    assert [
        f"GATE_SHARDS: [mutants] cobol: not a language {known}",
        f"GATE_SHARDS: [mutants] zig: not a language {known}",
    ] == got


def test_the_deep_tests_take_no_rust_count(planted_state: Planted) -> None:
    """Rust's deep tests are one job, so even a count of 1 is refused (#3095)."""
    assert planted_state.red(THREE, "[deep-tests]\nrust = 1\n") == [
        "GATE_SHARDS: [deep-tests] rust: not a language (python, typescript)"
    ]


@pytest.mark.parametrize(
    ("value", "shown"), [("2.5", "2.5"), ('"4"', "'4'"), ("true", "True")]
)
def test_a_count_that_is_not_an_integer(
    planted_state: Planted, value: str, shown: str
) -> None:
    """2.5, "4" and true are not whole numbers of shards: each red, by name."""
    got = planted_state.red(THREE, f'[test]\n"test:py" = {value}\n')
    want = [(f"GATE_SHARDS: [test] test:py = {shown} is not a whole number of shards")]
    assert want == got


def test_an_unknown_key(planted_state: Planted) -> None:
    """A key the variable does not hold, and a language that is none: red, by name."""
    got = planted_state.red(THREE, "tests = 4\n[mutants]\ncobol = 2\n")
    assert got == [
        (
            "GATE_SHARDS: tests: not a key the variable holds"
            " (lint, test, properties, mutants, deep-tests)"
        ),
        ("GATE_SHARDS: [mutants] cobol: not a language (rust, go, python, typescript)"),
    ]


def test_platforms_in_the_variable_is_refused(plan_state: Plan) -> None:
    """What the gate proves stays in the reviewed file (#3245): red, by name."""
    files = plan_state.plant(THREE, BOTH)
    with pytest.RaisesGroup(findings.RefusedError) as caught:
        plan_state.plan(files)
    assert caught.value.message == "GATE_SHARDS holds defects"
    assert [str(refusal) for refusal in caught.value.exceptions] == [
        (
            "GATE_SHARDS: platforms: not a key the variable holds"
            " (lint, test, properties, mutants, deep-tests)"
        )
    ]


def test_a_task_that_does_not_exist(planted_state: Planted) -> None:
    """A count on a task outside `test`'s closure: red, by name."""
    got = planted_state.red(THREE, '[test]\n"test:docs" = 2\n')
    want = [
        (
            "GATE_SHARDS: [test] test:docs: not a task of the test leg"
            " (test:py, test:rs, test:ts)"
        )
    ]
    assert want == got


def test_a_dependency_nothing_defines(planted_state: Planted) -> None:
    """A required dependency no config defines: red, by name."""
    got = planted_state.red(THREE.replace('"test:ts", {', '"test:gone", {'))
    assert got == [
        (
            "test depends on test:gone, which no tracked root mise config"
            " or the belt defines"
        )
    ]


def test_the_plans_defects_are_refused_together(plan_state: Plan) -> None:
    """A defect of each leg: one group, named, a refusal for each."""
    config = '[tasks.test]\ndepends = ["test:gone"]\n'
    files = plan_state.plant(config, '[properties]\n"prop:gone" = 2\n')
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as caught:
        plan_state.plan(files)
    assert caught.value.message == "the plan holds defects"
    assert [str(refusal) for refusal in caught.value.exceptions] == [
        (
            "test depends on test:gone, which no tracked root mise config"
            " or the belt defines"
        ),
        (
            "GATE_SHARDS: [properties] prop:gone: not a task of the properties leg"
            " (none)"
        ),
    ]


def test_the_matrix_stays_under_githubs_limit(planted_state: Planted) -> None:
    """Three tasks at 128 shards is 389 rows with lint and properties: red."""
    config = THREE.replace("cargo test --workspace", "cargo nextest run")
    counts = '[test]\n"test:py" = 128\n"test:ts" = 128\n"test:rs" = 128\n'
    got = planted_state.red(config, counts)
    assert got == [
        "the plan's legs are 389 rows, and GitHub runs at most 256 in one matrix"
    ]


def test_each_platforms_shards_have_a_matrix_of_their_own(
    planted_state: Planted,
) -> None:
    """384 shards on one platform are over the limit; the five legs are not."""
    planted_state.hold(CRATE)
    counts = '[test]\n"test:py" = 128\n"test:ts" = 128\n"test:rs" = 128\n'
    assert planted_state.red(THREE, counts) == [
        (
            f"the plan's shards on {X64} are 384 rows, and GitHub runs at most 256"
            " in one matrix"
        )
    ]


def test_two_platforms_shards_are_two_matrices(plan_state: Plan) -> None:
    """246 shards on each of two platforms fit, though 492 would not (#3384)."""
    counts = '[test]\n"test:py" = 123\n"test:ts" = 123\n'
    files = plan_state.plant(THREE, counts, BOTH)
    plan_state.hold(CRATE)
    rows = plan_state.plan(files)
    assert sum(r["job"] == "shards" for r in rows) == 492


def test_the_matrix_may_fill_githubs_limit(plan_state: Plan) -> None:
    """Exactly 256 rows: four lint, 250 test, test:rs and ci:properties."""
    counts = '[test]\n"test:py" = 128\n"test:ts" = 122\n'
    files = plan_state.plant(THREE, counts)
    assert len(plan_state.plan(files)) == gate_shard.MATRIX_LIMIT


def test_each_row_carries_its_label(plan_state: Plan) -> None:
    """The job's name rides the row, as the workflow reads it."""
    files = plan_state.plant(THREE, '[test]\n"test:py" = 2\n')
    rows = plan_state.plan(files)
    assert [r["label"] for r in rows] == [
        "lint 1/4",
        "lint 2/4",
        "lint 3/4",
        "lint 4/4",
        "test:py 1/2",
        "test:py 2/2",
        "test:rs",
        "test:ts",
        "properties",
    ]


def test_a_leg_reaches_its_tasks_by_pattern(
    plan_state: Plan, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`depends = "test:*"` names every task one `:` group down, and no deeper."""
    config = """
[tasks.test]
depends = "test:*"

[tasks."test:a"]
run = "echo a"

[tasks."test:b"]
run = "echo b"

[tasks."test:a:deep"]
run = "echo deep"
"""
    files = plan_state.plant(config)
    monkeypatch.setattr(mise_config, "belt_tasks", dict)
    rows = legs(plan_state.plan(files))
    assert [r for r in rows if r[0] == "test"] == [
        ("test", "test:a", 1, 1),
        ("test", "test:b", 1, 1),
    ]


def test_the_plan_reads_the_belts_own_tasks(
    plan_state: Plan, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A task only the belt defines is a row, as mise would list it."""
    monkeypatch.setattr(mise_config, "belt_tasks", lambda: {"test:belt": {"file": "x"}})
    config = '[tasks.test]\ndepends = ["test:belt", "test:own"]\n'
    files = plan_state.plant(config + '[tasks."test:own"]\nrun = "echo own"\n')
    rows = legs(plan_state.plan(files))
    assert [r for r in rows if r[0] == "test"] == [
        ("test", "test:belt", 1, 1),
        ("test", "test:own", 1, 1),
    ]


# A malformed command line is the usage exit, never a run.
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        ([], "belt gate-shard: error: the following arguments are required: mode"),
        (
            ["run", "lint", "ci:lint", "5", "4", "true"],
            "belt gate-shard: error: shard 5 is past 4",
        ),
        (
            ["run", "lint", "ci:lint", "0", "4", "true"],
            (
                "belt gate-shard run: error: argument SHARD: '0' is not a positive"
                " whole number"
            ),
        ),
        (
            ["run", "docs", "ci:docs", "1", "1", "true"],
            (
                "belt gate-shard run: error: argument leg: invalid choice: 'docs'"
                " (choose from 'lint', 'test', 'properties')"
            ),
        ),
        (
            ["run", "test", "", "1", "1", "true"],
            "belt gate-shard: error: the task is empty",
        ),
        (
            ["run", "lint", "lint:typos", "1", "1", "true"],
            "belt gate-shard: error: lint:typos of 1 is no row of the lint leg",
        ),
        (
            ["run", "lint", "lint-platform:rust", "1", "2", "true"],
            "belt gate-shard: error: lint-platform:rust of 2 is no row of the lint leg",
        ),
        (
            ["run", "test", "test", "1", "1", ""],
            (
                "belt gate-shard run: error: argument FIRST: invalid choice: ''"
                " (choose from 'true', 'false')"
            ),
        ),
        (["build", "", "true"], "belt gate-shard: error: the task is empty"),
        (
            ["build", "test", "1"],
            (
                "belt gate-shard build: error: argument FIRST: invalid choice: '1'"
                " (choose from 'true', 'false')"
            ),
        ),
        (
            ["plan", "gate"],
            (
                "belt gate-shard plan: error: argument LEG: invalid choice: 'gate'"
                " (choose from 'mutants', 'deep-tests')"
            ),
        ),
        (
            ["deal", "4", "5"],
            "belt gate-shard: error: shard 5 is past 4",
        ),
        (
            ["deal", "x"],
            (
                "belt gate-shard deal: error: argument OF: 'x' is not a positive"
                " whole number"
            ),
        ),
    ],
)
def test_bad_arguments(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each malformed form is argparse's exit 2, before running anything."""
    with pytest.raises(SystemExit) as ended:
        gate_shard.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt gate-shard"), err
    assert err.splitlines()[-1] == error


# The defaults table's own refusals, on planted tables.
TABLE = """
[shards]
platforms = ["linux-x64"]
lint = 2
ceiling = 8

[shards.images]
linux-x64 = "an-x64-image"
linux-arm64 = "an-arm-image"

[shards.mutants]
rust = 1
go = 1
python = 1
typescript = 1

[shards.deep-tests]
python = 1
typescript = 1
"""


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        (
            "typescript = 1\n",
            "typescript = 1\nzig = 1\n",
            "shards.mutants: unknown ['zig']",
        ),
    ],
    ids=["an unknown language"],
)
def test_a_table_off_its_shape_is_refused(
    old: str, new: str, error: str, tmp_path: Path
) -> None:
    """Each malformed table is a refusal naming the field."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace(old, new, 1))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_shard.load(path)
    assert str(caught.value) == error


def test_a_table_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """The canon's own table, named by its path (#3116)."""
    path = tmp_path / "gate-shards.toml"
    path.write_text("[shards")
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_shard.load(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )


@pytest.mark.parametrize(
    "shards",
    ["lint = 9\nceiling = 8", "lint = 0\nceiling = 8", "lint = 2\nceiling = 300"],
    ids=["above the ceiling", "zero", "a ceiling past GitHub's"],
)
def test_a_count_outside_the_ceiling_is_refused(shards: str, tmp_path: Path) -> None:
    """Every count from 1 to the ceiling, the ceiling within the matrix."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace("lint = 2\nceiling = 8", shards))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_shard.load(path)
    assert str(caught.value) == (
        "shards: every count from 1 to the ceiling, and the ceiling at most 256"
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("shards = 1\n", "shards is not an object"),
        (
            TABLE.replace('["linux-x64"]', '"linux-x64"'),
            "shards.platforms is not a list",
        ),
        (
            TABLE.replace('["linux-x64"]', "[1]"),
            "shards.platforms is not a string",
        ),
        (TABLE.replace("lint = 2", 'lint = "2"', 1), "shards.lint is not an integer"),
        (
            TABLE.replace("ceiling = 8", "ceiling = 8.0"),
            "shards.ceiling is not an integer",
        ),
        (
            TABLE.replace("[shards.mutants]", "[x.mutants]"),
            "shards.mutants is not an object",
        ),
        (
            TABLE.replace("rust = 1\ngo", "rust = true\ngo"),
            "shards.mutants.rust is not an integer",
        ),
    ],
    ids=[
        "shards",
        "shards.platforms",
        "a platform",
        "shards.lint",
        "shards.ceiling",
        "a language table",
        "a language's count",
    ],
)
def test_each_field_off_its_type_is_named(
    text: str, error: str, tmp_path: Path
) -> None:
    """A field of the wrong type is refused by its dotted name."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(text)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_shard.load(path)
    assert str(caught.value) == error


def test_the_table_reads_whole(tmp_path: Path) -> None:
    """Counts as written.

    The lint count at the ceiling and the ceiling at GitHub's limit are
    both in bounds.
    """
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace("lint = 2\nceiling = 8", "lint = 256\nceiling = 256"))
    want = gate_shard.Costs(
        platforms=[X64],
        images=IMAGES,
        lint_shards=256,
        ceiling=256,
        languages={
            "mutants": {"rust": 1, "go": 1, "python": 1, "typescript": 1},
            "deep-tests": {"python": 1, "typescript": 1},
        },
    )
    assert gate_shard.load(path) == want


def test_a_variable_that_does_not_decode_is_refused(planted_state: Planted) -> None:
    """Text TOML cannot read is red, its reason named, never the defaults (#3245)."""
    got = planted_state.red(THREE, "lint = [")
    assert got == ["GATE_SHARDS: Invalid value (at end of document)"]


def test_a_leg_that_is_no_table_is_refused(planted_state: Planted) -> None:
    """`test = 4` where a table of counts belongs: red, by name."""
    want = ["GATE_SHARDS: [test] is not a table of counts"]
    assert planted_state.red(THREE, "test = 4\n") == want


@pytest.mark.parametrize(
    "task",
    [{"run": "a"}, {"file": "x.sh"}, {"run_windows": "a.cmd"}],
    ids=["a run", "a file", "a Windows run"],
)
def test_a_task_with_a_command_runs(task: Task) -> None:
    """A run, a file or a Windows run is a command of the task's own."""
    assert gate_shard.runs(task)


@pytest.mark.parametrize(
    "task", [{"run": ""}, {"depends": ["a"]}], ids=["an empty run", "depends alone"]
)
def test_a_task_without_a_command_does_not_run(task: Task) -> None:
    """An empty run, or depends alone, is no command."""
    assert not gate_shard.runs(task)


def test_an_undecodable_root_config_is_red_on_its_file(
    planted_state: Planted,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`[tasks` ends the plan with one finding, on `mise.toml` (#3113)."""
    planted_state.hold({"mise.toml": "[tasks"})
    records = planted_state.tree / "findings.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "gate")
    monkeypatch.setenv("ORG_FINDINGS", str(records))
    with pytest.raises(decoded.UndecodableError) as parser:
        decoded.load_toml(b"[tasks")
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 1
    said = str(parser.value)
    assert capfd.readouterr() == ("", f"gate: mise.toml: {said}\n")
    assert decoded.load_json(records.read_bytes()) == {
        "v": findings.VERSION,
        "task": "gate",
        "subject": "mise.toml",
        "message": said,
        "detail": [],
    }


def test_dependencies_by_pattern_and_shape(tmp_path: Path) -> None:
    """A pattern stays within one `:` group; a shared, a blank, a bad entry."""
    config = """
[tasks.test]
depends = "test:*"
depends_post = ["", { task = 1 }, { task = "" }, { task = "test:late" }]

[tasks."test:a"]
run = "echo a"
depends = ["test:b"]

[tasks."test:b"]
run = "echo b"

[tasks."test:b:deep"]
run = "echo deep"

[tasks."test:late"]
run = "echo late"
depends = [{ task = "test:gone", optional = true }]
"""
    (tmp_path / "mise.toml").write_text(config)
    tasks = own_tasks(["mise.toml"], tmp_path)
    reached, red = gate_shard.closure("test", tasks.get, sorted(tasks))
    assert reached == ["test", "test:a", "test:b", "test:late"]
    # A blank task name is a dependency nothing defines; the bad and
    # empty entries are no dependency at all.
    assert red == [
        "test depends on , which no tracked root mise config or the belt defines"
    ]


def test_a_start_nothing_defines_reaches_nothing() -> None:
    """A closure from a task nothing defines is empty, with no defect."""
    none: dict[str, Task] = {}
    assert gate_shard.closure("test", none.get, []) == ([], [])


def test_a_dependency_is_its_first_word() -> None:
    """`test:b --fast` depends on test:b, in either shape."""
    task: Task = {
        "depends": ["test:a --fast"],
        "depends_post": [{"task": "test:b --fast", "optional": True}],
    }
    assert gate_shard.depends(task) == [("test:a", False), ("test:b", True)]


def test_a_pattern_keeps_what_was_reached_before_it() -> None:
    """A plain dependency, then a pattern: both are walked."""
    tasks: dict[str, Task] = {
        "test": {"depends": ["lint:a", "test:*"]},
        "lint:a": {"run": "a"},
        "test:b": {"run": "b"},
    }
    reached, red = gate_shard.closure("test", tasks.get, sorted(tasks))
    assert (reached, red) == (["test", "lint:a", "test:b"], [])


def test_the_closure_walks_past_a_task_met_twice() -> None:
    """A diamond, and an optional dependency nothing defines before one that is."""
    tasks: dict[str, Task] = {
        "test": {"depends": ["test:a", "test:b"]},
        "test:a": {"depends": ["test:c"]},
        "test:b": {
            "depends": [{"task": "test:gone", "optional": True}, "test:c", "test:d"]
        },
        "test:c": {"run": "c"},
        "test:d": {"run": "d"},
    }
    reached, red = gate_shard.closure("test", tasks.get, sorted(tasks))
    assert (reached, red) == (["test", "test:a", "test:b", "test:c", "test:d"], [])


# The command over a tracked tree, mise a stub: each `mise run` is
# recorded with the shard it was handed, and mise's task listing is
# written per row.
MISE_STUB = """#!/bin/bash
here=$(dirname "$0")
case "$1 $2" in
  "tasks ls") [[ $* == "tasks ls --hidden --json" ]] || exit 2
    [[ ! -f ${here}/ls-status ]] || { echo "mise ERROR no config" >&2; exit 1; }
    cat "${here}/tasks.json" ;;
  "ls --current") [[ $* == "ls --current --json" ]] || exit 2
    printf '%s\\n' "${ORG_SHARD:-}" >> "${here}/asked"
    printf '%s\\n' "${MISE_ENV:-}" > "${here}/asked-of"
    [[ ! -f ${here}/current-status ]] || exit "$(cat "${here}/current-status")"
    cat "${here}/current.json" 2>/dev/null || echo '{}' ;;
  "env --json")
    printf '%s|%s in %s\\n' "${ORG_SHARD:-}" "$*" "${MISE_ENV:-}" >> "${here}/calls"
    [[ ! -f ${here}/env-status ]] || exit "$(cat "${here}/env-status")"
    [[ ! -f ${here}/env-text ]] || { cat "${here}/env-text"; exit 0; }
    printf '{"ORG_COVERAGE_RUN": "%s", "PLANT_MISE_ENV": "set"}\\n' "${here}/run" ;;
  *) printf '%s|%s\\n' "${ORG_SHARD:-}" "$*" >> "${here}/calls"
     printf '%s' "${PATH}" > "${here}/path.$$"
     exit "$(cat "${here}/status" 2>/dev/null || echo 0)" ;;
esac
"""


class Gate:
    """A tracked tree the command runs in, with a stub mise on PATH."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
    ) -> None:
        """Make the tree and the stub, and run from the tree."""
        self.tree = tmp_path / "repo"
        self.tree.mkdir()
        self.bin = tmp_path / "bin"
        # The tree the belt's tasks are read from: this one's, or a planted one.
        self.canon = ROOT
        store.plant(self.bin / "mise", MISE_STUB)
        self.monkeypatch = monkeypatch
        monkeypatch.chdir(self.tree)
        # The mutation plan reads the event: a row names its own (#3059).
        monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
        monkeypatch.delenv(gate_shard.COUNTS, raising=False)
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")

    def plant(self, files: dict[str, str], track: support.Track) -> None:
        """Write and track the files, and tell the stub the tree's tasks."""
        for name, text in files.items():
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        # The lock the plan holds each named platform to (#2932).
        (self.tree / "mise.lock").touch()
        track(self.tree)
        self.tell(self.listing())

    def count(self, text: str) -> None:
        """Hand the plan GATE_SHARDS' text, as the workflow's step does."""
        self.monkeypatch.setenv(gate_shard.COUNTS, text)

    def planned(self, text: str = "") -> list[dict[str, object]]:
        """Plan the tree on these counts, and hand `union` the rows (#3245).

        Returns:
            The rows, as the workflow's jobs read them.

        """
        rows = gate_shard.matrix_outputs(text)["rows"]
        self.monkeypatch.setenv(gate_shard.ROWS, rows)
        handed = decoded.as_object(decoded.load_json(rows.encode()), "the matrix")
        return [
            decoded.as_object(row, "a row")
            for row in decoded.as_array(handed["include"], "include")
        ]

    def belt(self, files: dict[str, str] | None = None) -> None:
        """Have the belt be these task files, by path, each a header; or none."""
        self.canon = self.tree.parent / "canon"
        for name, header in (files or {}).items():
            path = self.canon / "mise" / "tasks" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"#!/usr/bin/env bash\n{header}set -euo pipefail\n")
        self.monkeypatch.setattr(mise_config, "ROOT", self.canon)
        self.monkeypatch.setattr(mise_config, "MISE", self.canon / "mise")

    def listing(self) -> dict[str, Task]:
        """Read what mise would list: the tree's tasks and the planted belt's.

        Returns:
            Each task by name.

        """
        belt = {
            name: {**task, "source": str(self.canon / str(task["file"]))}
            for name, task in mise_config.belt_tasks().items()
        }
        return belt | own_tasks(tracked(root=self.tree), self.tree)

    def tell(self, tasks: dict[str, Task]) -> None:
        """Answer `mise tasks ls --hidden --json` with these tasks.

        One that names no source of its own is the root config's.
        """
        root = {"source": str(self.tree / "mise.toml")}
        listing = [{**root, **tasks[name], "name": name} for name in sorted(tasks)]
        (self.bin / "tasks.json").write_text(json.dumps(listing))

    def answer(self, status: int) -> None:
        """Make every `mise run` exit with this status."""
        (self.bin / "status").write_text(f"{status}\n")

    def tools(self, **installs: Path) -> None:
        """Answer `mise ls --current --json` with these tools and their homes.

        A tool is named `<backend>_<name>`, for `<backend>:<name>`.
        """
        listing = {
            tool.replace("_", ":"): [{"version": "1", "install_path": str(home)}]
            for tool, home in installs.items()
        }
        (self.bin / "current.json").write_text(json.dumps(listing))

    def paths(self) -> list[str]:
        """Read the PATH each `mise run` was handed.

        Each has a file of its own: two that run side by side and append one
        line so long to one file tear it.

        Returns:
            One per call.

        """
        return [path.read_text() for path in self.bin.glob("path.*")]

    def calls(self) -> list[str]:
        """Read the `mise run`s, as `ORG_SHARD|argv`, in sorted order.

        Returns:
            One line per call; side-by-side runs land in either order.

        """
        path = self.bin / "calls"
        if not path.exists():
            return []
        return sorted(path.read_text().splitlines())


@pytest.fixture
def gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Gate:
    """Give a row its own tracked tree and stub mise.

    Returns:
        The row's Gate.

    """
    return Gate(tmp_path, monkeypatch, store)


OWN_RUN = """
[tasks.test]
run = "python3 -I . measured pytest tests"
depends = ["test:a"]

[tasks."test:a"]
run = "python3 -I . measured pytest slow"

[tasks.build]
run = "echo build"
"""


def test_the_plan_writes_the_matrix(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """Split test leg: the rows, `split`, `test-split`, the first row's slot."""
    gate.plant({"mise.toml": THREE}, track)
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
    out = runner.outputs().splitlines()
    legs_line, *_, split, test_split, slot = out
    matrix = decoded.as_object(
        decoded.load_json(legs_line.removeprefix("legs=").encode()), "legs"
    )
    rows = decoded.as_array(matrix["include"], "include")
    tasks = [decoded.as_object(r, "row")["task"] for r in rows]
    assert tasks[-4:] == ["test:py", "test:rs", "test:ts", "ci:properties"]
    assert (split, test_split) == ("split=true", "test-split=true")
    assert slot == "test-slot=test-test:py-1"


@pytest.mark.parametrize("command", [["plan"], ["plan", "mutants"]])
def test_a_task_files_name_cannot_add_an_output(
    command: list[str], gate: Gate, track: support.Track, runner: Runner
) -> None:
    """The first test row's file named with a newline and an output (#3708)."""
    tree = {
        "mise.toml": '[tasks.test]\ndepends = ["test:*"]\n',
        "mise-tasks/test/a\nplanted=yes": "#!/usr/bin/env bash\n",
        "mise-tasks/test/b": "#!/usr/bin/env bash\n",
    }
    gate.plant(tree, track)
    assert launcher.ended(lambda: gate_shard.main(command)) == 0
    written = read_back(runner.outputs())
    assert written[-1] == ("test-slot", "test-test:a\nplanted=yes-1")
    assert "planted" not in dict(written)


def test_an_unsplit_plan_says_so(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """One run line: no leg split."""
    gate.plant({"mise.toml": "[tasks.test]\nrun = 'pytest'\n"}, track)
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
    legs_line, *said = runner.outputs().splitlines()
    assert said == [
        f"platforms={NO_ROWS}",
        "packed=false",
        legs_line.replace("legs=", "rows="),
        "split=false",
        "test-split=false",
        "test-slot=test",
    ]


def test_a_clippy_row_splits_no_leg(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """A crate, whole on one other platform: nothing for the coverage job (#3361)."""
    files = {"mise.toml": "[tasks.test]\nrun = 'pytest'\n", **CRATE}
    gate.plant({**files, gate_table.FILE: f'platforms = ["{ARM}"]'}, track)
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
    legs_line, *said = runner.outputs().splitlines()
    assert '"task":"lint-platform:rust"' in legs_line
    assert said[-3:] == ["split=false", "test-split=false", "test-slot=test"]


def labels(text: str) -> list[object]:
    """Read the labels of a printed matrix's rows.

    Returns:
        Each row's, in order.

    """
    document = decoded.as_object(decoded.load_json(text.encode()), "a matrix")
    rows = decoded.as_array(document["include"], "include")
    return [decoded.as_object(row, "row")["label"] for row in rows]


def test_a_packed_tasks_rows_are_a_call_a_platform(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """Each platform its own build and shards, and `rows` all but the builds (#3384)."""
    files = {"mise.toml": "[tasks.test]\nrun = 'cargo nextest run'\n", **CRATE}
    gate.plant({**files, gate_table.FILE: BOTH}, track)
    gate.monkeypatch.setattr(gate_shard, "load", lambda: COSTS)
    gate.count("lint = 1\n[test]\ntest = 2\n")
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
    said = dict(line.split("=", 1) for line in runner.outputs().splitlines())
    clippy = f"lint-platform:rust on {ARM}"
    assert labels(said["legs"]) == ["lint", clippy, "properties"]
    document = decoded.as_object(decoded.load_json(said["platforms"].encode()), "calls")
    calls = [
        decoded.as_object(call, "call")
        for call in decoded.as_array(document["include"], "include")
    ]
    assert [
        (
            call["platform"],
            labels(decoded.as_str(call["builds"], "builds")),
            labels(decoded.as_str(call["shards"], "shards")),
        )
        for call in calls
    ] == [
        (X64, ["test build"], ["test 1/2", "test 2/2"]),
        (ARM, [f"test build on {ARM}"], [f"test 1/2 on {ARM}", f"test 2/2 on {ARM}"]),
    ]
    assert labels(said["rows"]) == [
        "lint",
        clippy,
        *("test 1/2", "test 2/2", f"test 1/2 on {ARM}", f"test 2/2 on {ARM}"),
        "properties",
    ]
    assert (said["packed"], said["split"], said["test-split"]) == ("true",) * 3
    assert said["test-slot"] == "test-build"


def test_no_variable_plans_the_defaults(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """Unset, and empty as a workflow hands an unset one: the canon's counts (#3245).

    A count handed the same way is planned, so both are read and not ignored.
    """
    gate.plant({"mise.toml": THREE}, track)
    gate.monkeypatch.setattr(gate_shard, "load", lambda: COSTS)

    def counted() -> tuple[int, int]:
        assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
        assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
        out = runner.outputs()
        legs_line = out.partition("\n")[0]
        return legs_line.count('"task":"ci:lint"'), out.count("python-of=48")

    unset = counted()
    gate.count("")
    empty = counted()
    gate.count("lint = 2\n[mutants]\npython = 3\n")
    assert (unset, empty, counted()) == ((4, 1), (4, 1), (2, 0))


def test_a_split_properties_leg_is_no_test_split(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """Python and TypeScript properties tracked: the matrix, compact; split alone."""
    files = {"prop_codec.py": "", "web/codec.prop.test.mts": ""}
    gate.plant({**files, "pnpm-lock.yaml": FAST_CHECK}, track)
    gate.monkeypatch.setattr(gate_shard, "load", lambda: COSTS)
    assert launcher.ended(lambda: gate_shard.main(["plan"])) == 0
    where = f'"platform":"{X64}","image":"{IMAGES[X64]}","job":"legs","archive":""'
    lint = ",".join(
        f'{{"leg":"lint","task":"ci:lint","shard":{k},"of":4,'
        f'"first":{json.dumps(k == 1)},{where},'
        f'"slot":"lint-{k}","label":"lint {k}/4"}}'
        for k in range(1, 5)
    )
    test = (
        f'{{"leg":"test","task":"ci:test","shard":1,"of":1,'
        f'"first":true,{where},'
        '"slot":"test","label":"test"}'
    )
    properties = ",".join(
        f'{{"leg":"properties","task":"test:{language}-properties","shard":1,"of":1,'
        f'"first":{json.dumps(language == "python")},{where},'
        f'"slot":"properties-test:{language}-properties-1",'
        f'"label":"properties test:{language}-properties"}}'
        for language in ("python", "typescript")
    )
    rows = f'{{"include":[{lint},{test},{properties}]}}'
    assert runner.outputs().splitlines() == [
        f"legs={rows}",
        f"platforms={NO_ROWS}",
        "packed=false",
        f"rows={rows}",
        "split=true",
        "test-split=false",
        "test-slot=test",
    ]


# `plan deep-tests` whole, at the canon's own counts: none for Rust (#3095).
DEEP_TESTS_PLAN = [
    "python-shards=[1, 2, 3, 4, 5, 6, 7, 8]",
    "python-of=8",
    "typescript-shards=[1]",
    "typescript-of=1",
]


def test_a_per_language_plan_reads_no_task(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """`plan deep-tests` prints its counts where the matrix could not be laid out."""
    gate.plant({"mise.toml": '[tasks.test]\ndepends = ["test:gone"]\n'}, track)
    assert launcher.ended(lambda: gate_shard.main(["plan", "deep-tests"])) == 0
    assert runner.outputs().splitlines() == DEEP_TESTS_PLAN


@pytest.mark.parametrize(
    ("leg", "want"),
    [
        (
            "mutants",
            [
                "rust-shards=[1, 2, 3, 4]",
                "rust-of=4",
                "go-shards=[1, 2, 3, 4]",
                "go-of=4",
                "python-shards=[1, 2]",
                "python-of=2",
                "typescript-shards=[1, 2, 3, 4, 5, 6, 7, 8]",
                "typescript-of=8",
                "test-slot=test-test:py-1",
            ],
        ),
        ("deep-tests", DEEP_TESTS_PLAN),
    ],
)
def test_a_per_language_plan_counts_from_one(
    leg: str,
    want: list[str],
    gate: Gate,
    track: support.Track,
    runner: Runner,
) -> None:
    """Every leg names its shards 1..n, the mutation legs too (#2199)."""
    gate.plant({"mise.toml": THREE}, track)
    gate.count("[mutants]\npython = 2\n")
    assert launcher.ended(lambda: gate_shard.main(["plan", leg])) == 0
    assert runner.outputs().splitlines() == want


def test_the_deep_typescript_properties_take_a_count(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """`[deep-tests] typescript = 4`: four legs, each a share of the runs (#3057)."""
    gate.plant({"mise.toml": THREE}, track)
    gate.count("[deep-tests]\ntypescript = 4\n")
    assert launcher.ended(lambda: gate_shard.main(["plan", "deep-tests"])) == 0
    out = runner.outputs().splitlines()
    assert [line for line in out if line.startswith("typescript-")] == [
        "typescript-shards=[1, 2, 3, 4]",
        "typescript-of=4",
    ]


def test_a_repository_naming_no_python_count_gets_one_mutation_shard(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """No GATE_SHARDS: mutmut's one run over the package (#2405)."""
    gate.plant({"mise.toml": THREE}, track)
    assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
    out = runner.outputs().splitlines()
    assert [line for line in out if line.startswith("python-")] == [
        "python-shards=[1]",
        "python-of=1",
    ]


def test_every_planned_mutation_shard_is_read_and_partitions(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """The plan's own shards, as the legs read them, cut the whole (#2199).

    Each shard `plan mutants` names, spelled `k/n` as repo-mutants.yml
    spells MUTANTS_SHARD, is a shard to belt/shard.py, and the shares
    `every[k - 1 :: n]` hold every item of a population exactly once.
    """
    gate.plant({"mise.toml": THREE}, track)
    gate.count("[mutants]\npython = 3\n")
    assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
    plan = dict(line.split("=", 1) for line in runner.outputs().splitlines())
    every = [f"item{i}" for i in range(23)]
    for language in gate_shard.LANGUAGES["mutants"]:
        n = int(plan[f"{language}-of"])
        listed = decoded.load_json(plan[f"{language}-shards"].encode())
        named = decoded.as_array(listed, language)
        read = [
            shard.parse(f"{k}/{n}", "MUTANTS_SHARD")
            for k in (decoded.as_int(k, language) for k in named)
        ]
        assert read == [(k, n) for k in range(1, n + 1)]
        shares = [every[k - 1 :: n] for k in range(1, n + 1)]
        assert sorted(item for share in shares for item in share) == sorted(every)


# A tree that adopts every language the gate mutates, each with a count
# of its own (#3059, #2698).
COUNTED = {"rust": 2, "go": 3, "python": 2, "typescript": 5}
ADOPTING = {
    "mise.toml": THREE,
    ".cargo/mutants.toml": "",
    ".gomuignore": "",
    "setup.cfg": "[mutmut]\nsource_paths = src/\n",
    "stryker.config.json": "{}",
    "README.md": "words\n",
    "src/lib.rs": "one\n",
    "src/a.go": "one\n",
    "src/a.py": "one\n",
    "src/a.ts": "one\n",
}


class Changed:
    """An adopting tree whose HEAD holds one change since origin/main."""

    def __init__(self, gate: Gate, track: support.Track, *, env: support.Env) -> None:
        """Commit the adopting tree as origin/main's tip."""
        self.gate = gate
        self.track = track
        self.env = env
        gate.plant(ADOPTING, track)
        gate.count("[mutants]\nrust = 2\ngo = 3\npython = 2\ntypescript = 5\n")
        self.git("commit", "-q", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.gate.tree, env=self.env(), check=True)

    def commit(self, files: dict[str, str]) -> None:
        """Commit the change."""
        self.gate.plant(files, self.track)
        self.git("commit", "-q", "-m", "change")

    def on(self, name: str) -> None:
        """Name the event, a pull request's file with it."""
        event = self.gate.bin / "event.json"
        event.write_text('{"pull_request": {"base": {"ref": "main"}}}')
        self.gate.monkeypatch.setenv("GITHUB_EVENT_NAME", name)
        self.gate.monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))


@pytest.fixture
def changed(gate: Gate, track: support.Track, env: support.Env) -> Changed:
    """Give each row its own adopting tree.

    Returns:
        The row's Changed.

    """
    return Changed(gate, track, env=env)


def planned(counts: dict[str, int]) -> list[str]:
    """Spell the mutation plan of some counts, in the plan's order.

    Returns:
        The lines for GITHUB_OUTPUT, the test leg's slot last.

    """
    every = {name: counts.get(name, 0) for name in COUNTED}
    lines = [
        line
        for name, n in every.items()
        for line in (f"{name}-shards={[*range(1, n + 1)]}", f"{name}-of={n}")
    ]
    return [*lines, "test-slot=test-test:py-1"]


@pytest.mark.parametrize("language", COUNTED)
def test_a_pull_request_touching_none_of_a_language_plans_no_runner(
    language: str, changed: Changed, runner: Runner
) -> None:
    """A Markdown file alone: `[]` and 0, though the tree adopts it (#3059)."""
    changed.commit({"README.md": "other words\n"})
    changed.on("pull_request")
    assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
    said = runner.outputs().splitlines()
    assert [line for line in said if line.startswith(f"{language}-")] == [
        f"{language}-shards=[]",
        f"{language}-of=0",
    ]


@pytest.mark.parametrize(
    ("change", "language"),
    [
        ({"src/lib.rs": "one\ntwo\n"}, "rust"),
        ({"src/a.go": "one\ntwo\n"}, "go"),
        ({"src/a.py": "def one(): ...\n"}, "python"),
        ({"src/a.ts": "one\ntwo\n"}, "typescript"),
    ],
    ids=["rust", "go", "python", "typescript"],
)
def test_a_pull_request_touching_a_language_plans_its_count(
    change: dict[str, str],
    language: str,
    changed: Changed,
    runner: Runner,
) -> None:
    """The language's own count, and the other languages none.

    One line or one function is enough: the listing job says how many of
    them start (#3175, #3176, #3829).
    """
    changed.commit(change)
    changed.on("pull_request")
    assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
    want = planned({language: COUNTED[language]})
    assert runner.outputs().splitlines() == want


@pytest.mark.parametrize("event", ["push", "merge_group", "schedule"])
def test_any_other_event_plans_every_count(
    event: str, changed: Changed, runner: Runner
) -> None:
    """The change is not read: every count, as repo-mutants.yml takes it."""
    changed.commit({"README.md": "other words\n"})
    changed.on(event)
    assert launcher.ended(lambda: gate_shard.main(["plan", "mutants"])) == 0
    assert runner.outputs().splitlines() == planned(COUNTED)


def test_a_pull_requests_deep_tests_plan_reads_no_change(
    changed: Changed, runner: Runner
) -> None:
    """Only mutation is planned from a change: the other leg keeps its counts."""
    changed.commit({"README.md": "other words\n"})
    changed.on("pull_request")
    assert launcher.ended(lambda: gate_shard.main(["plan", "deep-tests"])) == 0
    assert runner.outputs().splitlines() == DEEP_TESTS_PLAN


@pytest.mark.parametrize("command", [["plan"], ["plan", "mutants"]])
def test_a_refused_variable_reds_the_plan_by_name(
    command: list[str],
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every defect of the variable is a finding, and exit 1."""
    as_task("plan")
    gate.plant({"mise.toml": THREE}, track)
    gate.count("lint = 0\n")
    assert launcher.ended(lambda: gate_shard.main(command)) == 1
    assert capfd.readouterr().err == (
        "plan: GATE_SHARDS: lint = 0 is not from 1 to the canon's ceiling, 128\n"
    )


def test_an_unsharded_union_with_no_report_is_whole(
    gate: Gate, track: support.Track, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing sharded, nothing reported: every share is whole."""
    gate.plant({"mise.toml": THREE}, track)
    gate.planned()
    assert (
        launcher.ended(lambda: gate_shard.main(["union", str(tmp_path / "reports")]))
        == 0
    )
    assert capfd.readouterr().out == (
        "shard: every shard's share is its whole population: none sharded\n"
    )


# A `test` of one run line, beside a build.
ONE = """
[tasks.test]
run = "echo test"

[tasks.build]
run = "echo build"
"""
# THREE's first test task on two shards.
# A job no row is laid out for.
NO_ROWS = '{"include":[]}'
PY_ON_TWO = '[test]\n"test:py" = 2\n'


def test_a_sharded_task_that_reported_nothing_is_red(
    gate: Gate,
    track: support.Track,
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """test:py on two shards, no report: named, exit 1."""
    as_task("union")
    gate.plant({"mise.toml": THREE}, track)
    gate.planned(PY_ON_TWO)
    assert (
        launcher.ended(lambda: gate_shard.main(["union", str(tmp_path / "reports")]))
        == 1
    )
    assert capfd.readouterr().err == (
        f"union: {X64}: test:py: planned on 2 shards, and no shard reported what it"
        " ran: its command runs no runner that takes a share\n"
    )


def ran(reports: Path, k: int, runner: str, units: list[str], *, timed: bool) -> None:
    """Write shard k of 2 of test:py's report, and its time report if timed.

    `reports` is the shard's platform's own directory (#2932).
    """
    reports.mkdir(parents=True, exist_ok=True)
    stem = f"test-py.{k}-of-2.{shard.slug(runner)}.1"
    body = {
        "task": "test:py",
        "runner": runner,
        "scope": "",
        "shard": k,
        "of": 2,
        "population": ["a", "b"],
        "ran": units,
    }
    (reports / f"{stem}{shard.RAN}").write_text(json.dumps(body))
    if timed:
        (reports / f"{stem}{shard_times.FORMATS[runner][0]}").write_text("{}")


@pytest.mark.parametrize("runner", sorted(shard_times.FORMATS))
def test_a_shard_that_ran_and_left_no_times_is_red(
    runner: str,
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every runner: a shard that ran a unit owes its time report, by name.

    The union is whole, and still exit 1.
    """
    as_task("union")
    gate.plant({"mise.toml": THREE}, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    ran(reports / X64, 1, runner, ["a"], timed=False)
    ran(reports / X64, 2, runner, ["b"], timed=True)
    assert launcher.ended(lambda: gate_shard.main(["union", str(reports)])) == 1
    suffix = shard_times.FORMATS[runner][0]
    said = (
        f"union: {X64}: test:py: shard 1 of 2 ran {runner} and left no time report"
        f" ({suffix}) beside its report\n"
    )
    assert capfd.readouterr() == (
        "shard: every shard's share is its whole population: test:py\n",
        said,
    )


@pytest.mark.parametrize(
    ("runner", "units"),
    [
        pytest.param("pytest", [], id="dealt-nothing"),
        pytest.param("make", ["a"], id="no-time-report-format"),
    ],
)
def test_a_shard_that_owes_no_times_passes_without_them(
    runner: str,
    units: list[str],
    gate: Gate,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A shard dealt nothing ran `true`; a runner with no time report owes none."""
    gate.plant({"mise.toml": THREE}, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    ran(reports / X64, 1, runner, units, timed=False)
    ran(
        reports / X64,
        2,
        runner,
        sorted({"a", "b"} - set(units)),
        timed=runner in shard_times.FORMATS,
    )
    assert launcher.ended(lambda: gate_shard.main(["union", str(reports)])) == 0
    assert capfd.readouterr() == (
        "shard: every shard's share is its whole population: test:py\n",
        "",
    )


@pytest.mark.parametrize(
    ("runner", "units"),
    [
        pytest.param("pytest", [], id="dealt-nothing"),
        pytest.param("make", ["a"], id="no-time-report-format"),
    ],
)
def test_a_shard_that_owes_no_times_hides_no_later_one(
    runner: str, units: list[str], tmp_path: Path
) -> None:
    """Shard 1 owes no time report; shard 2, read after it, does."""
    ran(tmp_path, 1, runner, units, timed=False)
    ran(tmp_path, 2, "pytest", ["b"], timed=False)
    assert gate_shard.untimed(tmp_path) == [
        (
            "test:py: shard 2 of 2 ran pytest and left no time report (.pytest.xml)"
            " beside its report"
        )
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[]", " is not an object"),
        ('{"runner": 1}', ": runner is not a string"),
        ('{"runner": "pytest", "ran": "a"}', ": ran is not a list"),
        ('{"runner": "pytest", "ran": ["a"]}', ": task is not a string"),
        (
            '{"runner": "pytest", "ran": ["a"], "task": "t"}',
            ": shard is not an integer",
        ),
        (
            '{"runner": "pytest", "ran": ["a"], "task": "t", "shard": 1}',
            ": of is not an integer",
        ),
    ],
    ids=["the report", "runner", "ran", "task", "shard", "of"],
)
def test_a_report_off_its_shape_is_named(text: str, error: str, tmp_path: Path) -> None:
    """A shard's report with a wrong field is refused by its file and field."""
    path = tmp_path / f"x{shard.RAN}"
    path.write_text(text)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_shard.untimed(tmp_path)
    assert str(caught.value) == f"{path}{error}"


def test_a_report_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """A shard's report that is not JSON, named by its path (#3116)."""
    path = tmp_path / f"x{shard.RAN}"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_shard.untimed(tmp_path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


TWO = {"mise.toml": THREE, gate_table.FILE: BOTH}


def test_two_platforms_of_the_same_shards_are_each_whole(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every platform runs every shard: no unit is counted as run twice (#2932)."""
    gate.plant(TWO, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    for platform in (X64, ARM):
        ran(reports / platform, 1, "pytest", ["a"], timed=True)
        ran(reports / platform, 2, "pytest", ["b"], timed=True)
    assert launcher.ended(lambda: gate_shard.main(["union", str(reports)])) == 0
    said = "shard: every shard's share is its whole population: test:py\n"
    assert capfd.readouterr() == (said * 2, "")


def test_a_build_row_owes_no_report(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both shards of a packed task reported: whole, its build no part of it (#3384)."""
    gate.plant({"mise.toml": THREE, **CRATE}, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    ran(reports / X64, 1, "nextest", ["a"], timed=True)
    ran(reports / X64, 2, "nextest", ["b"], timed=True)
    assert launcher.ended(lambda: gate_shard.main(["union", str(reports)])) == 0
    said = "shard: every shard's share is its whole population: test:py\n"
    assert capfd.readouterr() == (said, "")


def test_a_shard_missing_on_one_platform_is_red_there(
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The other platform's report of the same shard does not stand in for it."""
    as_task("union")
    gate.plant(TWO, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    ran(reports / X64, 1, "pytest", ["a"], timed=True)
    ran(reports / X64, 2, "pytest", ["b"], timed=True)
    ran(reports / ARM, 1, "pytest", ["a"], timed=True)
    assert launcher.ended(lambda: gate_shard.main(["union", str(reports)])) == 1
    assert capfd.readouterr().err == (
        f"union: {ARM}: test:py: pytest: shard(s) 2 of 2 reported nothing\n"
        f"union: {ARM}: test:py: pytest: ran on no shard: b\n"
    )


def test_every_platforms_defects_are_refused_together(
    gate: Gate, track: support.Track
) -> None:
    """No times on one platform, no shard 2 on the other: one group, each named."""
    gate.plant(TWO, track)
    gate.planned(PY_ON_TWO)
    reports = gate.tree.parent / "reports"
    ran(reports / X64, 1, "pytest", ["a"], timed=False)
    ran(reports / X64, 2, "pytest", ["b"], timed=True)
    ran(reports / ARM, 1, "pytest", ["a"], timed=True)
    with pytest.RaisesGroup(*(findings.RefusedError,) * 3) as caught:
        gate_shard.union(str(reports))
    assert caught.value.message == "the shards' reports"
    assert [str(refusal) for refusal in caught.value.exceptions] == [
        (
            f"{X64}: test:py: shard 1 of 2 ran pytest and left no time report"
            " (.pytest.xml) beside its report"
        ),
        f"{ARM}: test:py: pytest: shard(s) 2 of 2 reported nothing",
        f"{ARM}: test:py: pytest: ran on no shard: b",
    ]


@pytest.mark.parametrize("since", ["", "[test]\ntest = 1\n"], ids=["none", "another"])
def test_the_union_holds_the_rows_it_is_handed(
    since: str,
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`test` planned on two shards, neither reported: red, not whole (#3245).

    What the variable says by then, nothing or another count, is not read.
    """
    as_task("union")
    gate.plant({"mise.toml": ONE}, track)
    gate.planned("[test]\ntest = 2\n")
    gate.count(since)
    reports = str(gate.tree.parent / "reports")
    assert launcher.ended(lambda: gate_shard.main(["union", reports])) == 1
    assert capfd.readouterr().err == (
        f"union: {X64}: test: planned on 2 shards, and no shard reported what it"
        " ran: its command runs no runner that takes a share\n"
    )


@pytest.mark.parametrize(
    ("handed", "error"),
    [
        ("[", "Expecting value: line 1 column 2 (char 1)"),
        ("[]", "the matrix is not an object"),
        ("{}", "include is not a list"),
        ('{"include": [1]}', "a row is not an object"),
        ('{"include": [{}]}', "a row's leg is not a string"),
        ('{"include": [{"leg": "test"}]}', "a row's platform is not a string"),
        (
            '{"include": [{"leg": "test", "platform": "p"}]}',
            "a row's task is not a string",
        ),
        (
            '{"include": [{"leg": "test", "platform": "p", "task": "t", "of": "2"}]}',
            "a row's of is not an integer",
        ),
        (
            '{"include": [{"leg": "test", "platform": "p", "task": "t", "of": 0}]}',
            "a row's of is 0, no count of shards",
        ),
    ],
    ids=[
        "no document",
        "no matrix",
        "no rows",
        "no row",
        "no leg",
        "no platform",
        "no task",
        "no number",
        "no shard",
    ],
)
def test_rows_that_are_no_plan_are_refused(
    handed: str, error: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The coverage job is handed no plan's output: refused, never whole."""
    monkeypatch.setenv(gate_shard.ROWS, handed)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_shard.union("reports")
    assert (caught.value.subject, str(caught.value)) == ("ORG_GATE_ROWS", error)


def test_a_union_handed_no_rows_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset, and empty as a workflow hands an absent output: said, never whole."""
    said: list[str] = []
    monkeypatch.delenv(gate_shard.ROWS, raising=False)
    for _ in ("unset", "empty"):
        with pytest.raises(findings.RefusedError, match=r".") as caught:
            gate_shard.union("reports")
        said.append(str(caught.value))
        monkeypatch.setenv(gate_shard.ROWS, "")
    assert said == ["ORG_GATE_ROWS is not set: the plan job's rows output"] * 2


@pytest.mark.parametrize(
    "argv",
    [["run", "test", "ci:test", "1", "1", "true"], ["build", "test:a", "true"]],
    ids=["a row", "a build"],
)
def test_no_mise_on_path_is_named(
    argv: list[str],
    gate: Gate,
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A row cannot run without mise: one finding under the task, exit 1."""
    as_task("gate")
    gate.monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert launcher.ended(lambda: gate_shard.main(argv)) == 1
    assert capfd.readouterr().err == "gate: mise is not on PATH\n"


def test_an_unsplit_leg_runs_its_ci_task(gate: Gate, track: support.Track) -> None:
    """`ci:test` 1/1 is one `mise run ci:test`, no shard handed over."""
    gate.plant({"mise.toml": THREE}, track)
    failed = 3
    gate.answer(failed)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "ci:test", "1", "1", "true"])
        )
        == failed
    )
    assert gate.calls() == ["|run ci:test"]


def test_a_clippy_row_runs_its_task_alone(gate: Gate, track: support.Track) -> None:
    """One `mise run`, no lint dealt, and its status the row's (#3361)."""
    gate.plant({"mise.toml": LINTS}, track)
    failed = 3
    gate.answer(failed)
    row = ["run", "lint", "lint-platform:rust", "1", "1", "true"]
    assert launcher.ended(lambda: gate_shard.main(row)) == failed
    assert gate.calls() == ["|run lint-platform:rust"]


LINTS = """
[tasks."lint:a"]
run = "echo a"

[tasks."lint:b"]
run = "echo b"

[tasks."lint:c"]
run = "echo c"
"""


def test_a_lint_shard_runs_its_hand_side_by_side(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Shard 1 of 2 runs the repository's as one `mise run`, joined by `:::`."""
    gate.belt()
    gate.plant({"mise.toml": LINTS}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "lint", "ci:lint", "1", "2", "true"])
        )
        == 0
    )
    assert capfd.readouterr().out == "gate_shard: lint 1/2, own: 2: lint:a lint:c\n"
    assert gate.calls() == ["|run lint:a ::: lint:c"]


def test_an_empty_lint_hand_runs_nothing(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Shard 4 of 4 over three lints holds none: said, exit 0, no run."""
    gate.belt()
    gate.plant({"mise.toml": LINTS}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "lint", "ci:lint", "4", "4", "false"])
        )
        == 0
    )
    assert capfd.readouterr().out == "gate_shard: lint 4/4, own: 0: \n"
    assert gate.calls() == []


def test_the_deal_prints_every_hand(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """`deal 2` prints each shard's lints, shard 1 first."""
    gate.belt()
    gate.plant({"mise.toml": LINTS}, track)
    assert launcher.ended(lambda: gate_shard.main(["deal", "2"])) == 0
    assert capfd.readouterr().out == "lint 1/2: lint:a lint:c\nlint 2/2: lint:b\n"


# Three lints that build, `mise_env` naming one environment and several.
BUILDING = """
[tasks."lint:a"]
run = "echo a"

[tasks."lint:g"]
mise_env = "go"
run = "echo g"

[tasks."lint:m"]
mise_env = "rust"
run = "echo m"

[tasks."lint:py"]
mise_env = "python"
run = "echo py"

[tasks."lint:r"]
mise_env = "rust,pgrx"
run = "echo r"
"""


def slots(shards: int, runner: Runner) -> list[dict[str, str]]:
    """Ask the deal for each shard's cache slots, as the workflow reads them.

    Returns:
        Each shard's slot by cache, shard 1 first.

    """
    said: list[dict[str, str]] = []
    for k in range(1, shards + 1):
        argv = ["deal", str(shards), str(k)]
        assert launcher.ended(partial(gate_shard.main, argv)) == 0
        lines = runner.outputs().splitlines()
        said.append(dict(line.split("=", 1) for line in lines))
    return said


def digest(names: str) -> str:
    """Digest lints' names, one a line.

    Returns:
        The sha256, in hex.

    """
    return hashlib.sha256(names.encode()).hexdigest()


def test_the_lints_that_build_are_dealt_before_the_rest(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each naming `go` or `rust` to a shard in turn, the others after (#3465)."""
    gate.belt()
    gate.plant({"mise.toml": BUILDING}, track)
    assert launcher.ended(lambda: gate_shard.main(["deal", "2"])) == 0
    assert capfd.readouterr().out == (
        "lint 1/2: lint:g lint:py lint:r\nlint 2/2: lint:a lint:m\n"
    )


def test_a_shards_slots_name_its_building_lints(
    gate: Gate, track: support.Track, runner: Runner
) -> None:
    """The plan's slot, and the digest of each cache's lints there.

    A language's are those that build in it, and the tools' every one that
    builds. Of nothing where none does; an unsharded leg holds them all.
    """
    gate.belt()
    gate.plant({"mise.toml": BUILDING}, track)
    assert slots(1, runner) == [
        {
            "go": f"lint-{digest('lint:g')}",
            "rust": f"lint-{digest('lint:m\nlint:r')}",
            "tools": f"lint-{digest('lint:g\nlint:m\nlint:r')}",
        }
    ]
    assert slots(2, runner) == [
        {
            "go": f"lint-1-{digest('lint:g')}",
            "rust": f"lint-1-{digest('lint:r')}",
            "tools": f"lint-1-{digest('lint:g\nlint:r')}",
        },
        {
            "go": f"lint-2-{digest('')}",
            "rust": f"lint-2-{digest('lint:m')}",
            "tools": f"lint-2-{digest('lint:m')}",
        },
    ]


@pytest.mark.parametrize(
    ("named", "moved"),
    [
        pytest.param("rust", {"rust", "tools"}, id="rust"),
        pytest.param("go", {"go", "tools"}, id="go"),
        pytest.param("rust,fuzz", {"rust", "tools"}, id="rust and fuzz"),
        pytest.param("rust,pgrx", {"rust", "tools"}, id="rust and pgrx"),
    ],
)
def test_a_shards_key_digest_changes_when_its_building_lints_change(
    named: str,
    moved: set[str],
    gate: Gate,
    track: support.Track,
    runner: Runner,
) -> None:
    """One more lint that builds joins shard 2: its keys alone change (#3465).

    They are its language's and the tools'.
    """
    gate.belt()
    gate.plant({"mise.toml": BUILDING}, track)
    before = slots(2, runner)
    more = f'[tasks."lint:s"]\nmise_env = "{named}"\nrun = "echo s"\n'
    gate.plant({"mise.toml": BUILDING + more}, track)
    after = slots(2, runner)
    assert after[0] == before[0]
    assert {key for key in after[1] if after[1][key] != before[1][key]} == moved


def test_a_shards_key_digests_stand_when_another_lint_moves(
    gate: Gate,
    track: support.Track,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The times swap lint:a and lint:py between the shards; no key changes (#3465)."""
    gate.belt()
    gate.plant({"mise.toml": BUILDING}, track)
    before = slots(2, runner)
    hands: list[str] = []
    for a, py in ((9.0, 1.0), (1.0, 9.0)):
        times = tmp_path / "shard-times.json"
        kept = {"ci:lint": {"lint:a": a, "lint:py": py, "lint:m": 5.0}}
        kept["ci:lint"] |= {"lint:g": 1.0, "lint:r": 1.0}
        times.write_text(json.dumps(kept))
        gate.monkeypatch.setenv("ORG_SHARD_TIMES", str(times))
        assert launcher.ended(lambda: gate_shard.main(["deal", "2"])) == 0
        hands.append(capfd.readouterr().out)
        assert slots(2, runner) == before
    assert hands == [
        "lint 1/2: lint:a lint:g lint:r\nlint 2/2: lint:m lint:py\n",
        "lint 1/2: lint:g lint:py lint:r\nlint 2/2: lint:a lint:m\n",
    ]


def test_lints_are_dealt_by_measured_times(
    gate: Gate,
    track: support.Track,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A lint that took half the total sits alone on its shard (#2664).

    The times are the default branch's, as ORG_SHARD_TIMES names them;
    a deal blind to them puts lint:a beside lint:c.
    """
    gate.belt()
    gate.plant({"mise.toml": LINTS}, track)
    times = tmp_path / "shard-times.json"
    kept: dict[str, dict[str, float]] = {
        "ci:lint": {"lint:a": 30.0, "lint:b": 20.0, "lint:c": 10.0}
    }
    times.write_text(json.dumps(kept))
    # The variable ci.yml's gate step names the restored file in.
    monkeypatch.setenv("ORG_SHARD_TIMES", str(times))
    assert launcher.ended(lambda: gate_shard.main(["deal", "2"])) == 0
    assert capfd.readouterr().out == "lint 1/2: lint:a\nlint 2/2: lint:b lint:c\n"


def test_a_lint_shard_records_each_lints_time(
    gate: Gate, track: support.Track, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recording row asks mise for its report, in the reports directory."""
    gate.belt()
    gate.plant({"mise.toml": LINTS}, track)
    monkeypatch.setenv(shard.REPORTS, str(tmp_path / "reports"))
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "lint", "ci:lint", "2", "2", "false"])
        )
        == 0
    )
    report = tmp_path / "reports" / "own" / "lint-2-of-2.json"
    assert gate.calls() == [f"|run --report-file {report} lint:b"]


# A belt of three lints, one of them of the repository's toolchain.
BELT = {
    "lint/dco": "",
    "lint/python": '#MISE mise_env="python"\n',
    "lint/rust": f'#MISE mise_env="rust"\n{mise_config.TOOLCHAIN}\n',
    "test/pgrx": "",
}


def test_a_lint_row_runs_its_hand_in_two_starts(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """The lints of the belt's own tools, then the others, dealt as one (#3550).

    An environment named or not: the marker in the task's file decides.
    """
    gate.belt(BELT)
    gate.plant({"mise.toml": LINTS}, track)
    assert launcher.ended(lambda: gate_shard.main(["belt-lints", "1", "1"])) == 0
    assert gate.calls() == ["|run lint:dco ::: lint:python"]
    argv = ["run", "lint", "ci:lint", "1", "1", "true"]
    assert launcher.ended(lambda: gate_shard.main(argv)) == 0
    rest = "|run lint:a ::: lint:b ::: lint:c ::: lint:rust"
    assert gate.calls() == [rest, "|run lint:dco ::: lint:python"]
    assert capfd.readouterr().out == (
        "gate_shard: lint 1/1, belt: 2: lint:dco lint:python\n"
        "gate_shard: lint 1/1, own: 4: lint:a lint:b lint:c lint:rust\n"
    )


def test_the_two_starts_of_every_shard_are_the_whole_leg(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """No lint is in none, and none in two: each shard runs what it was dealt."""
    gate.belt(BELT)
    gate.plant({"mise.toml": LINTS}, track)
    hands = gate_shard.hands(gate_shard.lint_tasks(), 3)
    for k, hand in zip(("1", "2", "3"), hands, strict=True):
        before = " ".join(gate.calls())
        rest = ["run", "lint", "ci:lint", k, "3", "false"]
        for argv in (["belt-lints", k, "3"], rest):
            assert launcher.ended(partial(gate_shard.main, argv)) == 0
        after = " ".join(gate.calls())
        assert [n for n in hand if n in before or n not in after] == []
    ran = re.findall(r"lint:\w+", " ".join(gate.calls()))
    assert sorted(ran) == [
        f"lint:{name}" for name in ("a", "b", "c", "dco", "python", "rust")
    ]
    assert capfd.readouterr().err == ""


def test_the_belts_lints_start_with_no_word_from_mise(
    gate: Gate, track: support.Track
) -> None:
    """To list a repository's tasks mise runs what its config says (#3550)."""
    gate.belt(BELT)
    gate.plant({"mise.toml": LINTS}, track)
    (gate.bin / "ls-status").touch()
    failed = 3
    gate.answer(failed)
    assert launcher.ended(lambda: gate_shard.main(["belt-lints", "1", "1"])) == failed
    assert launcher.ended(lambda: gate_shard.main(["deal", "1", "1"])) == 0
    assert gate.calls() == ["|run lint:dco ::: lint:python"]


def test_the_lint_that_asks_mise_is_the_last_of_the_belts(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A start of its own when the others have ended, and none where one is red."""
    gate.belt(BELT | {"lint/toolbelt-lock": ""})
    gate.plant({"mise.toml": LINTS}, track)
    assert launcher.ended(lambda: gate_shard.main(["belt-lints", "1", "1"])) == 0
    both = ["|run lint:dco ::: lint:python", "|run lint:toolbelt-lock"]
    assert gate.calls() == both
    assert capfd.readouterr().out == (
        "gate_shard: lint 1/1, belt: 2: lint:dco lint:python\n"
        "gate_shard: lint 1/1, last: 1: lint:toolbelt-lock\n"
    )
    failed = 3
    gate.answer(failed)
    assert launcher.ended(lambda: gate_shard.main(["belt-lints", "1", "1"])) == failed
    assert gate.calls() == sorted([*both, both[0]])


WHERE = (
    "the plan reads a repository's tasks from mise.toml and mise-tasks/ alone, so"
    " define the task there"
)


@pytest.mark.parametrize(
    ("listed", "lines"),
    [
        (
            {"lint:x": {"source": "/repo/.config/mise/conf.d/x.toml"}},
            [
                (
                    "mise lists lint:x, from /repo/.config/mise/conf.d/x.toml, and the"
                    " plan of the lint leg does not have it"
                )
            ],
        ),
        (
            {"audit:x": {"source": "/repo/mise.rust.toml"}},
            [
                (
                    "mise lists audit:x, from /repo/mise.rust.toml, and the plan of"
                    " the lint leg does not have it"
                )
            ],
        ),
        (
            {"lint:b": None},
            ["the plan of the lint leg has lint:b, and mise does not list it"],
        ),
        ({"test:x": {"source": "/repo/mise.rust.toml"}}, []),
    ],
    ids=["one more", "an audit more", "one fewer", "no lint"],
)
@pytest.mark.parametrize("shard", ["1", "9"])
def test_every_shard_holds_its_deal_to_mise_before_it_starts_one(
    listed: dict[str, Task | None],
    lines: list[str],
    shard: str,
    gate: Gate,
    track: support.Track,
) -> None:
    """Red by the task's name and source, in a shard dealt nothing too (#3550)."""
    gate.belt(BELT)
    gate.plant({"mise.toml": LINTS}, track)
    tasks = {**gate.listing(), **listed}
    gate.tell({name: task for name, task in tasks.items() if task is not None})
    argv = ["run", "lint", "ci:lint", shard, "9", "true"]
    if not lines:
        assert gate_shard.main(argv) == 0
        return
    with pytest.RaisesGroup(findings.RefusedError) as refused:
        gate_shard.main(argv)
    said = [str(each) for each in refused.value.exceptions]
    assert said == [f"{line}: {WHERE}" for line in lines]
    assert gate.calls() == []


PROPERTIES = """
[tasks."ci:properties"]
depends = ["test:python-properties", "prop:a"]

[tasks."test:python-properties"]
run = "echo py"

[tasks."prop:a"]
run = "echo a"
"""


def test_mise_agrees_on_a_pattern_dependency(gate: Gate, track: support.Track) -> None:
    """`depends = "test:*"` reached in mise's listing as in the plan's."""
    config = '[tasks.test]\ndepends = "test:*"\n'
    tasks = '[tasks."test:a"]\nrun = "a"\n[tasks."test:b"]\nrun = "b"\n'
    gate.plant({"mise.toml": config + tasks}, track)
    # The belt's tasks are listed too: test:pgrx matches the pattern.
    every = mise_config.task_table(["mise.toml"], gate.tree)
    assert gate_shard.held("test", every) == []


def test_mise_agrees_on_a_task_that_does_not_apply(
    gate: Gate, track: support.Track
) -> None:
    """No prop_*.py tracked: the property task is in neither list."""
    gate.plant({"mise.toml": PROPERTIES}, track)
    every = mise_config.task_table(["mise.toml"], gate.tree)
    assert gate_shard.held("properties", every) == []


def test_a_side_that_reads_no_task_has_every_other_named(
    gate: Gate, track: support.Track
) -> None:
    """Each task the plan has and mise does not, in the plan's order."""
    gate.plant({"mise.toml": THREE}, track)
    assert gate_shard.held("test", {}) == [
        f"the plan of the test leg has {name}, and mise does not list it: {WHERE}"
        for name in ("test:py", "test:rs", "test:ts")
    ]


def test_a_task_the_plan_did_not_read_is_named_with_its_source(
    gate: Gate, track: support.Track
) -> None:
    """Mise lists a test:x of a config the plan does not read: where it is."""
    config = '[tasks.test]\ndepends = ["test:a", "test:x"]\n'
    gate.plant(
        {
            "mise.toml": f'{config}[tasks."test:a"]\nrun = "a"\n',
            "mise/config.toml": '[tasks."test:x"]\nrun = "x"\n',
        },
        track,
    )
    listed: dict[str, Task] = {
        "test": {"depends": ["test:a", "test:x"]},
        "test:a": {"run": "a"},
        "test:x": {"run": "x", "source": "/repo/mise/config.toml"},
    }
    assert gate_shard.held("test", listed) == [
        (
            "mise lists test:x, from /repo/mise/config.toml, and the plan of the test"
            f" leg does not have it: {WHERE}"
        )
    ]


def test_the_first_test_row_runs_test_pgrx_beside_its_task(
    gate: Gate, track: support.Track
) -> None:
    """test:py 1/1 is the first row: held, then run with test:pgrx, no build."""
    gate.plant({"mise.toml": THREE}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:py", "1", "1", "true"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run test:py ::: test:pgrx"]


@pytest.mark.parametrize(
    ("first", "ran"),
    [("true", "run test:py ::: test:pgrx"), ("false", "run test:py")],
)
def test_the_build_row_runs_its_task_under_no_shards_name(
    first: str, ran: str, gate: Gate, track: support.Track
) -> None:
    """What tells it from a packed task's one row, which is 1/1 (#4014)."""
    gate.plant({"mise.toml": THREE}, track)
    gate.monkeypatch.setenv(shard.VARIABLE, "1/1")
    argv = ["build", "test:py", first]
    assert launcher.ended(lambda: gate_shard.main(argv)) == 0
    assert gate.calls() == [f"|{ran}"]


def test_a_later_row_runs_its_task_alone(gate: Gate, track: support.Track) -> None:
    """test:ts is not the first row: its task alone, its shard handed over."""
    gate.plant({"mise.toml": THREE}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run test:ts"]


def test_a_first_row_mise_disagrees_with_is_red(
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mise lists no test:ts: the plan's closure and mise's differ, nothing run."""
    as_task("gate")
    gate.plant({"mise.toml": THREE}, track)
    tasks = mise_config.task_table(["mise.toml"], gate.tree)
    del tasks["test:ts"]
    gate.tell(tasks)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:py", "1", "1", "true"])
        )
        == 1
    )
    assert capfd.readouterr().err == (
        "gate: the plan of the test leg has test:ts, and mise does not list it:"
        f" {WHERE}\n"
    )
    with pytest.RaisesGroup(findings.RefusedError) as caught:
        gate_shard.run_row("test", "test:py", "1/1", first=True)
    assert caught.value.message == "the plan and mise disagree"
    assert gate.calls() == []


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["run", "test", "test:py", "1", "1", "true"], id="first test row"),
        pytest.param(["run", "lint", "ci:lint", "1", "2", "true"], id="lint shard"),
    ],
)
def test_a_mise_that_cannot_list_is_red_by_its_words(
    argv: list[str],
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A mise that cannot list tasks is red in its words; nothing runs."""
    as_task("gate")
    gate.plant({"mise.toml": THREE + LINTS}, track)
    (gate.bin / "ls-status").touch()
    assert launcher.ended(lambda: gate_shard.main(argv)) == 1
    out, err = capfd.readouterr()
    assert (out, err) == (
        "",
        "gate: 'mise tasks ls --hidden --json' failed (exit 1): mise ERROR no config\n",
    )
    assert gate.calls() == []


def test_tests_own_first_row_runs_beside_build_and_test_pgrx(
    gate: Gate, track: support.Track
) -> None:
    """`test`'s run line skips its depends, beside a run of build and test:pgrx."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test", "1", "1", "true"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run --skip-deps test", "1/1|run build ::: test:pgrx"]


def test_a_first_row_holds_the_closure_with_no_variable(
    gate: Gate,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`test` on two shards, each row run as planned, no count handed (#3245).

    The first holds the plan to mise and runs `build` and test:pgrx; the
    second does neither. Where mise lists no `test`, the first is red.
    """
    as_task("gate")
    gate.plant({"mise.toml": ONE}, track)
    rows = [r for r in gate.planned("[test]\ntest = 2\n") if r["leg"] == "test"]
    first, second = (
        ["run", "test", "test", str(r["shard"]), "2", json.dumps(r["first"])]
        for r in rows
    )
    assert launcher.ended(lambda: gate_shard.main(first)) == 0
    assert launcher.ended(lambda: gate_shard.main(second)) == 0
    calls = [
        "1/2|run --skip-deps test",
        "1/2|run build ::: test:pgrx",
        "2/2|run --skip-deps test",
    ]
    assert gate.calls() == calls
    gate.tell({})
    assert launcher.ended(lambda: gate_shard.main(first)) == 1
    assert capfd.readouterr().err.startswith(
        "gate: the plan of the test leg has test, and mise does not list it: "
    )
    assert gate.calls() == calls


def test_tests_own_later_shard_runs_its_line_alone(
    gate: Gate, track: support.Track
) -> None:
    """Shard 2 of 2 of `test`'s own run line: the line alone, no depends."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test", "2", "2", "false"])
        )
        == 0
    )
    assert gate.calls() == ["2/2|run --skip-deps test"]


def test_side_by_side_runs_report_the_first_failure(
    gate: Gate, track: support.Track
) -> None:
    """Both runs fail: the row's status is the first non-zero one."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    failed = 4
    gate.answer(failed)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test", "1", "1", "true"])
        )
        == failed
    )


def test_a_properties_row_runs_its_task_alone(gate: Gate, track: support.Track) -> None:
    """The properties leg's first row runs no build and no test:pgrx."""
    config = """
[tasks."ci:properties"]
depends = ["prop:a", "prop:b"]

[tasks."prop:a"]
run = "echo a"

[tasks."prop:b"]
run = "echo b"
"""
    gate.plant({"mise.toml": config}, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "properties", "prop:a", "1", "1", "true"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run prop:a"]


def plant_export(gate: Gate, track: support.Track) -> list[tuple[list[str], str, str]]:
    """Plant a Rust tree with a floor, and record the export's calls.

    Returns:
        Each call's argv, and the run directory and planted variable it
        saw; filled as the command runs.

    """
    gate.plant(
        {"mise.toml": THREE, "Cargo.toml": "[package]\n", ".coverage-floor": "90\n"},
        track,
    )
    gate.monkeypatch.setenv("ORG_COVERAGE_RUN", str(gate.tree / "run"))
    gate.monkeypatch.delenv("PLANT_MISE_ENV", raising=False)
    seen: list[tuple[list[str], str, str]] = []

    def export(argv: list[str]) -> int:
        seen.append((
            argv,
            os.environ.get("ORG_COVERAGE_RUN", ""),
            f"{os.environ.get('PLANT_MISE_ENV')} in {os.environ.get('MISE_ENV')}",
        ))
        return int((gate.bin / "export-status").read_text())

    (gate.bin / "export-status").write_text("0\n")
    gate.monkeypatch.setattr(coverage_measure, "main", export)
    return seen


def test_a_measured_rust_row_exports_its_profiles(
    gate: Gate, track: support.Track
) -> None:
    """A test row in a Rust tree with a floor renders its report after.

    In this process, under mise's environment for the tree, put back
    after it.
    """
    seen = plant_export(gate, track)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run test:ts", "|env --json in rust"]
    assert seen == [(["test:ts", "rust-export"], str(gate.bin / "run"), "set in rust")]
    assert "PLANT_MISE_ENV" not in os.environ
    assert "MISE_ENV" not in os.environ


def test_another_platforms_row_keeps_no_report(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Coverage is Linux x64's: the row says so, and asks mise nothing (#3952)."""
    seen = plant_export(gate, track)
    gate.monkeypatch.setenv(coverage_run.PLATFORM, "windows-x64")
    capfd.readouterr()
    assert gate_shard.main(["run", "test", "test:ts", "1", "1", "false"]) == 0
    assert gate.calls() == ["1/1|run test:ts"]
    assert seen == []
    assert capfd.readouterr().out.endswith(
        "gate_shard: test:ts: windows-x64 measured nothing, no report to keep:"
        " coverage is linux-x64's\n"
    )


def test_side_by_side_runs_that_pass_export_after(
    gate: Gate, track: support.Track
) -> None:
    """`test`'s own first row is two runs: both pass, and its report is rendered."""
    seen = plant_export(gate, track)
    gate.plant({"mise.toml": OWN_RUN}, track)
    assert gate_shard.run_row("test", "test", "1/1", first=True) == 0
    assert gate.calls() == [
        "1/1|run --skip-deps test",
        "1/1|run build ::: test:pgrx",
        "|env --json in rust",
    ]
    assert seen == [(["test", "rust-export"], str(gate.bin / "run"), "set in rust")]


def test_a_refused_export_is_written_under_the_rows_task(
    gate: Gate, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Outside mise, the export's refusal names the row's task (#2690).

    It is raised inside the measurement's naming and written after it,
    at the launcher.
    """
    measure = coverage_measure.main
    plant_export(gate, track)
    gate.monkeypatch.setattr(coverage_measure, "main", measure)
    gate.monkeypatch.delenv("MISE_TASK_NAME", raising=False)

    def refusing(label: str, selector: str) -> list[str]:
        assert (label, selector) == ("test:ts", "rust-export")
        msg = "planted export refusal"
        raise findings.RefusedError(msg)

    gate.monkeypatch.setattr(coverage_measure, "selected", refusing)
    capfd.readouterr()
    status = launcher.ended(
        lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
    )
    assert status == 1
    assert capfd.readouterr().err.endswith("test:ts: planted export refusal\n")


def test_a_failed_export_is_the_rows_status(gate: Gate, track: support.Track) -> None:
    """The export's red is the row's."""
    seen = plant_export(gate, track)
    (gate.bin / "export-status").write_text("1\n")
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 1
    )
    assert len(seen) == 1
    assert "PLANT_MISE_ENV" not in os.environ


def test_a_mise_that_gives_no_environment_exports_nothing(
    gate: Gate, track: support.Track
) -> None:
    """`mise env` failing is the row's status, and nothing is measured."""
    seen = plant_export(gate, track)
    failed = 3
    (gate.bin / "env-status").write_text(f"{failed}\n")
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == failed
    )
    assert not seen


@pytest.mark.parametrize(
    ("name", "value"),
    [("", "v"), ("a=b", "v"), ("a\0b", "v"), ("a", "v\0")],
    ids=["no name", "a name with =", "a NUL in a name", "a NUL in a value"],
)
def test_a_variable_no_environment_can_hold_is_refused(
    name: str, value: str, gate: Gate, track: support.Track
) -> None:
    """`mise env --json` answering one: named, and nothing measured."""
    seen = plant_export(gate, track)
    (gate.bin / "env-text").write_text(json.dumps({"OK": "1", name: value}))
    with pytest.raises(findings.RefusedError) as refused:
        gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
    assert str(refused.value) == (
        f"`mise env --json` printed no environment: {name!r} is no variable an"
        " environment can hold"
    )
    assert not seen
    assert "OK" not in os.environ


@pytest.mark.parametrize(
    ("printed", "why"),
    [
        ("[]\n", "the answer is not an object"),
        ("mise\n", "Expecting value: line 1 column 1 (char 0)"),
    ],
    ids=["a list", "no JSON"],
)
def test_an_answer_that_is_no_environment_is_red_by_name(
    printed: str,
    why: str,
    gate: Gate,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`mise env --json` answering anything else: refused, nothing measured."""
    seen = plant_export(gate, track)
    (gate.bin / "env-text").write_text(printed)
    gate.monkeypatch.setenv("MISE_TASK_NAME", "test:ts")
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 1
    )
    assert not seen
    said = f"test:ts: `mise env --json` printed no environment: {why}"
    assert said in capfd.readouterr().err


@pytest.mark.parametrize(
    "files",
    [{"Cargo.toml": "[package]\n"}, {".coverage-floor": "90\n"}],
    ids=["no floor", "no crate"],
)
def test_a_row_with_no_rust_measurement_exports_nothing(
    files: dict[str, str], gate: Gate, track: support.Track
) -> None:
    """A run directory but no tracked crate, or no floor: no export."""
    gate.plant({"mise.toml": THREE, **files}, track)
    gate.monkeypatch.setenv("ORG_COVERAGE_RUN", str(gate.tree / "run"))
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run test:ts"]


def test_a_row_with_no_run_directory_exports_nothing(
    gate: Gate, track: support.Track
) -> None:
    """A tracked crate and a floor, but no ORG_COVERAGE_RUN: no export."""
    gate.plant(
        {"mise.toml": THREE, "Cargo.toml": "[package]\n", ".coverage-floor": "90\n"},
        track,
    )
    gate.monkeypatch.delenv("ORG_COVERAGE_RUN", raising=False)
    assert (
        launcher.ended(
            lambda: gate_shard.main(["run", "test", "test:ts", "1", "1", "false"])
        )
        == 0
    )
    assert gate.calls() == ["1/1|run test:ts"]


def conda_home(base: Path, name: str, *parts: str) -> Path:
    """Make a tool's install, holding the directory `parts` name.

    Returns:
        The install.

    """
    home = base / name
    home.joinpath(*parts).mkdir(parents=True)
    return home


@pytest.mark.parametrize(
    ("row", "runs"),
    [
        (["test", "test", "1", "1", "true"], 2),
        (["test", "test:a", "1", "1", "false"], 1),
        (["lint", "ci:lint", "1", "4", "true"], 1),
    ],
    ids=["the first test row, side by side", "a test row", "a lint row"],
)
def test_a_conda_tools_programs_are_ahead_of_the_rows_path(
    row: list[str], runs: int, gate: Gate, track: support.Track, tmp_path: Path
) -> None:
    """Library/bin of each, in mise's order, where it is a directory (#3400)."""
    gate.belt()
    gate.plant({"mise.toml": OWN_RUN + '[tasks."lint:a"]\nrun = "a"\n'}, track)
    homes = [conda_home(tmp_path, name, "Library", "bin") for name in ("jp2", "ht")]
    gate.tools(conda_jp2=homes[0], conda_ht=homes[1])
    was = os.environ["PATH"]
    assert launcher.ended(lambda: gate_shard.main(["run", *row])) == 0
    ahead = [str(home / "Library" / "bin") for home in homes]
    assert gate.paths() == [os.pathsep.join([*ahead, was])] * runs
    assert os.environ["PATH"] == was


def test_a_conda_tool_its_task_has_yet_to_install_is_ahead_too(
    gate: Gate, track: support.Track, tmp_path: Path
) -> None:
    """Asked of every environment, by a row that starts with nothing (#3460)."""
    gate.plant({"mise.toml": OWN_RUN, "mise.rust.toml": "", "mise.go.toml": ""}, track)
    gate.tools(conda_jp2=tmp_path / "jp2")
    was = os.environ["PATH"]
    argv = ["run", "test", "test:a", "1", "1", "false"]
    assert launcher.ended(lambda: gate_shard.main(argv)) == 0
    ahead = str(tmp_path / "jp2" / "Library" / "bin")
    assert gate.paths() == [os.pathsep.join([ahead, was])]
    assert (gate.bin / "asked-of").read_text() == "go,rust\n"


def test_the_tools_are_asked_for_once_in_the_tasks_environment(
    gate: Gate, track: support.Track
) -> None:
    """Two runs side by side, and one question, with the row's shard in it."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    argv = ["run", "test", "test", "1", "1", "true"]
    assert launcher.ended(lambda: gate_shard.main(argv)) == 0
    assert (gate.bin / "asked").read_text() == "1/1\n"
    assert len(gate.paths()) == 2


@pytest.mark.parametrize(
    ("tool", "parts"),
    [("conda_jp2", ("bin",)), ("github_jp2", ("Library", "bin"))],
    ids=["a conda tool with no Library/bin", "a tool of another backend"],
)
def test_any_other_tool_adds_nothing_to_the_rows_path(
    tool: str,
    parts: tuple[str, ...],
    gate: Gate,
    track: support.Track,
    tmp_path: Path,
) -> None:
    """Conda's layout on Linux and macOS, and another backend's own."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    gate.tools(**{tool: conda_home(tmp_path, "jp2", *parts)})
    argv = ["run", "test", "test:a", "1", "1", "false"]
    assert launcher.ended(lambda: gate_shard.main(argv)) == 0
    assert gate.paths() == [os.environ["PATH"]]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (None, "mise ls --current --json exited 3"),
        ("", "Expecting value: line 1 column 1 (char 0)"),
        ("[]", "the listing is not an object"),
        ('{"conda:jp2": {}}', "conda:jp2 is not a list"),
        ('{"conda:jp2": [1]}', "conda:jp2 is not an object"),
        ('{"conda:jp2": [{}]}', "install_path is not a string"),
        (
            r'{"conda:jp2": [{"install_path": "a\u0000b"}]}',
            "install_path is not a path",
        ),
    ],
    ids=[
        "failed",
        "nothing",
        "a list",
        "no installs",
        "no install",
        "no path",
        "a path that is none",
    ],
)
def test_a_mise_that_cannot_list_the_tools_is_refused(
    answer: str | None, said: str, gate: Gate, track: support.Track
) -> None:
    """By its command, and no task is started."""
    gate.plant({"mise.toml": OWN_RUN}, track)
    if answer is None:
        (gate.bin / "current-status").write_text("3\n")
    else:
        (gate.bin / "current.json").write_text(answer)
        said = f"`mise ls --current --json` printed no listing of tools: {said}"
    with pytest.raises(findings.RefusedError, match=r".") as refused:
        gate_shard.main(["run", "test", "test:a", "1", "1", "false"])
    assert str(refused.value) == said
    assert gate.calls() == []
