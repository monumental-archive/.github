"""Planted rows for the belt's action lints and their one selection (#1448).

lint:actions-allowed, lint:action-pins and lint:zizmor assumed every
action lives under `.github/actions/`. Two defects followed. The
allow-list was one unquoted string, so `actions/*` expanded against the
working directory, and in a repository tracking `actions/<name>/` every
GitHub-owned action was reported forbidden (reproduced by the stele#386
lane). And an action published from `actions/<name>/action.yml` was read
by none of the three. The three now share belt/selections.py.

The allowlist's rows, and the selection's own, are unit rows
(tests/unit/test_actions_allowed.py, tests/unit/test_action_lints.py).

Each task's own file runs here in a planted git tree with the belt
directory as ORG_BELT_DIR, so the selection and pinact's config are the
real ones: lint:action-pins, lint:zizmor, lint:shell-embedded,
lint:workflow-shell and fix:workflow-shell, on an action outside
`.github/actions/`. zizmor is replaced by a stub that records what it
was given: the row is about which files reach it, and zizmor's verdict
on an action is zizmor's to prove. pinact runs for real (`--no-api`,
offline). And the two allowlist tasks' files each start the one
command, spelling no pattern of their own.

Mutation-checked: run against `main`'s mise/config.toml, the pins and
zizmor rows fail because actions/x/action.yml is never read.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import launcher, zizmor_ignores
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

BELT = repo_support.MISE
SHA = "0123456789abcdef0123456789abcdef01234567"
CHECKOUT = f"actions/checkout@{SHA} # v6.0.0"


def workflow(*uses: str) -> str:
    """Render a workflow whose one job's steps use each reference.

    Returns:
        The YAML text.

    """
    steps = "".join(f"      - uses: {u}\n" for u in uses)
    return f"on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n{steps}"


def action(*uses: str) -> str:
    """Render a composite action whose steps use each reference.

    Returns:
        The YAML text.

    """
    steps = "".join(f"    - uses: {u}\n" for u in uses)
    return f"name: x\ndescription: x\nruns:\n  using: composite\n  steps:\n{steps}"


def run_step(name: str, lines: list[str]) -> str:
    """Render a composite action with one named bash step and its block.

    Returns:
        The YAML text; the block's first line is the file's line 9.

    """
    block = "".join(f"        {line}\n" for line in lines)
    return (
        "name: x\ndescription: x\nruns:\n  using: composite\n  steps:\n"
        f"    - name: {name}\n      shell: bash\n      run: |\n{block}"
    )


def template(name: str, lines: list[str]) -> str:
    """Render a workflow template with one named step and its block.

    Returns:
        The YAML text; the block's first line is the file's line 8.

    """
    block = "".join(f"          {line}\n" for line in lines)
    return (
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
        f"      - name: {name}\n        run: |\n{block}"
    )


SIXTEEN = [f"echo {i}" for i in range(1, 17)]
CEILING = (
    "lint:workflow-shell: 1 finding(s) — a run: block holds at most 15 lines,"
    " and the debt file only shrinks"
)


class Planted:
    """A planted, tracked tree; a lint's verdict on it."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: repo_support.TaskRunner
    ) -> None:
        """Make an empty git repository and a scrubbed environment."""
        self.task_run = task_run
        self.make_env = env
        tmp = tmp_path
        self.tree = tmp / "tree"
        self.tree.mkdir()
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.env = self.make_env() | {
            "ORG_BELT_DIR": str(BELT),
            "ORG_CANON_DIR": str(BELT.parent),
        }
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def plant(self, files: dict[str, str]) -> None:
        """Write and track files in the planted tree."""
        for name, text in files.items():
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")

    def run_task(self, task: str) -> subprocess.CompletedProcess[str]:
        """Run a task's body in the planted tree.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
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


def test_an_unpinned_uses_in_a_top_level_action_is_red(planted: Planted) -> None:
    """Pinact is handed actions/x/action.yml and refuses its tag pin."""
    planted.plant({
        "actions/x/action.yml": action("actions/setup-go@v5"),
        ".github/workflows/ci.yml": workflow(CHECKOUT),
    })
    done = planted.run_task("lint:action-pins")
    assert done.returncode != 0
    output = done.stdout + done.stderr
    assert "action can't be pinned" in output
    assert "actions/x/action.yml:6" in output
    assert "- uses: actions/setup-go@v5" in output


def test_a_pinned_top_level_action_passes(planted: Planted) -> None:
    """The control row: the same tree pinned is green."""
    planted.plant({
        "actions/x/action.yml": action(f"actions/setup-go@{SHA} # v5.0.0"),
        ".github/workflows/ci.yml": workflow(CHECKOUT),
    })
    done = planted.run_task("lint:action-pins")
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith("lint:action-pins: ok\n")


def test_action_pins_no_workflow_and_no_action_skips_clean(planted: Planted) -> None:
    """Applicability unchanged."""
    planted.plant({"README.md": "x\n"})
    done = planted.run_task("lint:action-pins")
    assert (done.returncode, done.stdout) == (
        0,
        "lint:action-pins: no workflows or actions, skipped\n",
    )


class Zizmor(Planted):
    """lint:zizmor, with zizmor stubbed to record its arguments.

    The stub prints an empty JSON report, which the dead-ignore run
    (belt/zizmor_ignores.py, #2370) reads as no finding.
    """

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: repo_support.TaskRunner
    ) -> None:
        """Put a recording zizmor first on PATH."""
        super().__init__(tmp_path, env=env, task_run=task_run)
        self.args = self.bin / "args"
        stub = self.bin / "zizmor"
        stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{self.args}"\necho "[]"\n')
        stub.chmod(0o755)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{self.env['PATH']}"


@pytest.fixture
def zizmor(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> Zizmor:
    """Give each row its own Zizmor.

    Returns:
        The row's Zizmor.

    """
    return Zizmor(tmp_path, env=env, task_run=task_run)


def test_zizmor_is_given_every_action_file(zizmor: Zizmor) -> None:
    """Workflows and action definitions wherever they live, offline.

    zizmor runs twice over the same files: the audit, then the
    dead-ignore run with every ignore off (#2370).
    """
    zizmor.plant({
        "actions/x/action.yml": action(),
        ".github/actions/y/action.yaml": action(),
        ".github/workflows/ci.yml": workflow(CHECKOUT),
        "action.yml": action(),
    })
    done = zizmor.run_task("lint:zizmor")
    assert done.returncode == 0, done.stderr
    files = [
        ".github/actions/y/action.yaml",
        ".github/workflows/ci.yml",
        "action.yml",
        "actions/x/action.yml",
    ]
    expected = [
        "--offline",
        "--persona=auditor",
        *files,
        *zizmor_ignores.COMMAND,
        *files,
    ]
    assert zizmor.args.read_text().splitlines() == expected


def test_zizmor_no_workflow_and_no_action_skips_clean(zizmor: Zizmor) -> None:
    """Applicability unchanged, and zizmor is never run."""
    zizmor.plant({"README.md": "x\n"})
    done = zizmor.run_task("lint:zizmor")
    assert (done.returncode, done.stdout) == (
        0,
        "lint:zizmor: no workflows or actions, skipped\n",
    )
    assert not zizmor.args.exists()


def deploy(environment: str) -> str:
    """Render a workflow whose one job reads a secret.

    `environment` is the job's `environment:` line, or "" for none.

    Returns:
        The YAML text; the secret is read on line 14 without one.

    """
    return (
        "name: deploy\non: push\npermissions: {}\n"
        "concurrency:\n  group: deploy\n  cancel-in-progress: false\n"
        "jobs:\n  deploy:\n    name: deploy\n"
        f"{environment}"
        "    runs-on: ubuntu-24.04\n    steps:\n      - name: use the key\n"
        "        env:\n          KEY: ${{ secrets.DEPLOY_KEY }}\n"
        '        run: test -n "${KEY}"\n'
    )


def test_a_secret_read_outside_an_environment_is_red(planted: Planted) -> None:
    """The auditor persona names the audit and the line."""
    planted.plant({".github/workflows/deploy.yml": deploy("")})
    done = planted.run_task("lint:zizmor")
    assert done.returncode != 0
    assert (
        "warning[secrets-outside-env]: secrets referenced without a"
        " dedicated environment"
    ) in done.stdout
    assert ".github/workflows/deploy.yml:14:" in done.stdout


def test_the_same_job_in_an_environment_is_green(planted: Planted) -> None:
    """The control row: one `environment:` line, nothing else changed."""
    planted.plant({
        ".github/workflows/deploy.yml": deploy("    environment: production\n")
    })
    done = planted.run_task("lint:zizmor")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "No findings to report." in done.stdout


def test_an_unquoted_expansion_in_a_top_level_action_is_red(planted: Planted) -> None:
    """Shellcheck refuses the block, at its line in actions/x/action.yml."""
    planted.plant({"actions/x/action.yml": run_step("Remove", ["rm $UNQUOTED"])})
    done = planted.run_task("lint:shell-embedded")
    assert done.returncode == 1
    assert (
        "lint:shell-embedded: actions/x/action.yml:9:note: Double quote to"
        " prevent globbing and"
        " word splitting. [SC2086]"
    ) in done.stderr.splitlines()


def test_a_clean_top_level_action_passes(planted: Planted) -> None:
    """The control row: the same file, quoted, is green."""
    planted.plant({"actions/x/action.yml": run_step("Remove", ['rm "${QUOTED}"'])})
    done = planted.run_task("lint:shell-embedded")
    assert done.returncode == 0, done.stdout + done.stderr


# A step sourcing the canon's writer and calling org_error with no
# arguments, which it reads: SC2119, a finding shellcheck can make only
# once it has followed the source into the canon. Unfollowed, the same
# line gives SC1091 alone (#1715, #1997). The runner red #1710 met was
# such a source, which a laptop with no `.org-canon` never saw.
SOURCED = [
    "set -euo pipefail",
    ". .org-canon/mise/workflow-command.sh",
    "[[ -n ${X:-} ]] || { org_error; exit 1; }",
]


class CanonSources(Planted):
    """Both shell lints follow `.org-canon` where there is none (#1715)."""

    def porcelain(self) -> str:
        """Read the planted tree's status.

        Returns:
            `git status --porcelain --untracked-files=all`.

        """
        return subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout


@pytest.fixture
def canon_sources(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> CanonSources:
    """Give each row its own CanonSources.

    Returns:
        The row's CanonSources.

    """
    return CanonSources(tmp_path, env=env, task_run=task_run)


def test_lint_shell_embedded_follows_the_canon_source(
    canon_sources: CanonSources,
) -> None:
    """The same step, the same finding, at its line in the workflow."""
    canon_sources.plant({".github/workflows/w.yml": template("Refuse", SOURCED)})
    before = canon_sources.porcelain()
    done = canon_sources.run_task("lint:shell-embedded")
    assert done.returncode == 1, done.stdout + done.stderr
    assert ".github/workflows/w.yml:10:" in done.stderr
    assert "[SC2119]" in done.stderr
    assert canon_sources.porcelain() == before


def test_a_source_the_canon_does_not_hold_is_red_by_name(
    canon_sources: CanonSources,
) -> None:
    """The workflow, the line and the path; SC1091 alone says nothing."""
    lines = ["set -euo pipefail", ". .org-canon/mise/no-such-file.sh"]
    canon_sources.plant({".github/workflows/w.yml": template("Missing", lines)})
    before = canon_sources.porcelain()
    done = canon_sources.run_task("lint:shell-embedded")
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        ".github/workflows/w.yml:9: sources .org-canon/mise/no-such-file.sh,"
        " which the canon tree"
    ) in done.stderr
    assert canon_sources.porcelain() == before


DEBT = "security/workflow-shell-debt.txt"


def test_an_oversized_block_in_a_top_level_action_is_red(planted: Planted) -> None:
    """Sixteen lines in actions/x/action.yml, unlisted, are over the ceiling."""
    planted.plant({"actions/x/action.yml": run_step("Big", SIXTEEN)})
    done = planted.run_task("lint:workflow-shell")
    assert done.returncode == 1
    finding = (
        "lint:workflow-shell: actions/x/action.yml:9: step 'Big' holds a run:"
        " block of 16 lines, over the 15-line ceiling, and"
        " security/workflow-shell-debt.txt does not list it — move the"
        " logic out (CONTRIBUTING.md)"
    )
    expected = [finding, CEILING]
    assert done.stderr.splitlines() == expected


def test_the_workflow_templates_are_still_read(planted: Planted) -> None:
    """The selection is added to, never narrowed: templates stay."""
    planted.plant({"workflow-templates/t.yml": template("Big", SIXTEEN)})
    done = planted.run_task("lint:workflow-shell")
    assert done.returncode == 1
    assert done.stderr.splitlines()[0] == (
        "lint:workflow-shell: workflow-templates/t.yml:8: step 'Big' holds"
        " a run: block of 16"
        " lines, over the 15-line ceiling, and"
        " security/workflow-shell-debt.txt does not list it — move the"
        " logic out (CONTRIBUTING.md)"
    )


def test_the_fixer_lowers_a_top_level_action_entry(planted: Planted) -> None:
    """Read, the entry is lowered; unread, it would be removed as gone."""
    planted.plant({
        "actions/x/action.yml": run_step("Big", SIXTEEN),
        DEBT: "actions/x/action.yml\tBig\t30\t# canon helper: #1\n",
    })
    done = planted.run_task("fix:workflow-shell")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.stdout
        == "fix:workflow-shell: 1 entry(ies) lowered, 0 removed; it never adds one\n"
    )
    assert (
        planted.tree / DEBT
    ).read_text() == "actions/x/action.yml\tBig\t16\t# canon helper: #1\n"


@pytest.mark.parametrize(
    ("task", "reader"),
    [("lint:actions-allowed", "lint"), ("audit:actions-allowlist", "audit")],
)
def test_the_lint_and_the_audit_read_one_list(task: str, reader: str) -> None:
    """Each task file starts the one command and spells no pattern of its own."""
    text = repo_support.task_file(task).read_text()
    assert launcher.launched(text) == ["actions-allowed"]
    assert text.endswith(f" actions-allowed {reader}\n")
    assert "mise-action@" not in text
