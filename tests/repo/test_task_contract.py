"""The task contract, read from the belt's own config (#1355).

`mise run ci` is the gate, and the gate is deterministic and fast by
rule: nothing network-bound, nothing that repeats the suite once per
mutant. The contract is said in prose where the tasks' files say it;
this holds the file to it. The closure of `ci` is computed the way mise
collects it — each `depends` entry, a `*` matching within one colon
group — over the tasks the belt defines, and no task it reaches may be
an `audit:*` task or run a mutation leg.

The `audit:mutants` half: every delivered leg, the belt's
`mutants-<language>`, is named exactly once in the LEGS of the task's
command, `belt mutants` (#2191), so a leg module nobody runs cannot
exist and a language is one added name (#1336's shared shape);
tests/test_mutants.py holds MUTANTS_LEG's selection.

`test` once per gate (#1667): `ci` depends on the repository's `test`
plainly, and coverage:check depends on the same `test` and reads what
its run measured. The suite says it is measured by running its test
command through the belt's `measured`. The rows run the belt's real
`ci` and `coverage:*` tasks under a real mise in a planted python
repository whose suite runs from a `depends` with a `PYTHONPATH` of its
own, on two xdist workers: one suite run, the task's path kept, both
workers measured, the figures printed; the same tree with no
floor measures nothing; coverage:check alone runs `test` once; a suite
not run through `measured` is red by the floor's own record (#1666);
and `measured` reaches a file task.
"""

import os
import re
import shlex
import subprocess
import sys
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

import pytest

from belt import decoded, mise_config, mutants, standing_issue, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from belt import mise_tasks
    from tests.support import shared as support
    from tests.support import standins

BELT = repo_support.MISE


def shell(task: mise_tasks.Task) -> str:
    """Read what a belt task runs: its file's body (#2189).

    Returns:
        Its lines, no comment among them.

    """
    file = repo_support.CANON / decoded.as_str(task["file"], "file")
    lines = file.read_text().splitlines()
    return "\n".join(line for line in lines if not line.startswith("#"))


def depends_of(task: dict[str, object]) -> list[object]:
    """Read one task's `depends`, absent read as none.

    Returns:
        Its entries, each a name or a table.

    """
    return decoded.as_array(task.get("depends") or [], "depends")


def named(entry: object) -> str:
    """Spell one `depends` entry as a task name or pattern.

    Returns:
        The name, from the bare string or the table's `task` key.

    """
    if isinstance(entry, str):
        return entry
    return decoded.as_str(decoded.as_object(entry, "depends")["task"], "task")


def matches(pattern: str, defined: dict[str, mise_tasks.Task]) -> list[str]:
    """Resolve a `depends` entry the way mise does.

    `*` matches within ONE colon group (the caveat of
    `fix:*`), so `lint:*` collects `lint:rust` and never `lint:a:b`.

    Returns:
        The defined tasks the entry names.

    """
    if "*" not in pattern:
        return [pattern] if pattern in defined else []
    groups = pattern.count(":")
    return sorted(
        name
        for name in defined
        if name.count(":") == groups and fnmatchcase(name, pattern)
    )


def closure(root: str, defined: dict[str, mise_tasks.Task]) -> set[str]:
    """Walk every task `root` reaches through `depends`.

    Returns:
        The reached task names, `root` included.

    """
    seen: set[str] = set()
    todo = [root]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for entry in depends_of(defined.get(name, {})):
            todo.extend(matches(named(entry), defined))
    return seen


# `ci` reaches no audit task and no mutation leg.
def test_ci_reaches_no_audit_task() -> None:
    """Network-bound and slow checks are the cron's, never the gate's."""
    defined = mise_config.belt_tasks()
    reached = closure("ci", defined)
    assert "lint:typos" in reached, "the closure walk found no lint"
    assert sorted(n for n in reached if n.startswith("audit")) == []


def test_ci_runs_no_mutation_leg() -> None:
    """No task the gate reaches names a leg, `belt mutants` or cargo-mutants."""
    defined = mise_config.belt_tasks()
    leg = re.compile(r"mutants-[a-z]+\.sh|cargo[ -]mutants")
    hits = sorted(
        name
        for name in closure("ci", defined)
        if leg.search(text := shell(defined[name]))
        or "mutants" in repo_support.launched(text)
    )
    assert hits == []


