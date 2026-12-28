"""The gate's source controls, run from the canon's tree (#3546).

`gate (source controls)` is the job a signed source level rests on: it
judges the sign-offs and the capability boundary by the canon's own
commands, never by the caller's mise tasks. Each row plants a repository
whose own tasks replace both lints with nothing, and runs the job's `run:`
lines there, read out of ci.yml, so what is held is the code that ships.
That `ci` needs the job is tests/repo/test_gate_verdict.py's.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "ci.yml"
SIGN_OFF = f"Signed-off-by: {support.IDENTITY_NAME} <{support.IDENTITY_EMAIL}>"
NOTHING = "#!/usr/bin/env bash\nset -euo pipefail\n"
MINTS = """\
"on": workflow_call
jobs:
  mint:
    permissions:
      id-token: write
"""


def job_steps() -> list[dict[str, object]]:
    """Read the job's steps, as ci.yml writes them.

    Returns:
        Each step, in order.

    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    return workflow_yaml.steps(jobs["source-controls"])


class Caller:
    """A repository whose own tasks do nothing under the two lints' names."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Plant it, its base one commit and nothing of `origin`."""
        self.dir = root
        self.env = env
        for name in ("dco", "capability-boundary"):
            task = root / "mise-tasks" / "lint" / name
            task.parent.mkdir(parents=True, exist_ok=True)
            task.write_text(NOTHING)
            task.chmod(0o755)
        (root / "mise.toml").write_text(repo_support.delivered())
        self.git("init", "-q", "-b", "feature")
        self.base = self.commit("chore: base")

    def git(self, *args: str) -> str:
        """Run git in the tree.

        Returns:
            Its standard output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.dir,
            env=self.env(),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(self, message: str) -> str:
        """Commit everything in the tree.

        Returns:
            The commit's sha.

        """
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def judged(self, command: str) -> tuple[int, str, str]:
        """Run the job's one step that starts a belt command, in the tree.

        Returns:
            Its status, standard output and standard error.

        """
        (run,) = [
            text
            for step in job_steps()
            if command in repo_support.launched(text := str(step.get("run", "")))
        ]
        done = subprocess.run(
            ["bash", "-c", run],
            cwd=self.dir,
            env=self.env(
                CANON_PATH=str(repo_support.CANON),
                BASE=self.base,
                GITHUB_EVENT_NAME="merge_group",
            ),
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout, done.stderr


@pytest.fixture
def caller(tmp_path: Path, env: support.Env) -> Caller:
    """Plant the repository.

    Returns:
        It.

    """
    root = tmp_path / "caller"
    root.mkdir()
    return Caller(root, env=env)


def test_an_unsigned_commit_is_found_past_a_task_of_the_same_name(
    caller: Caller,
) -> None:
    """`mise-tasks/lint/dco` does nothing, and the finding stands."""
    sha = caller.commit("fix: unsigned")
    assert caller.judged("dco") == (
        1,
        "",
        (
            "dco: commits missing a sign-off matching their author:"
            f" {sha[:8]}\n"
            "  fix with: git commit -s   (or: git rebase --signoff origin/main)\n"
        ),
    )


def test_a_signed_off_commit_passes(caller: Caller) -> None:
    """The commits judged are the ones after the event's base."""
    caller.commit(f"fix: signed\n\n{SIGN_OFF}")
    assert caller.judged("dco") == (0, "lint:dco: 1 commits signed off\n", "")


def test_an_unmarked_identity_is_found_past_a_task_of_the_same_name(
    caller: Caller,
) -> None:
    """`mise-tasks/lint/capability-boundary` does nothing, and it is red."""
    workflow = caller.dir / ".github" / "workflows" / "mint.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(MINTS)
    caller.commit("feat: mint")
    assert caller.judged("capability-boundary") == (
        1,
        "",
        (
            "capability-boundary: workflow_call workflow holds id-token\n"
            "  without a capability-boundary marker: .github/workflows/mint.yml\n"
        ),
    )


def test_the_job_starts_the_canons_commands_and_nothing_else() -> None:
    """The caller's checkout, the canon's tree with yq, and the two commands.

    `dco` is handed the event's own base, and each control gives its
    verdict whatever the other found.
    """
    checkout, canon, signed, boundary = job_steps()
    assert decoded.as_str(checkout["uses"], "uses").startswith("actions/checkout@")
    assert decoded.as_object(checkout["with"], "with") == {
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    assert canon["uses"] == "$/.github/actions/canon"
    assert canon["with"] == {"tools": "yq"}
    event = "github.event.pull_request.base.sha || github.event.merge_group.base_sha"
    assert signed["env"] == repo_support.CANON_PATH | {"BASE": f"${{{{ {event} }}}}"}
    assert signed["run"] == 'python -I "${CANON_PATH:?}" dco --base "${BASE}"'
    assert boundary["env"] == repo_support.CANON_PATH
    assert boundary["if"] == "${{ !cancelled() }}"
    assert boundary["run"] == 'python -I "${CANON_PATH:?}" capability-boundary'
