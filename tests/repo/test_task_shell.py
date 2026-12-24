"""Every task fails on error, by default (#401, #1745, #2189).

The belt's tasks ran under `bash -c`, so a body whose middle command
failed went on to its last line and reported that line's status: a
check could fail and the task still pass. #401 pinned the task shell to
`bash -euo pipefail -c` as `[task_config] shell`. Task shell lives in
files now (#2189), and a file runs on its shebang, so the flags moved
into the file: every task file opens `#!/usr/bin/env bash` then
`set -euo pipefail`.

The first table runs a failing command, a failing pipeline and an unset
name under that opening, as a file: each stops before its last line,
and each run is red. The second holds every belt task file to the
opening. The third runs mise for real, in a planted repository whose
own task is a file in mise-tasks/ and which loads the belt through a
clone's `conf.d` link.

The last rows run lint:task-shell's nested-mise check over the real
`lint:badges` task file, whose derivation runs without one (#394). The
check's own rows are tests/unit/test_task_shell.py's.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import task_shell
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

TASKS = repo_support.MISE / "tasks"
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"
# Each failure, then the line that must never run.
BODIES = {
    "a failing command": "false\necho reached\n",
    "a failing pipeline": "false | cat\necho reached\n",
    "an unset name": 'echo "${ORG_NEVER_SET}"\necho reached\n',
}
# What mise prints for a setting it refuses from a non-global file.
REFUSED = "ignored for security reasons"


# The opening stops a file at its first failure (#401).
@pytest.mark.parametrize(
    "body", [pytest.param(body, id=what) for what, body in BODIES.items()]
)
def test_the_opening_stops_at_the_first_failure(
    body: str, env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """No file reaches its last line, and each run is red."""
    as_mise = task_run("lint:demo", OPENING + body)
    done = subprocess.run(
        as_mise.argv,
        env=env() | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert "reached" not in done.stdout
    assert done.returncode != 0


# Every belt task file carries the opening, so no task is the one that
# runs without it.
@pytest.mark.parametrize(
    "path",
    [
        pytest.param(path, id=str(path.relative_to(TASKS)))
        for path in sorted(TASKS.rglob("*"))
        if path.is_file()
    ],
)
def test_every_belt_task_file_opens_strict(path: Path) -> None:
    """The bash shebang, then `set -euo pipefail` before any command."""
    lines = path.read_text().splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    code = [x for x in lines[1:] if x.strip() and not x.lstrip().startswith("#")]
    assert code[0] == "set -euo pipefail"
    assert path.stat().st_mode & 0o111


class ALinkedCloneWithAFileTask:
    """A real mise, the belt as a clone's link, no global config (#1745)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@pytest.fixture
def a_linked_clone_with_a_file_task(tmp_path: Path) -> ALinkedCloneWithAFileTask:
    """Give each row its own ALinkedCloneWithAFileTask.

    Returns:
        The row's ALinkedCloneWithAFileTask.

    """
    return ALinkedCloneWithAFileTask(tmp_path)


def test_a_file_task_stops_and_the_belt_sets_nothing_refused(
    a_linked_clone_with_a_file_task: ALinkedCloneWithAFileTask,
    belt: repo_support.Belt,
    env: support.Env,
) -> None:
    """The failing pipeline reds the task, and mise warns of nothing."""
    tmp = Path(tempfile.mkdtemp(dir=a_linked_clone_with_a_file_task.tmp)).resolve()
    repo = tmp / "repo"
    conf = repo / ".config" / "mise" / "conf.d"
    conf.mkdir(parents=True)
    belt_dir = belt(tmp / "belt")
    (conf / "belt.toml").symlink_to(belt_dir / "config.toml")
    task = repo / "mise-tasks" / "t"
    task.parent.mkdir()
    task.write_text(OPENING + "false | cat\necho reached\n")
    task.chmod(0o755)
    (tmp / "config").mkdir()
    subprocess.run(
        ["git", "init", "-q", "."],
        cwd=repo,
        env=env(),
        check=True,
    )
    environ = env(
        MISE_CONFIG_DIR=str(tmp / "config"),
        XDG_CONFIG_HOME=str(tmp / "config"),
        MISE_CEILING_PATHS=str(tmp),
        MISE_TRUSTED_CONFIG_PATHS=str(tmp),
        MISE_OFFLINE="1",
        MISE_YES="1",
        MISE_AUTO_INSTALL="0",
        MISE_TASK_RUN_AUTO_INSTALL="0",
    )
    done = subprocess.run(
        ["mise", "run", "t"],
        cwd=repo,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert "reached" not in done.stdout, out
    assert "[t]" in out, out
    assert REFUSED not in out


# lint:badges never runs fix:badges through a nested mise (#394): the
# derivation is `belt badges` (belt/badges.py), which both tasks start.
# These rows run the check over the REAL task file, as it is and with
# #394's old line put back.
BADGES = repo_support.task_file("lint:badges")
BADGES_NOW = (
    '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" badges lint\n'
)
BADGES_OLD = "mise run fix:badges > /dev/null\n"


def badges_findings(source: str) -> list[str]:
    """Run the check over lint:badges' file holding `source`.

    Returns:
        The findings.

    """
    body = task_shell.TaskBody("mise/config.toml", "lint:badges", BADGES, source)
    return task_shell.nested([body])


def test_the_belt_as_it_is_runs_the_derivation_directly() -> None:
    """The real file starts the belt's derivation, and the check is silent."""
    source = BADGES.read_text()
    assert badges_findings(source) == []
    assert source.count(BADGES_NOW) == 1


def test_the_old_nested_call_is_named() -> None:
    """#394's line, back in the real file, is refused by task name."""
    source = BADGES.read_text().replace(BADGES_NOW, BADGES_OLD)
    found = badges_findings(source)
    assert len(found) == 1, found
    assert ": lint:badges: the task executes `mise run` — a nested mise" in found[0]