@pytest.mark.parametrize(
    "leg", ["test:python-properties", "test:typescript-properties"]
)
def test_ci_names_each_property_leg(leg: str) -> None:
    """A belt test leg is named in the gate, never collected (#1332, #1549).

    `test` is the repository's, so a belt-defined test reaches the
    gate only by a line of its own in a leg's depends: the
    properties leg's since #1740.
    """
    direct = [
        named(entry) for entry in depends_of(mise_config.belt_tasks()["ci:properties"])
    ]
    assert leg in direct


def test_the_walk_sees_a_planted_audit() -> None:
    """The walk is not vacuous: a planted depends on audit is found."""
    defined = mise_config.belt_tasks()
    defined["ci"] = {**defined["ci"], "depends": ["lint:*", "audit:mutants"]}
    assert "audit:mutants" in closure("ci", defined)


# The gate's three legs (#1740): ci.yml's `gate` job runs one per runner,
# and `ci` is their sum.
LEGS = ("ci:lint", "ci:test", "ci:properties")

# Everything `ci` named before it was split into legs, each entry spelt
# as `depends` spells it. The legs together must name exactly these.
GATE: tuple[str | dict[str, object], ...] = (
    "lint:*",
    {"task": "test", "optional": True},
    {"task": "build", "optional": True},
    "coverage:check",
    "test:pgrx",
    "test:python-properties",
    "test:typescript-properties",
)


def spelt(entry: object) -> str:
    """Spell one `depends` entry whole, its optional flag included.

    Returns:
        The name, with ` (optional)` when the entry is optional.

    """
    if isinstance(entry, str):
        return entry
    table = decoded.as_object(entry, "depends")
    task = decoded.as_str(table["task"], "task")
    return task + (" (optional)" if table.get("optional") else "")


def leg_findings(defined: dict[str, mise_tasks.Task]) -> list[str]:
    """Hold `ci` to the sum of its legs, and the legs to the gate's list.

    Returns:
        One line per breach: `ci` naming anything but the three legs, an
        entry of the gate's list no leg names, an entry two legs name or
        one leg names twice, and an entry no gate ever ran.

    """
    out: list[str] = []
    direct = [named(entry) for entry in depends_of(defined["ci"])]
    if direct != list(LEGS):
        out.append(f"ci depends on {direct}, not the three legs {list(LEGS)}")
    where: dict[str, list[str]] = {}
    for leg in LEGS:
        for entry in depends_of(defined.get(leg, {})):
            where.setdefault(spelt(entry), []).append(leg)
    wanted = [spelt(entry) for entry in GATE]
    out.extend(f"no leg runs {name}" for name in wanted if name not in where)
    out.extend(
        f"{name} is run {len(legs)} times, by {legs}"
        for name, legs in where.items()
        if len(legs) > 1
    )
    out.extend(
        f"{name} is in {legs} and was never in the gate"
        for name, legs in where.items()
        if name not in wanted
    )
    return out


# `ci` is the sum of three legs, and they run what it ran (#1740).
def test_the_belt_conforms() -> None:
    """The real config: three legs, the gate's list split among them."""
    assert leg_findings(mise_config.belt_tasks()) == []


def test_each_leg_holds_its_share() -> None:
    """Coverage is judged on the leg that measures it."""
    legs = {
        leg: [spelt(e) for e in depends_of(mise_config.belt_tasks()[leg])]
        for leg in LEGS
    }
    assert legs == {
        "ci:lint": ["lint:*"],
        "ci:test": [
            "test (optional)",
            "build (optional)",
            "coverage:check",
            "test:pgrx",
        ],
        "ci:properties": [
            "test:python-properties",
            "test:typescript-properties",
        ],
    }


def legs_plant(leg: str, depends: list[object]) -> list[str]:
    """Replace one task's depends in the real config.

    Returns:
        The findings for the planted config.

    """
    defined = mise_config.belt_tasks()
    defined[leg] = {**defined[leg], "depends": depends}
    return leg_findings(defined)


def test_a_fourth_line_in_ci_is_named() -> None:
    """Planted: `ci` names a task beside its legs."""
    want = [
        (
            "ci depends on"
            " ['ci:lint', 'ci:test', 'ci:properties', 'test:pgrx'],"
            " not the three legs ['ci:lint', 'ci:test', 'ci:properties']"
        ),
    ]
    assert want == legs_plant("ci", [*LEGS, "test:pgrx"])


