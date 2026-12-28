"""The workflow tasks read the tracked workflows only (#2007).

A glob over `.github/workflows/` matches an untracked file as readily as
a tracked one, so a task that chose its files that way linted, rewrote
or skipped on a file CI never sees. Every such task now takes its list
from belt/selections.py (`belt selections workflows`, `templates`).

Each row runs a task's own file through the `task_run` fixture in a
planted git repository, and was red on the
glob: an untracked `stray.yml` that breaks the task's rule, beside one
clean tracked workflow, is not read (exit 0, never named); the same
file tracked is the task's finding, naming it. `fix:gate-stub` leaves an
untracked stub it would rewrite byte for byte. Each of the nine tasks
that skipped on the glob, on a tree whose only workflow (or template)
is untracked, takes its skip branch.

The rows at the end read the canon's own workflow files: a scheduled job
whose matrix runs different checks is named for each, with no bracket
(#3305); and the two jobs that add a lock to a pull request (#3461) hold
what each may, run for no fork, and are all a pull request runs.

lint:actions runs the belt's real actionlint, so this file runs under
the belt's tools (`mise run test`, or `mise x --`).

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, standing_issue, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

BELT = repo_support.MISE
STRAY = ".github/workflows/stray.yml"
CLEAN = (
    "name: clean\non: push\npermissions: {}\njobs:\n  a:\n"
    "    runs-on: ubuntu-26.04\n    steps:\n      - run: echo ok\n"
)
# One file per task that breaks only that task's rule.
BREAKS: dict[str, str] = {
    "lint:actions": CLEAN.replace("echo ok", 'echo "${{ nope.x }}"'),
    "lint:gate-stub": (
        "on:\n  pull_request:\njobs:\n  ci:\n    uses: ./.github/workflows/ci.yml\n"
    ),
    "lint:capability-boundary": (
        "on:\n  workflow_call:\npermissions:\n  id-token: write\n"
        "jobs:\n  a:\n    runs-on: x\n    steps:\n      - run: true\n"
    ),
    "lint:nested-permissions": (
        "on: push\njobs:\n  ci:\n    uses: ./.github/workflows/clean.yml\n"
    ),
    "lint:cold-attested": (
        "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - uses: actions/cache@" + "a" * 40 + " # v4\n"
    ),
}
SKIPPED = {
    "lint:actions": "lint:actions: no workflows, skipped",
    "lint:gate-stub": "lint:gate-stub: no workflows, skipped",
    "fix:gate-stub": "fix:gate-stub: no workflows, skipped",
    "lint:capability-boundary": "lint:capability-boundary: no workflows, skipped",
    "lint:nested-permissions": "lint:nested-permissions: no workflows, skipped",
    "lint:cold-attested": "lint:cold-attested: no workflows or actions, skipped",
    "audit:actions": "audit:actions: no workflows, skipped",
}
WANT_GROUP = (
    "${{ github.workflow }}-${{ github.event.pull_request.number"
    " || format('{0}-{1}', github.ref, github.sha) }}"
)
STALE_STUB = (
    "on:\n  pull_request:\n    types: [opened, synchronize, reopened, edited]\n"
    "  merge_group:\n    types:\n      - checks_requested\n"
    "concurrency:\n  group: ${{ github.workflow }}-${{ github.ref }}\n"
    "  cancel-in-progress: true\n"
    "jobs:\n  ci:\n    uses: ./.github/workflows/ci.yml\n"
)


def task_table(task: str) -> dict[str, object]:
    """Read one task's table from the belt's config.

    Returns:
        The table.

    """
    config = decoded.load_toml((BELT / "config.toml").read_bytes())
    tasks = decoded.as_object(config["tasks"], "tasks")
    return decoded.as_object(tasks[task], task)


def task_env(task: str) -> dict[str, str]:
    """Read a task's own env table.

    Returns:
        The variables `mise run` would set for it.

    """
    env = decoded.as_object(task_table(task).get("env", {}), f"{task}.env")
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
            ORG_BELT_DIR=str(BELT),
            ORG_PYTHON=sys.executable,
            ORG_PYTHON_UNSET="unset",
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
    """Actionlint reads the list, so an untracked expression error is not read."""
    untracked.assert_read_only_when_tracked("lint:actions")


def test_lint_gate_stub(untracked: Untracked) -> None:
    """A gate caller missing all three requirements, untracked."""
    untracked.assert_read_only_when_tracked("lint:gate-stub")


def test_lint_capability_boundary(untracked: Untracked) -> None:
    """A called workflow granting id-token with no marker, untracked."""
    untracked.assert_read_only_when_tracked("lint:capability-boundary")


def test_lint_nested_permissions(untracked: Untracked) -> None:
    """A `uses:` job with no permissions block, untracked."""
    untracked.assert_read_only_when_tracked("lint:nested-permissions")


def test_lint_cold_attested(untracked: Untracked) -> None:
    """An actions/cache step with no unattested-path marker, untracked."""
    untracked.assert_read_only_when_tracked("lint:cold-attested")


def test_fix_gate_stub_leaves_an_untracked_stub_alone(untracked: Untracked) -> None:
    """A stale stub fix:gate-stub would rewrite is left byte for byte."""
    untracked.plant(".github/workflows/clean.yml", CLEAN)
    untracked.plant(STRAY, STALE_STUB, track=False)
    done = untracked.task("fix:gate-stub")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (untracked.tree / STRAY).read_text() == STALE_STUB
    untracked.git("add", "--", STRAY)
    done = untracked.task("fix:gate-stub")
    assert done.returncode == 0, done.stdout + done.stderr
    assert WANT_GROUP in (untracked.tree / STRAY).read_text()


@pytest.mark.parametrize(("task", "line"), SKIPPED.items())
def test_each_task_skips(planted: Planted, task: str, line: str) -> None:
    """Seven tasks print their skip line and pass."""
    planted.plant(STRAY, CLEAN, track=False)
    done = planted.task(task)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines() == [line]


def test_audit_scheduled_has_no_workflows(
    planted: Planted, store: standins.Store
) -> None:
    """Own audit tasks and only an untracked runner: the no-workflows branch."""
    runner = "jobs:\n  a:\n    steps:\n      - run: mise run audit:custom\n"
    planted.plant(STRAY, runner, track=False)
    listing = support.listing("audit:fuzz", "audit:custom")
    bin_dir = support.mise_stub(store, planted.tmp / "bin", listing)
    path = f"{bin_dir}:{planted.env['PATH']}"
    done = planted.task("lint:audit-scheduled", PATH=path)
    assert done.returncode == 1, done.stdout + done.stderr
    expected = [
        "lint:audit-scheduled: repo-defined audit task(s) and NO workflows at all:",
        "    audit:custom",
        "  wire the own-audits stub (workflow-templates/own-audits.yml) —",
        "  it calls repo-own-audits.yml, which runs every audit:* task",
        "  this repository defines, a job each (#704, #3305).",
    ]
    assert done.stderr.splitlines() == expected


@pytest.mark.parametrize(
    ("workflow", "job", "key", "opening", "checks"),
    [
        pytest.param(
            "repo-own-audits.yml",
            "audit",
            "task",
            "",
            {"audit:a": "audit:a", "audit:web:links": "audit:web:links"},
            id="own-audits",
        ),
        pytest.param(
            "repo-deep-tests.yml",
            "fuzz",
            "leg",
            "fuzz search survives a bounded run: ",
            {
                "fuzz-parse": "fuzz search survives a bounded run: fuzz-parse",
                "fuzz-render": "fuzz search survives a bounded run: fuzz-render",
            },
            id="deep-tests",
        ),
    ],
)
def test_no_scheduled_matrix_over_different_checks_carries_a_bracketed_name(
    workflow: str, job: str, key: str, opening: str, checks: dict[str, str]
) -> None:
    """Each leg's name, as the report job reads it, is its own check's (#3305).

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


OWN_HEAD = (
    "${{ github.event_name == 'pull_request'"
    " && github.event.pull_request.head.repo.full_name == github.repository"
    " && github.event.sender.login != 'monumental-archive-tag-mint[bot]' }}"
)
FOLLOW = ("lock-follow", "propose-lock-follow")


def dependencies() -> dict[str, dict[str, object]]:
    """Read repo-dependencies.yml's jobs.

    Returns:
        Each job by its id.

    """
    path = repo_support.CANON / ".github" / "workflows" / "repo-dependencies.yml"
    return workflow_yaml.jobs(workflow_yaml.document(path))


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
    ]
    launch = 'python -I "${CANON_PATH:?}" propose-mise-lock'
    runs = [s["run"] for s in workflow_yaml.steps(job) if "run" in s]
    assert runs == [f"{launch} plan-follow", f"{launch} follow"]


def test_the_lock_commit_is_made_with_the_apps_token() -> None:
    """The job's own token would start no gate; the App's may write contents."""
    steps = workflow_yaml.steps(dependencies()["propose-lock-follow"])
    mint, follow = steps[-2:]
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
    jobs = dependencies()
    assert [condition(jobs[name]) for name in FOLLOW] == [OWN_HEAD, OWN_HEAD]


def test_a_pull_request_runs_the_two_and_no_audit() -> None:
    """Every audit needs `applies`, which a pull request skips; no report runs."""
    jobs = dependencies()
    assert jobs["applies"]["if"] == "${{ github.event_name != 'pull_request' }}"
    assert condition(jobs["report"]) == (
        "${{ always() && github.event_name != 'pull_request' }}"
    )
    audits = set(jobs) - {*FOLLOW, "applies", "report", "propose-lock"}
    for name in audits:
        assert jobs[name]["needs"] == "applies", name
        # No status function, so a skipped `applies` skips the job.
        assert "()" not in condition(jobs[name]), name
    assert "needs.lock-idempotent.result != 'skipped'" in condition(
        jobs["propose-lock"]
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
