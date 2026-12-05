"""lint:hadolint and lint:trivy refuse a repository's escapes (#2415).

Each tool reads an escape from the repository it lints: hadolint a
`# hadolint ignore=` comment in the Dockerfile, trivy a `.trivyignore`
beside it. The belt refuses each with the tool's own switch,
`--disable-ignore-pragma` and `--ignorefile ""`. A row plants the
escape over the one finding it names and runs the task's own file
with the belt's real tool: the finding is read, and the task is red.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support

# Pinned by tag and asked for a package with no version: DL3018 and no
# other finding (measured on hadolint 2.15.1), with the comment that
# would have silenced it.
HADOLINT_IGNORED = """\
FROM alpine:3.20
# hadolint ignore=DL3018
RUN apk add --no-cache curl
USER 65534
"""
# A FROM scratch image with no health check: DS-0026 and no other
# finding (measured on trivy 0.76.2).
TRIVY_IGNORED = """\
FROM scratch
USER 65534:65534
"""

type Lint = Callable[[str, dict[str, str]], subprocess.CompletedProcess[str]]


@fixture
def lint(
    tmp_path: Path,
    env: support.Env,
    task_run: support.TaskRunner,
    track: support.Track,
) -> Lint:
    """Give a row a task's own file, run in a repository tracking its files.

    Returns:
        The runner: the task's name and the files to plant, in; the
        finished process, out.

    """

    def ran(task: str, planted: dict[str, str]) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "repo"
        tree.mkdir()
        for name, text in planted.items():
            (tree / name).write_text(text, encoding="utf-8")
        track(tree)
        as_mise = task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=env() | {"ORG_FINDINGS": ""} | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )

    return ran


@pytest.mark.parametrize(
    ("task", "planted", "finding"),
    [
        ("lint:hadolint", {"Dockerfile": HADOLINT_IGNORED}, "DL3018"),
        (
            "lint:trivy",
            {"Dockerfile": TRIVY_IGNORED, ".trivyignore": "DS-0026\n"},
            "DS-0026",
        ),
    ],
)
def test_the_escape_is_not_honoured(
    task: str, planted: dict[str, str], finding: str, lint: Lint
) -> None:
    """The finding the planted escape names is read, and the task is red."""
    done = lint(task, planted)
    assert done.returncode != 0, done.stdout + done.stderr
    assert finding in done.stdout, done.stdout + done.stderr
