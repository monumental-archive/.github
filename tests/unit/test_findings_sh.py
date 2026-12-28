"""A bare script names its task (#1934).

A script run outside `mise run` states its task with `org_task`
(#1979), and a child it starts records under that name, not its own
file's: the export is the function's, so no site can forget it.
"""

import subprocess
import tempfile
from pathlib import Path

from belt import tree
from tests.support import shared as support

WRITER = tree.MISE / "findings.sh"

PLANTED = """. "$1"
org_task test:planted
"$2" "$3"
"""


# The child prints the task it was handed, as the finding writer reads
# it (tests/unit/test_findings.py holds the writer to MISE_TASK_NAME).
CHILD = 'printf "%s: m\\n" "${MISE_TASK_NAME-unset}" >&2\n'


# `org_task` names a bare script's task for every child (#1979).
def run_planted(
    *, make_env: support.Env, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run a script that sources the writer, then starts a child.

    Returns:
        The finished process.

    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "planted.sh").write_text(PLANTED)
        (root / "child.sh").write_text(CHILD)
        given = make_env(ORG_FINDINGS="", **env)
        if "MISE_TASK_NAME" not in env:
            assert "MISE_TASK_NAME" not in given
        return subprocess.run(
            [
                "bash",
                str(root / "planted.sh"),
                str(WRITER),
                support.tool("bash"),
                str(root / "child.sh"),
            ],
            capture_output=True,
            text=True,
            env=given,
            cwd=root,
        )


def test_a_bare_script_names_its_task_to_a_child(env: support.Env) -> None:
    """With no MISE_TASK_NAME, the child is handed the script's task."""
    done = run_planted(make_env=env)
    assert done.returncode == 0, done.stderr
    assert done.stderr == "test:planted: m\n"


def test_a_name_mise_gave_wins(env: support.Env) -> None:
    """Under mise run, mise's own name reaches the child unchanged."""
    done = run_planted(MISE_TASK_NAME="lint:demo", make_env=env)
    assert done.returncode == 0, done.stderr
    assert done.stderr == "lint:demo: m\n"