def test_a_dropped_entry_is_named() -> None:
    """Planted: the test leg loses the coverage ratchet."""
    assert legs_plant(
        "ci:test",
        [
            {"task": "test", "optional": True},
            {"task": "build", "optional": True},
            "test:pgrx",
        ],
    ) == ["no leg runs coverage:check"]


def test_an_entry_in_two_legs_is_named() -> None:
    """Planted: the lint leg runs the properties too."""
    want = [
        "test:python-properties is run 2 times, by ['ci:lint', 'ci:properties']",
    ]
    assert want == legs_plant("ci:lint", ["lint:*", "test:python-properties"])


def test_test_made_required_is_named() -> None:
    """Planted: `test` loses its optional flag, which every repo needs."""
    want = [
        "no leg runs test (optional)",
        "test is in ['ci:test'] and was never in the gate",
    ]
    assert want == legs_plant(
        "ci:test",
        [
            "test",
            {"task": "build", "optional": True},
            "coverage:check",
            "test:pgrx",
        ],
    )


def test_a_missing_leg_is_named() -> None:
    """Before #1740 there was no `ci:lint`: every lint is unrun."""
    defined = mise_config.belt_tasks()
    del defined["ci:lint"]
    assert leg_findings(defined) == ["no leg runs lint:*"]


def test_the_task_that_mutates_python_hands_on_the_mode_it_is_given(
    task_run: repo_support.TaskRunner,
    store: standins.Store,
    env: support.Env,
    tmp_path: Path,
) -> None:
    """The gate's runners start it bare, and the push's build by its name (#3894)."""
    python = store.plant(tmp_path / "python", '#!/bin/sh\nshift 2\necho "$*"\n')
    task = task_run("test:python-mutants")
    path = f"{python.parent}{os.pathsep}{os.environ['PATH']}"
    said = [
        subprocess.run(
            [*task.argv, *given],
            env=env(**task.env, PATH=path),
            capture_output=True,
            check=True,
            text=True,
        ).stdout
        for given in ([], ["build"])
    ]
    assert said == ["mutants-python gate\n", "mutants-python build\n"]


def leg_files() -> list[str]:
    """Name the delivered legs: belt mutants-<language>.

    Returns:
        The languages, sorted.

    """
    return sorted(
        path.stem.removeprefix("mutants_")
        for path in repo_support.PACKAGE.glob("mutants_*.py")
    )


# Every delivered leg is one name of `audit:mutants`, run on its own.
def test_mutants_run_in_their_own_workflow() -> None:
    """repo-mutants.yml runs the task; no other subject workflow does.

    A survivor reds the mutation run and never another subject's,
    so each run's result keeps meaning one thing (owner, #1355).
    """
    workflows = BELT.parent / ".github" / "workflows"
    run = re.compile(r"mise run audit:mutants\b")
    own = (workflows / "repo-mutants.yml").read_text()
    assert run.search(own) is not None
    for other in sorted(workflows.glob("*.yml")):
        if other.name != "repo-mutants.yml":
            text = other.read_text()
            assert run.search(text) is None
    stub = BELT.parent / "workflow-templates" / "mutants.yml"
    assert "/.github/workflows/repo-mutants.yml@" in stub.read_text()


@pytest.mark.parametrize("lang", leg_files())
def test_each_language_has_its_own_jobs(lang: str) -> None:
    """One `mutants-<language>` job per leg, selecting only that leg.

    Each language's jobs are its own tick and shard count, so a red names
    its language at the job level (owner, #1355).
    """
    own = (BELT.parent / ".github" / "workflows" / "repo-mutants.yml").read_text()
    assert f"\n  mutants-{lang}:\n" in own
    assert f"\n  mutants-{lang}-totals:\n" in own
    assert f"MUTANTS_LEG: {lang}\n" in own
    # Go's shards judge nothing, so its totals job gives the verdict, over
    # the caller's own Go (#3237).
    totals = (
        'mise run belt -- mutants-go verdict "${SUMMARIES}"'
        if lang == "go"
        else f'python -I "${{CANON_PATH:?}}" mutation-totals "${{SUMMARIES}}" {lang}'
    )
    assert f"run: {totals}\n" in own


