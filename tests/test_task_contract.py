"""The task contract, read from the belt's own config (#1355).

`mise run ci` is the gate, and the gate is deterministic and fast by
rule: nothing network-bound, nothing that repeats the suite once per
mutant. The contract in mise/config.toml's header says so in prose;
this holds the file to it. The closure of `ci` is computed the way mise
collects it — each `depends` entry, a `*` matching within one colon
group — over the tasks the belt defines, and no task it reaches may be
an `audit:*` task or run a mutation leg.

The `audit:mutants` half: every delivered leg, `mise/mutants-*.sh`, is
named by exactly one `leg <language>` line of the task's delivered
body, `mise/mutants.sh` (extracted under #1544's ceiling), so a leg
file nobody runs cannot exist and a language is one added line (#1336's
shared shape); MUTANTS_LEG selects one leg for that language's own jobs
in repo-mutants.yml, and unset runs them all.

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

import re
import subprocess
import tempfile
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from belt import decoded, typed_std
from belt.testing.typed_pytest import fixture
from tests import support

BELT = support.MISE
BASH = support.tool("bash")
GIT = support.tool("git")
CONFIG = BELT / "config.toml"


def shell(task: dict[str, object]) -> str:
    """Read what a belt task runs: its file (#2189), or its references.

    Returns:
        The task file's text, or a `run`'s task references by name.

    """
    file = task.get("file")
    if isinstance(file, str):
        path = file.replace("{{ env.ORG_BELT_DIR }}", str(support.MISE))
        return Path(path).read_text(encoding="utf-8")
    return str(task.get("run", ""))


def tasks() -> dict[str, dict[str, object]]:
    """Read every task the belt defines.

    Returns:
        Task name to its table.

    """
    config = decoded.load_toml(CONFIG.read_bytes())
    table = decoded.as_object(config["tasks"], "tasks")
    return {
        name: decoded.as_object(task, f"tasks.{name}") for name, task in table.items()
    }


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


def matches(pattern: str, defined: dict[str, dict[str, object]]) -> list[str]:
    """Resolve a `depends` entry the way mise does.

    `*` matches within ONE colon group (the config header's caveat for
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


def closure(root: str, defined: dict[str, dict[str, object]]) -> set[str]:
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
    defined = tasks()
    reached = closure("ci", defined)
    assert "lint:typos" in reached, "the closure walk found no lint"
    audits: list[str] = sorted(n for n in reached if n.startswith("audit"))
    none: list[str] = []
    assert audits == none


def test_ci_runs_no_mutation_leg() -> None:
    """No task the gate reaches names a leg or cargo-mutants."""
    defined = tasks()
    leg = re.compile(r"mutants-[a-z]+\.sh|cargo[ -]mutants")
    hits = sorted(
        name for name in closure("ci", defined) if leg.search(shell(defined[name]))
    )
    none: list[str] = []
    assert hits == none


@pytest.mark.parametrize(
    "leg", ["test:python-properties", "test:typescript-properties"]
)
def test_ci_names_each_property_leg(leg: str) -> None:
    """A belt test leg is named in the gate, never collected (#1332, #1549).

    `test` is the repository's, so a belt-defined test reaches the
    gate only by a line of its own in a leg's depends: the
    properties leg's since #1740.
    """
    direct = [named(entry) for entry in depends_of(tasks()["ci:properties"])]
    assert leg in direct


def test_the_walk_sees_a_planted_audit() -> None:
    """The walk is not vacuous: a planted depends on audit is found."""
    defined = tasks()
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


def leg_findings(defined: dict[str, dict[str, object]]) -> list[str]:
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
    none: list[str] = []
    assert none == leg_findings(tasks())


def test_each_leg_holds_its_share() -> None:
    """Coverage is judged on the leg that measures it."""
    legs = {leg: [spelt(e) for e in depends_of(tasks()[leg])] for leg in LEGS}
    lint: list[str] = ["lint:*"]
    test: list[str] = [
        "test (optional)",
        "build (optional)",
        "coverage:check",
        "test:pgrx",
    ]
    properties: list[str] = [
        "test:python-properties",
        "test:typescript-properties",
    ]
    assert lint == legs["ci:lint"]
    assert test == legs["ci:test"]
    assert properties == legs["ci:properties"]


def legs_plant(leg: str, depends: list[object]) -> list[str]:
    """Replace one task's depends in the real config.

    Returns:
        The findings for the planted config.

    """
    defined = tasks()
    defined[leg] = {**defined[leg], "depends": depends}
    return leg_findings(defined)


def test_a_fourth_line_in_ci_is_named() -> None:
    """Planted: `ci` names a task beside its legs."""
    want: list[str] = [
        (
            "ci depends on"
            " ['ci:lint', 'ci:test', 'ci:properties', 'test:pgrx'],"
            " not the three legs ['ci:lint', 'ci:test', 'ci:properties']"
        ),
    ]
    assert want == legs_plant("ci", [*LEGS, "test:pgrx"])


def test_a_dropped_entry_is_named() -> None:
    """Planted: the test leg loses the coverage ratchet."""
    want: list[str] = ["no leg runs coverage:check"]
    assert want == legs_plant(
        "ci:test",
        [
            {"task": "test", "optional": True},
            {"task": "build", "optional": True},
            "test:pgrx",
        ],
    )


def test_an_entry_in_two_legs_is_named() -> None:
    """Planted: the lint leg runs the properties too."""
    want: list[str] = [
        "test:python-properties is run 2 times, by ['ci:lint', 'ci:properties']",
    ]
    assert want == legs_plant("ci:lint", ["lint:*", "test:python-properties"])


def test_test_made_required_is_named() -> None:
    """Planted: `test` loses its optional flag, which every repo needs."""
    want: list[str] = [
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
    defined = tasks()
    del defined["ci:lint"]
    want: list[str] = ["no leg runs lint:*"]
    assert want == leg_findings(defined)


LEG_LINE = re.compile(r"^leg ([a-z]+)$", re.MULTILINE)


def leg_files() -> list[str]:
    """Name the delivered legs: mise/mutants-<language>.sh, belt mutants-<language>.

    Returns:
        The languages, sorted.

    """
    # A shell leg may keep its own helper in the package (mutants_go.py
    # beside mutants-go.sh); a language with no shell leg is a command.
    shell = {path.stem.removeprefix("mutants-") for path in BELT.glob("mutants-*.sh")}
    package = {
        path.stem.removeprefix("mutants_")
        for path in support.PACKAGE.glob("mutants_*.py")
    }
    return sorted(shell | package)


# A command leg's stand-in: says it ran, red when the row plants one.
STUB_COMMAND_LEG = """\
import os


def main(argv: list[str]) -> int:
    print("ran {lang}")
    return 1 if os.environ.get("PLANT_RED") else 0
"""


def leg_stub(lang: str) -> tuple[str, str]:
    """Plant one leg that only says it ran, where the belt keeps it.

    Returns:
        The stub's path in the planted belt and its text.

    """
    if (BELT / f"mutants-{lang}.sh").exists():
        return (
            f"mutants-{lang}.sh",
            f'echo "ran {lang}"\n[[ -z ${{PLANT_RED:-}} ]]\n',
        )
    return f"belt/mutants_{lang}.py", STUB_COMMAND_LEG.replace("{lang}", lang)


# Every delivered leg is one line of `audit:mutants`, run on its own.
def test_mutants_run_in_their_own_workflow() -> None:
    """repo-mutants.yml runs the task; no other subject workflow does.

    A survivor reds the mutation run and never another subject's,
    so each run's result keeps meaning one thing (owner, #1355).
    """
    workflows = BELT.parent / ".github" / "workflows"
    run = re.compile(r"mise run audit:mutants\b")
    own = (workflows / "repo-mutants.yml").read_text(encoding="utf-8")
    assert run.search(own) is not None
    for other in sorted(workflows.glob("*.yml")):
        if other.name != "repo-mutants.yml":
            text = other.read_text(encoding="utf-8")
            assert run.search(text) is None
    stub = BELT.parent / "workflow-templates" / "mutants.yml"
    assert "/.github/workflows/repo-mutants.yml@" in stub.read_text(encoding="utf-8")


@pytest.mark.parametrize("lang", leg_files())
def test_each_language_has_its_own_jobs(lang: str) -> None:
    """One `mutants-<language>` job per leg, selecting only that leg.

    Each language's jobs are its own tick, shard count and timeout,
    so a red names its language at the job level (owner, #1355).
    """
    own = (BELT.parent / ".github" / "workflows" / "repo-mutants.yml").read_text(
        encoding="utf-8"
    )
    assert f"\n  mutants-{lang}:\n" in own
    assert f"\n  mutants-{lang}-totals:\n" in own
    assert f"MUTANTS_LEG: {lang}\n" in own
    summaries = '"${SUMMARIES}"'
    assert f"belt mutation-totals {summaries} {lang}'\n" in own


def test_every_leg_is_one_line_of_the_task() -> None:
    """Each delivered leg is exactly one `leg` line.

    A leg file nobody runs cannot exist, nor a line naming a missing leg.
    """
    task = support.task_file("audit:mutants").read_text(encoding="utf-8")
    assert task.endswith('\n"${ORG_BELT_DIR:?}/mutants.sh"\n')
    body = (BELT / "mutants.sh").read_text(encoding="utf-8")
    named = [typed_std.group(m, 1) or "" for m in LEG_LINE.finditer(body)]
    none: list[str] = []
    assert named != none
    ordered: list[str] = sorted(named)
    assert ordered == leg_files()
    assert len(named) == len(set(named))


class Selection:
    """MUTANTS_LEG selects one leg; unset, every leg runs."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        belt: support.Belt,
        env: support.Env,
        task_run: support.TaskRunner,
    ) -> None:
        """Plant a belt of the real body and stub legs that only say they ran."""
        self.task_run = task_run
        self.plant_belt = belt
        self.make_env = env
        tmp = tmp_path
        self.belt = self.plant_belt(
            tmp / "belt",
            stubs=dict(leg_stub(lang) for lang in leg_files()),
        )

    def run_task(self, **env: str) -> subprocess.CompletedProcess[str]:
        """Run audit:mutants' body against the stub legs.

        Returns:
            The finished process.

        """
        as_mise = self.task_run("audit:mutants")
        return subprocess.run(
            as_mise.argv,
            cwd=self.belt,
            env=self.make_env(ORG_BELT_DIR=str(self.belt), **env) | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )


@fixture
def selection(
    tmp_path: Path, belt: support.Belt, env: support.Env, task_run: support.TaskRunner
) -> Selection:
    """Give each row its own Selection.

    Returns:
        The row's Selection.

    """
    return Selection(tmp_path, belt=belt, env=env, task_run=task_run)


def test_unset_runs_every_leg(selection: Selection) -> None:
    """Locally, `mise run audit:mutants` runs every adopted leg."""
    done = selection.run_task()
    assert done.returncode == 0, done.stderr
    ran: list[str] = [f"ran {g}" for g in leg_files()]
    assert done.stdout.splitlines() == ran


def test_named_leg_runs_alone(selection: Selection) -> None:
    """A language's job runs only its own leg."""
    done = selection.run_task(MUTANTS_LEG="rust")
    assert done.returncode == 0, done.stderr
    want: list[str] = ["ran rust"]
    assert done.stdout.splitlines() == want


def test_red_leg_is_named(selection: Selection) -> None:
    """A red leg reds the task, by language."""
    done = selection.run_task(MUTANTS_LEG="rust", PLANT_RED="1")
    assert done.returncode == 1
    want: list[str] = ["audit:mutants: red leg(s): rust"]
    assert done.stderr.splitlines() == want


def test_unknown_leg_is_red_by_name(selection: Selection) -> None:
    """A typo never runs nothing and passes."""
    done = selection.run_task(MUTANTS_LEG="cobol")
    assert done.returncode == 1
    assert not done.stdout
    want: list[str] = [
        (
            "audit:mutants: MUTANTS_LEG='cobol' names no leg"
            " (mise/mutants-<language>.sh or belt mutants-<language>)"
        ),
    ]
    assert done.stderr.splitlines() == want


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
MEASURED = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" measured'


# How every task file opens (#2189).
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"


def plant(
    base: Path,
    name: str,
    *,
    floor: bool = True,
    measured: bool = True,
    env: support.Env,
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
    tree = base / name
    (tree / "src" / "pkg").mkdir(parents=True)
    (tree / "tests").mkdir()
    (tree / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tree / "src" / "pkg" / "lib.py").write_text(LIB, encoding="utf-8")
    (tree / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (tree / "tests" / "test_lib.py").write_text(SUITE, encoding="utf-8")
    command = f"{MEASURED} {SUITE_COMMAND}" if measured else SUITE_COMMAND
    stubs = "".join(
        f'[tasks."{n}"]\nfile = "mise-tasks/noop"\n'
        for n in sorted(tasks())
        if n.startswith(("lint:", "test:"))
    )
    # Every task a file task (#2189), as a repository's own are.
    for rel, body in (
        ("noop", "true"),
        ("test/_default", "echo suite done"),
        ("test/unit", f"echo ran >> ../{name}.counter\n{command}"),
    ):
        path = tree / "mise-tasks" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{OPENING}{body}\n", encoding="utf-8")
        path.chmod(0o755)
    (tree / "mise.toml").write_text(
        '[tasks.test]\ndepends = ["test:unit"]\nfile = "mise-tasks/test/_default"\n'
        '[tasks."test:unit"]\nenv = { PYTHONPATH = "src" }\n'
        'file = "mise-tasks/test/unit"\n' + stubs,
        encoding="utf-8",
    )
    if floor:
        (tree / ".coverage-floor").write_text(FLOOR, encoding="utf-8")
    environ = env()
    for argv in ([GIT, "init", "-q"], [GIT, "add", "-A"]):
        subprocess.run(argv, cwd=tree, env=environ, check=True)
    return tree


def runs(tree: Path) -> int:
    """Count the planted suite's runs.

    Returns:
        How many times `test:unit` ran.

    """
    counter = tree.parent / f"{tree.name}.counter"
    return len(counter.read_text("utf-8").splitlines()) if counter.exists() else 0


# The belt's real tasks, run by a real mise in planted trees (#1667).
HELD = (
    "coverage:check: python leg holds its floor 50.0 (100.0%)",
    "coverage:check: python-branches leg holds its floor 50.0 (100.0%)",
)


def run_mise(
    tree: Path, task: str, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run `task` in `tree` with the belt as the global config.

    Returns:
        The finished run, its output in `stdout` and `stderr`.

    """
    found = support.tool("mise")
    config = tree.parent / f"{tree.name}-config"
    config.mkdir()
    environ = env(
        MISE_CONFIG_DIR=str(config),
        XDG_CONFIG_HOME=str(config),
        MISE_GLOBAL_CONFIG_FILE=str(CONFIG),
        MISE_TRUSTED_CONFIG_PATHS=f"{tree.parent}:{CONFIG.parent.parent}",
        MISE_OFFLINE="1",
        MISE_YES="1",
        MISE_AUTO_INSTALL="0",
        MISE_TASK_RUN_AUTO_INSTALL="0",
    )
    return subprocess.run(
        [str(found), "run", task],
        cwd=tree,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )


def test_ci_runs_the_suite_once_and_measures_every_worker(env: support.Env) -> None:
    """One run: the depend's own path kept, both workers measured, the figures."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = plant(Path(tmp), "py", env=env)
        done = run_mise(tree, "ci", env=env)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert runs(tree) == 1, out
        for line in HELD:
            assert line in out
        assert "ci: all gates green" in out


def test_no_floor_runs_test_once_and_measures_nothing(env: support.Env) -> None:
    """Without a floor `measured` is plain exec and coverage:check skips."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = plant(Path(tmp), "py", floor=False, env=env)
        done = run_mise(tree, "ci", env=env)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert runs(tree) == 1, out
        assert "coverage:check: no .coverage-floor, skipped" in out
        assert "leg holds its floor" not in out


def test_coverage_check_alone_runs_test_once(env: support.Env) -> None:
    """Run on its own, coverage:check runs `test` and holds its floor."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = plant(Path(tmp), "py", env=env)
        done = run_mise(tree, "coverage:check", env=env)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert runs(tree) == 1, out
        for line in HELD:
            assert line in out


def test_a_suite_outside_measured_is_red_by_the_record(env: support.Env) -> None:
    """Not through `measured`: the recorded legs are named, with the remedy."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = plant(Path(tmp), "py", measured=False, env=env)
        done = run_mise(tree, "coverage:check", env=env)
        out = done.stdout + done.stderr
        assert done.returncode == 1, out
        assert runs(tree) == 1, out
        for leg in ("python", "python-branches"):
            assert (
                f"coverage:check: the floor was derived with {leg} and this"
                " run measured none\n"
                "  the python leg needs tracked *.py and a `test` task whose"
                ' test command runs through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
                ' "${ORG_CANON_DIR:?}/belt" measured; or'
                " record the leg's removal on purpose:"
                f" `# dropped: {leg} <reason>` in .coverage-floor\n"
            ) in done.stderr


def test_measured_reaches_a_file_task(env: support.Env) -> None:
    """A file task with a `#!/bin/sh` shebang runs through `measured` too."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = plant(Path(tmp), "py", env=env)
        tasks_dir = tree / "mise-tasks"
        probe = tasks_dir / "probe"
        probe.write_text(
            '#!/bin/sh\nPYTHONPATH=src "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
            ' "${ORG_CANON_DIR:?}/belt" measured python3 -m pytest -q'
            ' -p no:cacheprovider tests && ls "$ORG_COVERAGE_RUN"\n',
            encoding="utf-8",
        )
        probe.chmod(0o755)
        done = run_mise(tree, "probe", env=env)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert "2 passed" in done.stdout, out
        assert "coverage.rc\n" in done.stdout, out
