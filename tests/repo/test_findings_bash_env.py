"""The finding writer reaches a task file through BASH_ENV (#1934).

The belt's `[env]` names `mise/findings.sh` in BASH_ENV, and no task
file sources it. These rows run a task file the way mise runs one,
through the `task_run` fixture: bash and the file (#2189),
MISE_TASK_NAME set, and BASH_ENV naming the belt's writer. They run
under the belt's bash and under `/bin/bash` (3.2 on macOS).

A body calls `org_finding`, and a bash the body starts calls it too:
both print the belt's form and append a record, which the reader of a
run's findings reads back (#3099). Without BASH_ENV the
same body has no writer, so the rows hold the variable, not some
other route. That the belt's `[env]` names the file beside the belt,
and `org_task`, are tests/unit/test_findings_bash_env.py's rows.

bash skips BASH_ENV for a `-c` string whose stdin is a socket, or with
SSH_CLIENT set, at a shell level under 2: its rsh/sshd branch reads
~/.bashrc and returns first (#1934). A task file is a script, not a
`-c` string, so the branch never runs for it: the file keeps the
writer where a plain `bash -c` loses it.
"""

import socket
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, finding_records, tree
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.repo import support as repo_support

WRITER = tree.MISE / "findings.sh"
SYSTEM_BASH = Path("/bin/bash")
TASK = "lint:demo"

BODY = """#!/usr/bin/env bash
set -euo pipefail
org_finding "a/b.toml" "is wrong" "first detail"
bash -c 'org_finding "" "said by a child"'
"""

PRINTED = f"{TASK}: a/b.toml: is wrong\n  first detail\n{TASK}: said by a child\n"

EXPECTED = [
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
        "detail": [],
    },
]


PROBE = "type -t org_finding || echo none"


def bashes() -> list[tuple[str, str]]:
    """List the bashes the rows run under: the belt's, and /bin/bash.

    Returns:
        Each bash's label and path.

    """
    out = [("belt bash", "bash")]
    if SYSTEM_BASH.exists():
        out.append(("/bin/bash", str(SYSTEM_BASH)))
    return out


class BashEnvRows:
    """A task file under BASH_ENV has the writer."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: repo_support.TaskRunner
    ) -> None:
        """Set up the rows' state."""
        self.task_run = task_run
        self.make_env = env
        self.root = tmp_path
        self.file = tmp_path / "out" / "job.jsonl"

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
            env=self.make_env(**env) | given,
            cwd=self.root,
        )


@pytest.fixture
def bash_env_rows(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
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
            argv, env=environ, input="", capture_output=True, text=True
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
            )
    assert "SHLVL" not in environ
    return done.stdout.strip()


@pytest.mark.usefixtures("bash_env_rows")
def test_socket_stdin_or_ssh_skips_bash_env_unless_a_file(
    env: support.Env, task_run: repo_support.TaskRunner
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
        for line in bash_env_rows.file.read_bytes().splitlines()
    ]
    assert records == EXPECTED


def test_a_record_the_shell_writes_reads_back(bash_env_rows: BashEnvRows) -> None:
    """The report's reader takes both records as the findings they are."""
    leg = bash_env_rows.file.parent / "legs" / "11"
    bash_env_rows.run_body("bash", ORG_FINDINGS=str(leg / "a.jsonl"))
    assert finding_records.read_findings(leg.parent) == (
        finding_records.Findings(
            (
                finding_records.Finding(
                    11, TASK, "a/b.toml", "is wrong", ("first detail",)
                ),
                finding_records.Finding(11, TASK, "", "said by a child"),
            ),
            (),
        )
    )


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