@pytest.mark.parametrize("lang", leg_files())
def test_each_language_is_one_reported_job(lang: str) -> None:
    """A language's shards and its totals are legs of one job (#2865).

    The report keeps one red-check issue per job name, so two names
    here are two issues for one red.
    """
    path = BELT.parent / ".github" / "workflows" / "repo-mutants.yml"
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    shards, totals = (
        standing_issue.job_name(decoded.as_str(jobs[job]["name"], "name"), "mutants")
        for job in (f"mutants-{lang}", f"mutants-{lang}-totals")
    )
    assert shards == totals


def test_a_typescript_shard_ends_by_saying_what_is_on_the_disk() -> None:
    """The step after the mutation says it, however the shard ended (#2994)."""
    path = BELT.parent / ".github" / "workflows" / "repo-mutants.yml"
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    steps = workflow_yaml.steps(jobs["mutants-typescript"])
    mutation = next(
        index
        for index, step in enumerate(steps)
        if step.get("run") == "mise run audit:mutants"
    )
    said = steps[mutation + 1]
    assert said["if"] == "${{ always() }}"
    assert said["run"] == ("mise run belt -- mutants-typescript disk")


def test_every_leg_is_one_name_of_the_task() -> None:
    """Each delivered leg is exactly one name in the command's LEGS.

    A leg file nobody runs cannot exist, nor a name of a missing leg.
    """
    task = repo_support.task_file("audit:mutants").read_text()
    assert repo_support.launched(task) == ["mutants"]
    assert sorted(mutants.LEGS) == leg_files()
    assert len(mutants.LEGS) == len(set(mutants.LEGS))


# The planted repository's code and suite: each test takes one branch of
# `half`, and the suite runs on two xdist workers, so 100% of statements
# and branches means both workers were measured (the rc file's `patch =
# subprocess`, #2177). The suite imports `pkg` through the task's own
# PYTHONPATH=src, so it runs at all only where that entry was kept.
LIB = """\
def half(x):
    if x > 0:
        return x / 2
    return 0
"""
SUITE = """\
from pkg.lib import half


def test_positive():
    assert half(4) == 2


def test_negative():
    assert half(-1) == 0
"""
# A floor the derived-state law accepts, recording the python legs.
FLOOR = (
    "# band: 2\n# derived: v1.0.0\n# legs: python python-branches\n"
    "# python measured: 52.0\npython 50.0\n"
    "# python-branches measured: 52.0\npython-branches 50.0\n"
)
SUITE_COMMAND = "pytest -q -p no:cacheprovider -n 2 tests"
# The one way a test task starts `measured` (#2191).
MEASURED = "mise run belt -- measured"


# How every task file opens (#2189).
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"


def plant(
    base: Path,
    *,
    floor: bool = True,
    measured: bool = True,
    env: support.Env,
    store: standins.Store,
) -> Path:
    """Plant a python repository whose suite runs from a `depends`.

    `test` depends on `test:unit`, which sets PYTHONPATH=src of its own,
    counts its runs beside the tree, and runs the suite, through
    `measured` unless `measured` is False. Every belt `lint:*` and
    `test:*` task is overridden by a no-op of the repository's own, so
    the belt's `ci` runs here with nothing but `test` and coverage:check
    doing work.

    Returns:
        The tree.

    """
    tree = base / "py"
    (tree / "src" / "pkg").mkdir(parents=True)
    (tree / "tests").mkdir()
    (tree / "src" / "pkg" / "__init__.py").write_text("")
    (tree / "src" / "pkg" / "lib.py").write_text(LIB)
    (tree / "tests" / "__init__.py").write_text("")
    (tree / "tests" / "test_lib.py").write_text(SUITE)
    # Outside `measured`, the suite runs on the belt's pytest environment,
    # the one place pytest is (#2498): the suite runs in it.
    outside = f"{shlex.quote(sys.executable)} -m {SUITE_COMMAND}"
    command = f"{MEASURED} {SUITE_COMMAND}" if measured else outside
    stubs = "".join(
        f'[tasks."{n}"]\nfile = "mise-tasks/noop"\n'
        for n in sorted(mise_config.belt_tasks())
        if n.startswith(("lint:", "test:"))
    )
    # Every task a file task (#2189), as a repository's own are.
    for rel, body in (
        ("noop", "true"),
        ("test/_default", "echo suite done"),
        ("test/unit", f"echo ran >> ../py.counter\n{command}"),
    ):
        store.plant(tree / "mise-tasks" / rel, f"{OPENING}{body}\n")
    (tree / "mise.toml").write_text(
        repo_support.delivered(
            '[tasks.test]\ndepends = ["test:unit"]\n'
            'file = "mise-tasks/test/_default"\n'
            '[tasks."test:unit"]\nenv = { PYTHONPATH = "src" }\n'
            'file = "mise-tasks/test/unit"\n' + stubs
        )
    )
    if floor:
        (tree / ".coverage-floor").write_text(FLOOR)
    environ = env()
    for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(argv, cwd=tree, env=environ, check=True)
    return tree


