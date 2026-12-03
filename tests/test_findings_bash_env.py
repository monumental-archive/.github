"""The finding writer reaches a task file through BASH_ENV (#1934).

The belt's `[env]` names `mise/findings.sh` in BASH_ENV, and no task
file sources it. These rows run a task file the way mise runs one,
through the `task_run` fixture: bash and the file (#2189),
MISE_TASK_NAME set, and BASH_ENV naming the belt's writer. They run
under the belt's bash and under `/bin/bash` (3.2 on macOS).

A body calls `org_finding`, and a bash the body starts calls it too:
both print the belt's form and append a record. Without BASH_ENV the
same body has no writer, so the rows hold the variable, not some
other route. The belt's `[env]` names the file beside the belt.

bash skips BASH_ENV for a `-c` string whose stdin is a socket, or with
SSH_CLIENT set, at a shell level under 2: its rsh/sshd branch reads
~/.bashrc and returns first (#1934). A task file is a script, not a
`-c` string, so the branch never runs for it: the file keeps the
writer where a plain `bash -c` loses it.

A script run outside `mise run` states its task with `org_task`
(#1979), and a Python child it starts records under that name, not
its own file's: the export is the function's, so no site can forget it.
"""

import socket
import subprocess
import tempfile
from pathlib import Path

import pytest

from belt import decoded
from belt.testing.typed_pytest import fixture
from tests import support

MISE = support.MISE
WRITER = MISE / "findings.sh"
SYSTEM_BASH = Path("/bin/bash")
TASK = "lint:demo"

BODY = """#!/usr/bin/env bash
set -euo pipefail
org_finding "a/b.toml" "is wrong" "first detail"
bash -c 'org_finding "" "said by a child"'
"""

PRINTED = f"{TASK}: a/b.toml: is wrong\n  first detail\n{TASK}: said by a child\n"

NO_DETAIL: list[str] = []
EXPECTED: list[dict[str, object]] = [
    {
        "v": 1,
        "task": TASK,
        "subject": "a/b.toml",
        "message": "is wrong",
        "detail": ["first detail"],
    },
    {
        "v": 1,
        "task": TASK,
        "subject": "",
        "message": "said by a child",
        "detail": NO_DETAIL,
    },
]


PROBE = "type -t org_finding || echo none"

PLANTED = """. "$1"
org_task test:planted
"$2" "$3"
"""

# The child prints the task it was handed, as the finding writer reads
# it (tests/test_findings.py holds the writer to MISE_TASK_NAME).
CHILD = 'printf "%s: m\\n" "${MISE_TASK_NAME-unset}" >&2\n'


def config() -> dict[str, object]:
    """Read the belt's config.

    Returns:
        Its top-level tables.

    """
    return decoded.load_toml((MISE / "config.toml").read_bytes())


def bashes() -> list[tuple[str, str]]:
    """List the bashes the rows run under: the belt's, and /bin/bash.

    Returns:
        Each bash's label and path.

    """
    out = [("belt bash", str(support.tool("bash")))]
    if SYSTEM_BASH.exists():
        out.append(("/bin/bash", str(SYSTEM_BASH)))
    return out


