"""Planted rows for the belt's action lints and their one selection (#1448).

The action lints assumed every action lives under `.github/actions/`, so
an action published from `actions/<name>/action.yml` was read by none of
them. They now share belt/selections.py, whose own rows are unit rows
(tests/unit/test_action_lints.py), as are arbitre's
(tests/unit/test_actions_lint.py).

Each task's own file runs here in a planted git tree, so the selection
and the delivered config are the real ones: lint:actions, lint:zizmor,
lint:shell-embedded and lint:workflow-shell, on an action outside
`.github/actions/`. zizmor is replaced by a stub that records what it
was given where the row is about which files reach it.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import zizmor_lint
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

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
    " or exactly the number its debt entry says"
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
        self.env = self.make_env() | {}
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
    """Arbitre is handed actions/x/action.yml and refuses its tag pin."""
    planted.plant({"actions/x/action.yml": action("actions/setup-go@v5")})
    done = planted.run_task("lint:actions")
    assert done.returncode == 1
    assert (
        'actions/x/action.yml:6:13: action "actions/setup-go@v5" must be pinned to a'
        " full-length commit SHA"
    ) in done.stdout


def test_an_unquoted_expansion_in_a_top_level_action_is_red(planted: Planted) -> None:
    """Shellcheck refuses the block, at its line in actions/x/action.yml."""
    planted.plant({"actions/x/action.yml": run_step("Remove", ["rm $UNQUOTED"])})
    done = planted.run_task("lint:actions")
    assert done.returncode == 1
    assert (
        "actions/x/action.yml:9:12: shellcheck reported issue in this script:"
        " SC2086:info:1:4: Double quote to prevent globbing and word splitting"
    ) in done.stdout


def test_a_clean_top_level_action_passes(planted: Planted) -> None:
    """The control row: the same file, quoted, is green."""
    planted.plant({"actions/x/action.yml": run_step("Remove", ['rm "${QUOTED}"'])})
    done = planted.run_task("lint:actions")
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# Records its arguments, one a line.
ZIZMOR = """#!/bin/sh
printf "%s\\n" "$@" >> "${STUB_ARGS}"
"""


class Zizmor(Planted):
    """lint:zizmor, with zizmor stubbed to record its arguments."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        task_run: repo_support.TaskRunner,
        store: standins.Store,
    ) -> None:
        """Put a recording zizmor first on PATH."""
        super().__init__(tmp_path, env=env, task_run=task_run)
        self.args = self.bin / "args"
        store.plant(self.bin / "zizmor", ZIZMOR)
        self.env["STUB_ARGS"] = str(self.args)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{self.env['PATH']}"


@pytest.fixture
def zizmor(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> Zizmor:
    """Give each row its own Zizmor.

    Returns:
        The row's Zizmor.

    """
    return Zizmor(tmp_path, env=env, task_run=task_run, store=store)


def test_zizmor_is_given_every_action_file(zizmor: Zizmor) -> None:
    """Workflows and action definitions wherever they live, offline."""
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
    expected = [*zizmor_lint.COMMAND[1:], *files]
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


def test_an_unformatted_block_in_a_top_level_action_is_red(planted: Planted) -> None:
    """Shfmt would change the block, at its line in actions/x/action.yml."""
    planted.plant({"actions/x/action.yml": run_step("Say", ["echo  two"])})
    done = planted.run_task("lint:shell-embedded")
    assert done.returncode == 1
    assert done.stderr.splitlines()[0] == (
        "lint:shell-embedded: actions/x/action.yml:9: run: block is not"
        " shfmt-formatted — run fix:shell-embedded"
    )


# A step sourcing the canon's writer and calling org_error with no
# arguments, which it reads: SC2119, a finding shellcheck can make only
# once it has followed the source into the canon (#1715, #1997). The path
# is the canon action's `path` output, which no tree the lint runs in
# holds.
SOURCED = [
    "set -euo pipefail",
    '. "${CANON_PATH}/mise/workflow-command.sh"',
    "[[ -n ${X:-} ]] || { org_error; exit 1; }",
]


def test_lint_actions_follows_the_canon_source(planted: Planted) -> None:
    """The task's own run: the finding at its line, and an untouched tree."""
    planted.plant({"actions/x/action.yml": run_step("Refuse", SOURCED)})
    done = planted.run_task("lint:actions")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "actions/x/action.yml:11:" in done.stdout
    assert "SC2119:info:3:22:" in done.stdout
    status = ["git", "status", "--porcelain", "--untracked-files=all"]
    after = subprocess.run(
        status, cwd=planted.tree, env=planted.env, capture_output=True, text=True
    )
    assert "??" not in after.stdout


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