def runs(tree: Path) -> int:
    """Count the planted suite's runs.

    Returns:
        How many times `test:unit` ran.

    """
    counter = tree.parent / f"{tree.name}.counter"
    return len(counter.read_text().splitlines()) if counter.exists() else 0


# The belt's real tasks, run by a real mise in planted trees (#1667).
HELD = (
    "coverage:check: python leg holds its floor 50.0 (100.0%)",
    "coverage:check: python-branches leg holds its floor 50.0 (100.0%)",
)


def run_mise(
    tree: Path, task: str, *, env: support.Env, store: standins.Store
) -> subprocess.CompletedProcess[str]:
    """Run `task` in `tree`, which includes the belt.

    Returns:
        The finished run, its output in `stdout` and `stderr`.

    """
    bins = tree.parent / "bin"
    repo_support.plant_ps(store, bins)
    environ = repo_support.mise_env(tree.parent, env=env)
    environ["PATH"] = f"{bins}{os.pathsep}{environ['PATH']}"
    return subprocess.run(
        ["mise", "run", task],
        cwd=tree,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=600,
    )


def test_ci_runs_the_suite_once_and_measures_every_worker(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """One run: the depend's own path kept, both workers measured, the figures."""
    tree = plant(tmp_path, env=env, store=store)
    done = run_mise(tree, "ci", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert runs(tree) == 1, out
    for line in HELD:
        assert line in out
    assert "ci: all gates green" in out


def test_no_floor_runs_test_once_and_measures_nothing(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """Without a floor `measured` is plain exec and coverage:check skips."""
    tree = plant(tmp_path, floor=False, env=env, store=store)
    done = run_mise(tree, "ci", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert runs(tree) == 1, out
    assert "coverage:check: no .coverage-floor, skipped" in out
    assert "leg holds its floor" not in out


def test_coverage_check_alone_runs_test_once(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """Run on its own, coverage:check runs `test` and holds its floor."""
    tree = plant(tmp_path, env=env, store=store)
    done = run_mise(tree, "coverage:check", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert runs(tree) == 1, out
    for line in HELD:
        assert line in out


def test_a_suite_outside_measured_is_red_by_the_record(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """Not through `measured`: the recorded legs are named, with the remedy."""
    tree = plant(tmp_path, measured=False, env=env, store=store)
    done = run_mise(tree, "coverage:check", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert runs(tree) == 1, out
    for leg, head in (("python", "coverage:check: "), ("python-branches", "  ")):
        assert (
            f"{head}the floor was derived with {leg} and this"
            " run measured none\n"
            "  the python leg needs tracked *.py and a `test` task whose"
            " test command runs through `mise run belt -- measured`; or"
            " record the leg's removal on purpose:"
            f" `# dropped: {leg} <reason>` in .coverage-floor\n"
        ) in done.stderr


def test_measured_reaches_a_file_task(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """A `#!/bin/sh` file task too, and two starts of `measured` share a run."""
    tree = plant(tmp_path, env=env, store=store)
    store.plant(
        tree / "mise-tasks" / "probe",
        "#!/bin/sh\nPYTHONPATH=src mise run belt --"
        " measured pytest -q"
        " -p no:cacheprovider tests &&"
        " mise run belt -- measured sh -c 'ls \"$ORG_COVERAGE_RUN\"'\n",
    )
    done = run_mise(tree, "probe", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "2 passed" in done.stdout, out
    assert "coverage.rc\n" in done.stdout, out


def test_adoption_measures_the_one_run_of_test(
    env: support.Env, store: standins.Store, tmp_path: Path
) -> None:
    """coverage:adopt's three steps share a run, though each starts apart (#3459)."""
    tree = plant(tmp_path, floor=False, env=env, store=store)
    done = run_mise(tree, "coverage:adopt", env=env, store=store)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert runs(tree) == 1, out
    floor = (tree / ".coverage-floor").read_text()
    assert "# legs: python python-branches\n" in floor