class BashEnvRows:
    """A task file under BASH_ENV has the writer."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Set up the rows' state."""
        self.task_run = task_run
        self.make_env = env
        self.set_up_tmp(tmp_path)
        self.set_up_test_bash_env_rows(tmp_path)

    def set_up_tmp(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def set_up_test_bash_env_rows(self, tmp_path: Path) -> None:
        """Give each row a directory of its own."""
        self.root = Path(str(tmp_path))
        self.file = self.root / "out" / "job.jsonl"

    def run_body(
        self,
        bash: str,
        *,
        writer: bool = True,
        **env: str,
    ) -> subprocess.CompletedProcess[str]:
        """Run BODY as mise runs a task file, under one bash.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(TASK, BODY)
        given = dict(as_mise.env)
        if not writer:
            given.pop("BASH_ENV")
        return subprocess.run(
            [bash, *as_mise.argv[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.make_env(PYTHONUTF8="1", **env) | given,
            check=False,
            cwd=self.root,
        )


@fixture
def bash_env_rows(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> BashEnvRows:
    """Give each row its own BashEnvRows.

    Returns:
        The row's BashEnvRows.

    """
    return BashEnvRows(tmp_path, env=env, task_run=task_run)


def probe(argv: list[str], *, ssh: bool, env: support.Env) -> str:
    """Ask a bash whether it has the writer, its stdin a socket or not.

    With `ssh`, stdin is a pipe and SSH_CLIENT is set; without, stdin
    is one end of a socket pair. Either way no SHLVL is set.

    Returns:
        `function` with the writer, `none` without.

    """
    environ = env() | {"BASH_ENV": str(WRITER)}
    if ssh:
        environ["SSH_CLIENT"] = "192.0.2.1 50000 22"
        done = subprocess.run(
            argv, env=environ, input="", capture_output=True, text=True, check=False
        )
    else:
        near, far = socket.socketpair()
        with near, far:
            done = subprocess.run(
                argv,
                env=environ,
                stdin=far.fileno(),
                capture_output=True,
                text=True,
                check=False,
            )
    assert "SHLVL" not in environ
    return done.stdout.strip()


@pytest.mark.usefixtures("bash_env_rows")
def test_socket_stdin_or_ssh_skips_bash_env_unless_a_file(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A plain `bash -c` loses the writer there; a task file keeps it."""
    shell = task_run(TASK, f"#!/usr/bin/env bash\n{PROBE}\n").argv
    for _label, bash in bashes():
        for ssh in (False, True):
            assert probe([bash, "-c", PROBE], ssh=ssh, env=env) == "none"
            assert probe([bash, *shell[1:]], ssh=ssh, env=env) == "function"


@pytest.mark.parametrize(
    "bash", [pytest.param(bash, id=label) for label, bash in bashes()]
)
def test_a_body_and_its_child_bash_have_the_writer(
    bash_env_rows: BashEnvRows, bash: str
) -> None:
    """BASH_ENV gives the body and a bash it starts org_finding."""
    bash_env_rows.file.unlink(missing_ok=True)
    done = bash_env_rows.run_body(bash, ORG_FINDINGS=str(bash_env_rows.file))
    assert done.returncode == 0, done.stderr
    assert done.stderr == PRINTED
    records = [
        decoded.as_object(decoded.load_json(line), "a record")
        for line in bash_env_rows.file.read_text(encoding="utf-8").splitlines()
    ]
    assert records == EXPECTED


@pytest.mark.parametrize(
    "bash", [pytest.param(bash, id=label) for label, bash in bashes()]
)
def test_without_bash_env_a_body_has_no_writer(
    bash_env_rows: BashEnvRows, bash: str
) -> None:
    """The same body with no BASH_ENV dies on the missing name."""
    done = bash_env_rows.run_body(bash, writer=False)
    assert done.returncode == support.NOT_FOUND
    assert "org_finding: command not found" in done.stderr


@pytest.mark.usefixtures("bash_env_rows")
def test_the_belt_names_its_writer_in_bash_env() -> None:
    """`[env]` names findings.sh beside the belt, empty with no belt."""
    env = decoded.as_object(config()["env"], "env")
    assert (
        env["BASH_ENV"]
        == "{% if env.ORG_BELT_DIR %}{{ env.ORG_BELT_DIR }}/findings.sh{% endif %}"
    )
    assert WRITER.is_file()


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
        (root / "planted.sh").write_text(PLANTED, encoding="utf-8")
        (root / "child.sh").write_text(CHILD, encoding="utf-8")
        given = make_env(PYTHONUTF8="1", ORG_FINDINGS="", **env)
        if "MISE_TASK_NAME" not in env:
            assert "MISE_TASK_NAME" not in given
        return subprocess.run(
            [
                str(support.tool("bash")),
                str(root / "planted.sh"),
                str(WRITER),
                str(support.tool("bash")),
                str(root / "child.sh"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=given,
            check=False,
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
