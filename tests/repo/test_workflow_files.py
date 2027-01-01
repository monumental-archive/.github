"""The workflow tasks read the tracked workflows only (#2007).

A glob over `.github/workflows/` matches an untracked file as readily as
a tracked one, so a task that chose its files that way linted, rewrote
or skipped on a file CI never sees. Every such task now takes its list
from belt/selections.py (`workflows`, `templates`).

Each row runs a task's own file through the `task_run` fixture in a
planted git repository, and was red on the
glob: an untracked `stray.yml` that breaks the task's rule, beside one
clean tracked workflow, is not read (exit 0, never named); the same
file tracked is the task's finding, naming it. Each of the tasks
that skipped on the glob, on a tree whose only workflow (or template)
is untracked, takes its skip branch.

The rows at the end read the canon's own workflow files: a scheduled job
whose matrix runs different checks is named for each, with no bracket
(#3305); a platform's shards wait for that platform's build alone
(#3384); and the two jobs that add a lock to a pull request (#3461) hold
what each may, run for no fork, and are all a pull request runs.
Another reads the canon's own task files, and the template the cached ones
extend: a cached task is sandboxed (#3462).

lint:actions runs the belt's real arbitre, so this file runs under
the belt's tools (`mise run test`, or `mise x --`).

The last rows read what a step holds a secret beside (#3460): mise hands a
package's build the environment it is installed from, so a step that holds
one starts mise with nothing left to install.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, mise_config, own_config, standing_issue, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.support import shared as support


BELT = repo_support.MISE
STRAY = ".github/workflows/stray.yml"
CLEAN = (
    "name: clean\non: push\npermissions: {}\n"
    "concurrency:\n  group: clean\n  cancel-in-progress: false\n"
    "defaults:\n  run:\n    shell: bash\njobs:\n  a:\n    name: a\n"
    "    runs-on: ubuntu-26.04\n    timeout-minutes: 5\n"
    "    steps:\n      - run: echo ok\n"
)
# One file per task that breaks only that task's rule.
BREAKS: dict[str, str] = {
    "lint:actions": CLEAN.replace("echo ok", 'echo "${{ nope.x }}"'),
    "lint:capability-boundary": (
        "on:\n  workflow_call:\npermissions:\n  id-token: write\n"
        "jobs:\n  a:\n    runs-on: x\n    steps:\n      - run: true\n"
    ),
    "lint:nested-permissions": (
        "on: push\njobs:\n  ci:\n    uses: $/.github/workflows/clean.yml\n"
    ),
    "lint:cold-attested": (
        "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - uses: actions/cache@" + "a" * 40 + " # v4\n"
    ),
}
SKIPPED = {
    "lint:actions": "lint:actions: no workflows, actions or templates, skipped",
    "lint:capability-boundary": "lint:capability-boundary: no workflows, skipped",
    "lint:nested-permissions": "lint:nested-permissions: no workflows, skipped",
    "lint:cold-attested": "lint:cold-attested: no workflows or actions, skipped",
    "audit:actions": "audit:actions: no workflows, actions or templates, skipped",
}


def task_env(task: str) -> dict[str, str]:
    """Read a task's own env table.

    Returns:
        The variables `mise run` would set for it.

    """
    env = decoded.as_object(
        mise_config.header(repo_support.task_file(task)).get("env", {}), f"{task}.env"
    )
    return {name: decoded.as_str(value, name) for name, value in env.items()}


class Planted:
    """A planted git repository and the belt's tasks run in it."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: repo_support.TaskRunner
    ) -> None:
        """Plant an empty repository."""
        self.task_run = task_run
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.env = env(
            ORG_FINDINGS="",
        )
        self.git("init", "-q")

    def git(self, *args: str) -> str:
        """Run git in the planted tree.

        Returns:
            Its standard output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def plant(self, name: str, text: str, *, track: bool = True) -> str:
        """Write one file, tracked unless told otherwise.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if track:
            self.git("add", "--", name)
        return name

    def task(self, task: str, **extra: str) -> subprocess.CompletedProcess[str]:
        """Run a task's body in the planted tree, as mise does.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | task_env(task) | extra | as_mise.env,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def planted(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, task_run=task_run)


class Untracked(Planted):
    """An untracked workflow that breaks a rule is never read; tracked, it is."""

    def assert_read_only_when_tracked(self, task: str) -> None:
        """Untracked: exit 0, never named. Tracked: red, named."""
        self.plant(".github/workflows/clean.yml", CLEAN)
        self.plant(STRAY, BREAKS[task], track=False)
        done = self.task(task)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "stray.yml" not in done.stdout + done.stderr
        self.git("add", "--", STRAY)
        done = self.task(task)
        assert done.returncode != 0, done.stdout + done.stderr
        assert "stray.yml" in done.stdout + done.stderr


@pytest.fixture
def untracked(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> Untracked:
    """Give each row its own Untracked.

    Returns:
        The row's Untracked.

    """
    return Untracked(tmp_path, env=env, task_run=task_run)


def test_lint_actions(untracked: Untracked) -> None:
    """Arbitre reads the list, so an untracked expression error is not read."""
    untracked.assert_read_only_when_tracked("lint:actions")


def test_lint_capability_boundary(untracked: Untracked) -> None:
    """A called workflow granting id-token with no marker, untracked."""
    untracked.assert_read_only_when_tracked("lint:capability-boundary")


def test_lint_nested_permissions(untracked: Untracked) -> None:
    """A `uses:` job with no permissions block, untracked."""
    untracked.assert_read_only_when_tracked("lint:nested-permissions")


def test_lint_cold_attested(untracked: Untracked) -> None:
    """An actions/cache step with no unattested-path marker, untracked."""
    untracked.assert_read_only_when_tracked("lint:cold-attested")


@pytest.mark.parametrize(("task", "line"), SKIPPED.items())
def test_each_task_skips(planted: Planted, task: str, line: str) -> None:
    """Each task prints its skip line and passes."""
    planted.plant(STRAY, CLEAN, track=False)
    done = planted.task(task)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines() == [line]


def test_audit_scheduled_has_no_workflows(planted: Planted) -> None:
    """Own audit tasks and only an untracked runner: the no-workflows branch."""
    runner = "jobs:\n  a:\n    steps:\n      - run: mise run audit:custom\n"
    planted.plant(STRAY, runner, track=False)
    planted.plant("mise-tasks/audit/custom", "#!/usr/bin/env bash\n")
    done = planted.task("lint:audit-scheduled")
    assert done.returncode == 1, done.stdout + done.stderr
    expected = [
        "lint:audit-scheduled: repo-defined audit task(s) and NO workflows at all:",
        "    audit:custom",
        '  add [workflows."own-audits.yml"] to .github/canon.toml and run',
        "  mise run fix:canon-files: the workflow it writes",
        "  calls repo-own-audits.yml, which runs every audit:* task",
        "  this repository defines, a job each (#704, #3305).",
    ]
    assert done.stderr.splitlines() == expected


@pytest.mark.parametrize(
    ("workflow", "job", "key", "opening", "checks"),
    [
        pytest.param(
            "repo-own-audits.yml",
            "audit",
            "name",
            "",
            {
                "audit:a": "audit:a",
                "audit:web:links (linux-x64)": "audit:web:links",
                "audit:web:links (linux-arm64)": "audit:web:links",
            },
            id="own-audits",
        ),
        pytest.param(
            "repo-deep-tests.yml",
            "fuzz",
            "leg",
            "fuzz search survives a bounded run: ",
            {
                "fuzz-parse": "fuzz search survives a bounded run: fuzz-parse",
                "fuzz-render (linux-x64)": (
                    "fuzz search survives a bounded run: fuzz-render"
                ),
                "fuzz-render (linux-arm64)": (
                    "fuzz search survives a bounded run: fuzz-render"
                ),
            },
            id="deep-tests",
        ),
    ],
)
def test_each_check_of_a_scheduled_matrix_is_read_as_one_on_every_platform(
    workflow: str, job: str, key: str, opening: str, checks: dict[str, str]
) -> None:
    """Each leg's name, as the report job reads it, is its check's (#3305, #3910).

    Two checks are never one, and one check's platforms are never two.
    What opens the name is what the report takes a skipped matrix to
    hide. Only the own-audit job's opens with its expression: it is
    skipped where no task is defined, or where the listing failed and
    any task could be hidden.
    """
    path = repo_support.CANON / ".github" / "workflows" / workflow
    declared = workflow_yaml.jobs(workflow_yaml.document(path))[job]
    name = decoded.as_str(declared["name"], "name")
    read = {
        value: standing_issue.job_name(
            name.replace(f"${{{{ matrix.{key} }}}}", value), path.stem
        )
        for value in checks
    }
    assert read == checks
    assert name.partition(standing_issue.TEMPLATE)[0] == opening


def test_every_task_that_enables_the_cache_enables_the_sandbox() -> None:
    """Without it, a read a header does not list ends in a wrong green (#3462).

    A task takes its cache from the template it extends, filled in the one
    master that every repository and the canon are held to (#3598); a
    header's own would replace it.
    """
    config = decoded.toml_file(repo_support.CANON / "scaffold/mise.linux.toml")
    templates = decoded.as_object(config["task_templates"], "task_templates")
    stated = {
        name: decoded.as_object(template, name).get("cache")
        for name, template in (templates | mise_config.belt_tasks()).items()
    }
    caches = {
        name: decoded.as_object(cache, name)
        for name, cache in stated.items()
        if cache is not None
    }
    cached = {name for name, cache in caches.items() if cache.get("enabled") is True}
    assert "cached" in cached
    assert cached == {n for n, cache in caches.items() if cache.get("sandbox") is True}


def test_the_linux_config_starts_no_program() -> None:
    """Mise renders it at every start, so a program in it is paid each time (#3545)."""
    config = repo_support.CANON / "scaffold/mise.linux.toml"
    assert "exec(" not in config.read_text()


# Which tree a job takes the belt from (#3459).
WORKFLOWS = repo_support.CANON / ".github" / "workflows"
# mise started by name, `-C <the canon's tree>` aside, which is not the
# checkout; and the task that starts the caller's belt.
IN_THE_CHECKOUT = re.compile(r"(?<![\w./-])mise\s+(?!-C \"\$\{CANON_PATH(?::\?)?\}\")")
CALLERS_BELT = "mise run belt"


def jobs() -> Iterator[tuple[str, dict[str, object]]]:
    """Read every job of the canon's workflows that has steps.

    Yields:
        The job's name, `<workflow> <id>`, and the job.

    """
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in workflow_yaml.jobs(workflow_yaml.document(path)).items():
            if "steps" in job:
                yield f"{path.name} {name}", job


def text(step: dict[str, object], key: str) -> str:
    """Read one of a step's strings.

    Returns:
        Its text, "" where it has none.

    """
    value = step.get(key, "")
    return value if isinstance(value, str) else ""


def code(job: dict[str, object]) -> str:
    """Read the shell a job runs, its comment lines dropped.

    Returns:
        Every step's `run:`, joined.

    """
    lines = "\n".join(text(s, "run") for s in workflow_yaml.steps(job)).splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def signs(job: dict[str, object]) -> bool:
    """Say whether a job holds a signing identity.

    Returns:
        True when it declares `id-token: write`.

    """
    held = job.get("permissions")
    return decoded.is_object(held) and held.get("id-token") == "write"


def checks_out(job: dict[str, object]) -> bool:
    """Say whether a job has a checkout.

    Returns:
        True when a step is actions/checkout.

    """
    return any("actions/checkout@" in text(s, "uses") for s in workflow_yaml.steps(job))


def installs_in_the_checkout(job: dict[str, object]) -> bool:
    """Say whether mise-action runs where the job stands.

    Returns:
        True for a mise-action step with no `working_directory`.

    """
    return any(
        "jdx/mise-action@" in text(s, "uses")
        and "working_directory" not in decoded.as_object(s.get("with", {}), "with")
        for s in workflow_yaml.steps(job)
    )


def upstream(document: dict[str, dict[str, object]], name: str) -> set[str]:
    """Read every job one job waits for, however many between.

    Returns:
        Their ids.

    """
    needs = document[name].get("needs", [])
    first = [needs] if isinstance(needs, str) else decoded.as_array(needs, "needs")
    named = {decoded.as_str(job, "a job needed") for job in first}
    return named.union(*(upstream(document, job) for job in named))


def test_no_job_that_holds_id_token_takes_the_belt_from_the_caller() -> None:
    """The caller never chooses code that runs beside a signing identity."""
    signing = {name: job for name, job in jobs() if signs(job)}
    assert {"release.yml tag", "publish-wasm-npm.yml publish"} <= signing.keys()
    assert [name for name, job in signing.items() if CALLERS_BELT in code(job)] == []


def test_a_job_with_no_caller_checkout_takes_the_belt_from_the_canons_tree() -> None:
    """It has no `mise.toml` of a caller's to read."""
    bare = {name: job for name, job in jobs() if not checks_out(job)}
    assert "publish.yml commit-point" in bare
    assert [
        name
        for name, job in bare.items()
        if CALLERS_BELT in code(job) or installs_in_the_checkout(job)
    ] == []


def test_the_tag_job_checks_out_the_branch_and_not_its_runs_commit() -> None:
    """A run that waited sees the tip, a release commit reverted since included.

    With no `ref`, actions/checkout takes the commit the run is of, and the
    tag job asks the branch what awaits a tag (#3008).
    """
    checkout = workflow_yaml.steps(dict(jobs())["release.yml tag"])[0]
    assert text(checkout, "uses").startswith("actions/checkout@")
    given = decoded.as_object(checkout["with"], "with")
    assert given["ref"] == "${{ github.ref }}"


def test_no_job_that_holds_id_token_starts_mise_in_the_callers_checkout() -> None:
    """Neither an install step nor a command: mise would load the caller's config."""
    signing = {name: job for name, job in jobs() if signs(job) and checks_out(job)}
    assert signing
    assert [
        name
        for name, job in signing.items()
        if IN_THE_CHECKOUT.search(code(job)) or installs_in_the_checkout(job)
    ] == []


def test_the_callers_belt_is_judged_before_a_callers_task_runs() -> None:
    """The plan job compares from the `$/` tree, and every other job needs it."""
    gate = dict(jobs())
    plan = code(gate["ci.yml plan"])
    assert 'python -I "${CANON_PATH:?}" include-pin "${REF}"' in plan
    assert 'python -I "${CANON_PATH:?}" task-names' in plan
    assert not IN_THE_CHECKOUT.search(plan)
    document = workflow_yaml.jobs(workflow_yaml.document(WORKFLOWS / "ci.yml"))
    called = {"test-platform.yml build", "test-platform.yml shards"}
    assert all(IN_THE_CHECKOUT.search(code(gate[name])) for name in called)
    starts = {
        name
        for name, job in document.items()
        if (IN_THE_CHECKOUT.search(code(job)) if "steps" in job else "uses" in job)
    }
    assert "test-platform" in starts
    assert {name for name in starts if "plan" not in upstream(document, name)} == set()


# The two workflows of the gate, and the ways a step of one starts mise: a
# belt command; and, in a job held to the canon's config, anything through
# the repository's own (#3550).
GATE = ("ci.yml", "test-platform.yml")
OWN_CONFIG = "mise run belt -- own-config "
CANON_ACTION = "$/.github/actions/canon"
BELT_COMMAND = re.compile(r"mise run belt -- ([\w-]+)")
NAMED_TASK = re.compile(
    r"(?<![\w./-])mise run (?:--\S+ (?:\S+ )?)*([\w-]+(?::[\w-]+)*)"
)
ON_A_LINT_ROW = "${{ matrix.task == 'ci:lint' }}"


def gated(step: dict[str, object]) -> bool:
    """Say whether a step holds its job's mise to the canon's config (#3550).

    Returns:
        True for the canon action, asked to.

    """
    given = decoded.as_object(step.get("with", {}), "with")
    return text(step, "uses") == CANON_ACTION and given.get("gate-config") is True


def mise_starts(job: dict[str, object]) -> list[str]:
    """Read the lines of a job's steps that start mise, folded ones joined.

    Returns:
        Each, in order.

    """
    runs = [text(step, "run") for step in workflow_yaml.steps(job)]
    lines = [line.strip() for run in runs for line in run.splitlines()]
    return [x for x in lines if MISE.search(x) and not x.startswith("#")]


def loose(job: dict[str, object], toolchain: set[str]) -> list[str]:
    """Name each start of mise in a gate job that is of the other kind.

    A belt task that runs the repository's toolchain is started through the
    repository's config, and any other where mise is held to the canon's.

    Returns:
        The lines.

    """
    held = any(map(gated, workflow_yaml.steps(job)))
    belt = mise_config.belt_tasks().keys()
    found: list[str] = []
    for line in mise_starts(job):
        through = not held or OWN_CONFIG in line
        named = NAMED_TASK.findall(line.replace(OWN_CONFIG, ""))
        tasks = {name for name in named if name in belt and name != "belt"}
        # In a held job mise starts a belt command, or goes through own-config.
        bare = held and not through and not BELT_COMMAND.search(line)
        if bare or tasks - toolchain or (tasks & toolchain and not through):
            found.append(line)
    return found


def test_each_kind_of_belt_task_is_started_under_its_config() -> None:
    """Over every job of the gate, by the marker in the task's own file (#3550)."""
    toolchain = mise_config.toolchain_tasks()
    gate = {name: job for name, job in jobs() if name.split()[0] in GATE}
    named = {
        task
        for job in gate.values()
        for x in mise_starts(job)
        for task in NAMED_TASK.findall(x)
    }
    assert {"break:check", "coverage:check", "audit:deny", "test:go-mutants"} <= named
    found = {name: loose(job, toolchain) for name, job in gate.items()}
    assert {name: lines for name, lines in found.items() if lines} == {}


@pytest.mark.parametrize(
    ("line", "held"),
    [
        ("mise run break:check", True),
        ("mise run lint:dco", False),
        ("mise x -- pnpm install", True),
        ("mise install", True),
    ],
)
def test_a_start_of_the_other_kind_is_named(line: str, *, held: bool) -> None:
    """Planted: a step whose task needs what the job does not give it."""
    hold = {"uses": CANON_ACTION, "with": {"gate-config": True}}
    job: dict[str, object] = {"steps": [*([hold] if held else []), {"run": line}]}
    assert loose(job, {"break:check"}) == [line]


def test_nothing_else_runs_before_a_rows_belt_lints() -> None:
    """No install from its config, and no mise that reads it (#3550).

    The row is held first. What starts mise before the lints is a belt
    command that asks mise for none of the repository's tasks, and an install
    by mise-action is another row's.
    """
    steps = workflow_yaml.steps(dict(jobs())["ci.yml gate"])
    (at,) = [i for i, s in enumerate(steps) if "belt-lints" in text(s, "run")]
    before = steps[:at]
    assert text(steps[at], "if") == ON_A_LINT_ROW
    (hold,) = [i for i, step in enumerate(before) if gated(step)]
    assert text(before[hold], "if") == ON_A_LINT_ROW
    assert mise_starts({"steps": before[:hold]}) == []
    assert BELT_COMMAND.findall("\n".join(mise_starts({"steps": before}))) == [
        "queue-head",
        "gate-shard",
        "gate-cache-key",
        "squash-message",
    ]
    others = [text(s, "if") for s in before if "jdx/mise-action@" in text(s, "uses")]
    assert others == ["${{ matrix.task != 'ci:lint' }}"]
    # What compares the deal with mise's own listing starts after them all.
    runs = [i for i, s in enumerate(steps) if "gate-shard run" in text(s, "run")]
    assert [i > at for i in runs] == [True]
    states = {key for step in steps for key in environment(step)}
    assert states & own_config.held(Path(), Path()).keys() == set()


def test_the_plan_asks_mise_nothing_until_it_has_planned() -> None:
    """Mise can run what the repository's config names, so it is asked last."""
    runs = [text(s, "run") for s in workflow_yaml.steps(dict(jobs())["ci.yml plan"])]
    assert "pgrx-plan" in runs[-1]
    assert not any("pgrx-plan" in run for run in runs[:-1])


# What a step holds a secret beside (#3460). A comparison of one is a yes or
# a no and holds nothing, and the job's own token is GitHub's to every step.
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
COMPARED = re.compile(r"[\w.-]+\s*[!=]=\s*''")
SECRET = re.compile(r"\bsecrets\.(?!GITHUB_TOKEN\b)|\boutputs\.token\b")
MISE = re.compile(r"(?<![\w./-])mise\s")
TASK = re.compile(r"(?<![\w./-])mise run (\S+)")
INSTALLS = re.compile(r"(?<![\w./-])mise install\b")
INSTALL = re.compile(r"^\s*mise install\s*$", re.MULTILINE)
AUTO_INSTALL = "MISE_TASK_RUN_AUTO_INSTALL"


def environment(*holders: dict[str, object]) -> dict[str, object]:
    """Read the environment a step runs in, a later holder's over an earlier's.

    Returns:
        Each variable.

    """
    held: dict[str, object] = {}
    for holder in holders:
        held |= decoded.as_object(holder.get("env", {}), "env")
    return held


def holds_a_secret(step: dict[str, object], env: dict[str, object]) -> bool:
    """Say whether a step is given a secret other than the job's own token.

    Returns:
        True when its environment or its script names one.

    """
    given = [*(v for v in env.values() if isinstance(v, str)), text(step, "run")]
    return any(
        SECRET.search(COMPARED.sub("", expression))
        for value in given
        for expression in EXPRESSION.findall(value)
    )


def environments(step: dict[str, object]) -> set[str]:
    """Name the environments of the belt tasks a step runs.

    Returns:
        What their headers name.

    """
    tasks = TASK.findall(code({"steps": [step]}))
    headers = [mise_config.header(repo_support.task_file(task)) for task in tasks]
    named = [decoded.as_str(h.get("mise_env", ""), "mise_env") for h in headers]
    return {name for each in named for name in each.split(",") if name}


def installs_beside_a_secret(document: dict[str, object]) -> list[str]:
    """Name each step that holds a secret where mise could still install.

    Returns:
        One line per step and what it lacks.

    """
    found: list[str] = []
    for name, job in workflow_yaml.jobs(document).items():
        installed: set[str] | None = None
        for step in workflow_yaml.steps(job) if "steps" in job else []:
            env = environment(document, job, step)
            script = code({"steps": [step]})
            if not holds_a_secret(step, env):
                if INSTALL.search(script):
                    named = decoded.as_str(env.get("MISE_ENV", ""), "MISE_ENV")
                    installed = (installed or set()) | set(named.split(","))
                continue
            if not MISE.search(script):
                continue
            where = f"{name}: {text(step, 'name')}"
            if INSTALLS.search(script):
                found.append(f"{where}: installs, holding a secret")
                continue
            if env.get(AUTO_INSTALL) != "false":
                found.append(f"{where}: {AUTO_INSTALL} is not false")
            if installed is None:
                found.append(f"{where}: no step without a secret installs before it")
            elif missing := environments(step) - installed:
                found.append(f"{where}: {', '.join(sorted(missing))} is not installed")
    return found


def beside_secrets() -> list[str]:
    """Read the rule over every workflow of the canon.

    Returns:
        Each finding, by its file.

    """
    return [
        f"{path.name} {line}"
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for line in installs_beside_a_secret(workflow_yaml.document(path))
    ]


def test_a_step_that_holds_a_secret_turns_mises_auto_install_off() -> None:
    """One other than the job's own token: a wrong environment is red (#3460)."""
    assert [line for line in beside_secrets() if AUTO_INSTALL in line] == []


def test_an_install_step_comes_before_it_and_holds_none() -> None:
    """The task's environments, installed where no build can read it (#3460)."""
    assert [line for line in beside_secrets() if AUTO_INSTALL not in line] == []


def test_an_actions_install_step_holds_the_jobs_own_token() -> None:
    """A composite action's steps inherit what its caller gave it (#3460)."""
    actions = sorted((repo_support.CANON / ".github" / "actions").glob("*/action.yml"))
    installs = {
        path.parent.name: decoded.as_object(step["env"], "env")["GH_TOKEN"]
        for path in actions
        for step in workflow_yaml.steps(
            decoded.as_object(workflow_yaml.document(path)["runs"], "runs")
        )
        if INSTALLS.search(text(step, "run").replace('-C "${SA_CANON_ROOT}" ', ""))
    }
    assert installs == {"source-attest": "${{ github.token }}"}


# One job as the rule wants it, and each way a step comes to hold a secret.
HELD = """\
on: push
jobs:
  walk:
    runs-on: ubuntu-26.04
    steps:
      - name: Install
        env:
          MISE_ENV: release
        run: mise install
      - name: Walk
        env:
          GH_TOKEN: ${{ secrets.AUDIT_TOKEN }}
          MISE_TASK_RUN_AUTO_INSTALL: "false"
        run: mise run audit:blast-radius
"""
ON = '          MISE_TASK_RUN_AUTO_INSTALL: "false"\n'
BESIDE = "          GH_TOKEN: ${{ secrets.AUDIT_TOKEN }}\n"
LEFT_ON = f"walk: Walk: {AUTO_INSTALL} is not false"
HOLDING = "walk: Install: installs, holding a secret"
NO_INSTALL = "walk: Walk: no step without a secret installs before it"


@pytest.mark.parametrize(
    ("old", "new", "found"),
    [
        pytest.param("", "", [], id="as the rule wants it"),
        pytest.param(ON, "", [LEFT_ON], id="auto-install left on"),
        pytest.param(
            BESIDE + ON,
            "          GH_TOKEN: ${{ steps.app.outputs.token }}\n",
            [LEFT_ON],
            id="a minted token, whatever its step is called",
        ),
        pytest.param(
            "    steps:\n",
            "    env:\n      GH_TOKEN: ${{ secrets.AUDIT_TOKEN }}\n    steps:\n",
            [HOLDING, NO_INSTALL],
            id="one in the job's env, which the install step holds too",
        ),
        pytest.param(
            "jobs:\n",
            "env:\n  GH_TOKEN: ${{ secrets.AUDIT_TOKEN }}\njobs:\n",
            [HOLDING, NO_INSTALL],
            id="one in the workflow's env",
        ),
        pytest.param(
            BESIDE + ON + "        run: mise",
            "          A: b\n        run: GH_TOKEN=${{ secrets.AUDIT_TOKEN }} mise",
            [LEFT_ON],
            id="one written into the script",
        ),
        pytest.param(
            "mise install", "mise install gh", [NO_INSTALL], id="an install of one tool"
        ),
        pytest.param(
            "MISE_ENV: release",
            "MISE_ENV: rust",
            ["walk: Walk: release is not installed"],
            id="an install of another environment",
        ),
        pytest.param(
            BESIDE + ON, "          GH_TOKEN: ${{ github.token }}\n", [], id="its own"
        ),
        pytest.param(
            BESIDE + ON,
            "          PASSED: ${{ secrets.AUDIT_TOKEN != '' }}\n",
            [],
            id="whether one was passed",
        ),
    ],
)
def test_each_way_a_step_installs_beside_a_secret_is_named(
    tmp_path: Path, old: str, new: str, found: list[str]
) -> None:
    """Planted in the job above, one change a row."""
    path = tmp_path / "walk.yml"
    assert old in HELD
    path.write_text(HELD.replace(old, new) if old else HELD)
    assert installs_beside_a_secret(workflow_yaml.document(path)) == found


def test_a_platforms_shards_need_that_platforms_build_alone() -> None:
    """A matrix is waited for whole, so each platform's two are a call's own (#3384).

    Every platform's artifacts are one run's, and `job-index` starts again in
    each call, so what a shard keeps is named for its platform too.
    """
    workflows = repo_support.CANON / ".github" / "workflows"
    gate = workflow_yaml.jobs(workflow_yaml.document(workflows / "ci.yml"))
    call = gate["test-platform"]
    assert call["uses"] == "$/.github/workflows/test-platform.yml"
    assert call["needs"] == "plan"
    called = decoded.as_object(call["strategy"], "strategy")
    assert called["matrix"] == "${{ fromJSON(needs.plan.outputs.platforms) }}"
    handed = decoded.as_object(call["with"], "with")
    jobs = workflow_yaml.jobs(workflow_yaml.document(workflows / "test-platform.yml"))
    assert {job_id: job.get("needs") for job_id, job in jobs.items()} == {
        "build": None,
        "shards": "build",
    }
    for job_id, name in (("build", "builds"), ("shards", "shards")):
        rows = decoded.as_object(jobs[job_id]["strategy"], "strategy")
        assert rows["matrix"] == f"${{{{ fromJSON(inputs.{name}) }}}}"
        assert handed[name] == f"${{{{ matrix.{name} }}}}"
    kept = [
        decoded.as_object(step["with"], "with")["name"]
        for step in workflow_yaml.steps(jobs["shards"])
        if str(step.get("uses")).startswith("actions/upload-artifact@")
    ]
    assert kept == [
        f"{what}-${{{{ inputs.platform }}}}-${{{{ strategy.job-index }}}}"
        for what in ("coverage-run", "shard-reports")
    ]


OWN_HEAD = (
    "${{ github.event_name == 'pull_request'"
    " && github.event.pull_request.head.repo.full_name == github.repository"
    " && github.event.sender.login != 'monumental-archive-propose[bot]' }}"
)
FOLLOW = ("lock-follow", "propose-lock-follow")


def dependencies() -> dict[str, dict[str, object]]:
    """Read repo-dependencies.yml's jobs.

    Returns:
        Each job by its id.

    """
    document = workflow_yaml.document(WORKFLOWS / "repo-dependencies.yml")
    return workflow_yaml.jobs(document)


def condition(job: dict[str, object]) -> str:
    """Read a job's `if:` on one line.

    Returns:
        The expression.

    """
    return " ".join(decoded.as_str(job["if"], "if").split())


def test_lock_follow_holds_no_write_token() -> None:
    """It runs the pull request's code: one read grant, and no secret."""
    job = dependencies()["lock-follow"]
    assert job["permissions"] == {"contents": "read"}
    assert "secrets." not in str(job)
    checkout = decoded.as_object(workflow_yaml.steps(job)[0]["with"], "with")
    assert checkout == {
        "ref": "${{ github.event.pull_request.head.sha }}",
        "persist-credentials": False,
    }


def test_propose_lock_follow_runs_no_repository_code() -> None:
    """No checkout and no mise: every run is the canon's own command."""
    job = dependencies()["propose-lock-follow"]
    assert job["needs"] == "lock-follow"
    assert job["permissions"] == {"contents": "read"}
    uses = [
        str(s["uses"]).split("@")[0] for s in workflow_yaml.steps(job) if "uses" in s
    ]
    assert uses == [
        "$/.github/actions/canon",
        "actions/download-artifact",
        "actions/create-github-app-token",
        "$/.github/actions/findings",
    ]
    launch = 'python -I "${CANON_PATH:?}" propose-mise-lock'
    runs = [s["run"] for s in workflow_yaml.steps(job) if "run" in s]
    assert runs == [f"{launch} plan-follow", f"{launch} follow"]


def test_the_lock_commit_is_made_with_the_apps_token() -> None:
    """The job's own token would start no gate; the App's may write contents."""
    steps = workflow_yaml.steps(dependencies()["propose-lock-follow"])
    mint, follow = steps[-3:-1]
    granted = decoded.as_object(mint["with"], "with")
    assert {k: v for k, v in granted.items() if k.startswith("permission-")} == {
        "permission-contents": "write"
    }
    env = decoded.as_object(follow["env"], "env")
    assert env["GH_TOKEN"] == f"${{{{ steps.{mint['id']}.outputs.token }}}}"
    # What holds the token installs nothing, and comes after every install.
    assert env["MISE_TASK_RUN_AUTO_INSTALL"] == "false"
    writes = "${{ steps.plan.outputs.writes == 'true' }}"
    assert [mint["if"], follow["if"]] == [writes, writes]


def test_neither_runs_for_a_forks_head_or_the_pairs_own_commit() -> None:
    """Each asks whose branch the head is, and who pushed it.

    The App is the sender of the run its own commit starts (run
    52221181608), so one lock commit never answers another. Renovate's
    rebase and a person's push have their own sender.
    """
    declared = dependencies()
    assert [condition(declared[name]) for name in FOLLOW] == [OWN_HEAD, OWN_HEAD]


def test_a_pull_request_runs_the_two_and_no_audit() -> None:
    """Every audit needs `applies`, which a pull request skips."""
    declared = dependencies()
    assert declared["applies"]["if"] == "${{ github.event_name != 'pull_request' }}"
    audits = set(declared) - {*FOLLOW, "applies", "report", "propose-lock"}
    for name in audits:
        assert declared[name]["needs"] == "applies", name
        # No status function, so a skipped `applies` skips the job.
        assert "()" not in condition(declared[name]), name
    assert "needs.lock-idempotent.result != 'skipped'" in condition(
        declared["propose-lock"]
    )


@pytest.mark.parametrize(
    "stub",
    [".github/workflows/self-dependencies.yml", "workflow-templates/dependencies.yml"],
)
def test_a_dependencies_stub_starts_on_a_config_or_a_lock(stub: str) -> None:
    """A pull request run is its own group, and starts for these files alone."""
    document = workflow_yaml.document(repo_support.CANON / stub)
    events = decoded.as_object(document["on"], "on")
    trigger = decoded.as_object(events["pull_request"], "pull_request")
    paths = decoded.as_array(trigger["paths"], "paths")
    assert paths[:5] == [
        "**/mise.toml",
        "**/mise.*.toml",
        "**/mise.lock",
        "**/mise.*.lock",
        "**/.mise/locks/**",
    ]
    own = ["mise/include/*.toml"] if stub.startswith(".github") else []
    assert paths[5:] == own
    assert document["concurrency"] == {
        "group": (
            "${{ github.workflow }}-"
            "${{ github.event.pull_request.number || github.ref }}"
        ),
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }
