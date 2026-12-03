"""Table tests for lint:belt-current: this machine's mise against CI's.

`belt belt-current` reads the mise version CI runs from the belt's own
ci.yml and compares this machine's: older is red, newer is a note,
equal is one line. Whether the belt answering is the tree's pin is not
this command's (#1988): every belt task refuses another pin's belt, and
tests/test_belt_refused.py holds that.

Each row plants a canon tree's ci.yml and a stub `mise` on PATH that
answers the row's version, then calls the command's `main` in this
process; each branch's row asserts its whole message. One row runs the
task's own file, in a repository whose gate stub pins another tree.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import belt_current
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:belt-current"
SH = support.tool("sh")
MISE_VERSION = "2026.11.7"
CI = (
    "jobs:\n  gate:\n    steps:\n"
    "      - uses: jdx/mise-action@" + "c" * 40 + " # v5\n"
    f"        with:\n          version: {MISE_VERSION}\n"
)


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Current:
    """A planted canon tree and stub mise; the command's verdict."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Plant a canon tree pinning CI's mise, and an empty stub dir."""
        self.monkeypatch = monkeypatch
        self.canon = tmp_path / "canon"
        self.workflows = self.canon / ".github" / "workflows"
        self.workflows.mkdir(parents=True)
        self.ci = self.workflows / "ci.yml"
        self.ci.write_text(CI, encoding="utf-8")
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        # The suite's PATH, for the task row's bash; the rows' own holds
        # the stub alone, so no real mise answers for it.
        self.path = f"{self.stubs}{os.pathsep}{os.environ['PATH']}"
        monkeypatch.setenv("PATH", str(self.stubs))

    def mise(self, body: str) -> None:
        """Put a stub `mise` on PATH whose shell body is `body`."""
        stub = self.stubs / "mise"
        stub.write_text(f"#!{SH}\n{body}\n", encoding="utf-8")
        stub.chmod(0o755)

    def answers(self, version: str) -> None:
        """Put a stub `mise` on PATH that answers `version`."""
        self.mise(f'echo "{version} macos-arm64 (2026-11-11)"')


@fixture
def current(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Current:
    """Give each row its own Current.

    Returns:
        The row's Current.

    """
    return Current(tmp_path, monkeypatch)


def verdict(
    current: Current, capfd: pytest.CaptureFixture[str]
) -> tuple[int, str, str]:
    """Run the command on the planted ci.yml.

    Returns:
        Its status, stdout and stderr.

    """
    status = belt_current.main([str(current.ci)])
    out, err = capfd.readouterr()
    return status, out, err


def test_the_same_mise_is_one_line(
    current: Current, capfd: pytest.CaptureFixture[str]
) -> None:
    """CI's own version: green, in one line naming both."""
    current.answers(MISE_VERSION)
    assert verdict(current, capfd) == (
        0,
        f"lint:belt-current: mise {MISE_VERSION}; CI runs {MISE_VERSION}\n",
        "",
    )


def test_an_older_mise_is_red(
    current: Current, capfd: pytest.CaptureFixture[str]
) -> None:
    """Older than CI's, by number not by text: red, naming the self-update."""
    current.answers("2026.8.3")
    assert verdict(current, capfd) == (
        belt_current.EXIT_RED,
        "",
        (
            f"lint:belt-current: this machine runs mise 2026.8.3; CI runs"
            f" {MISE_VERSION}.\n"
            "  mise keeps the tools current and never updates itself, and an older\n"
            "  mise reads the lockfile and the registry differently. Run:\n"
            f"    mise self-update {MISE_VERSION}\n"
        ),
    )


def test_a_newer_mise_is_a_note(
    current: Current, capfd: pytest.CaptureFixture[str]
) -> None:
    """Newer than CI's: a note, then green."""
    current.answers("2026.12.1")
    assert verdict(current, capfd) == (
        0,
        (
            f"belt-current: note — mise 2026.12.1 here is newer than CI's"
            f" {MISE_VERSION}\n"
            f"lint:belt-current: mise 2026.12.1; CI runs {MISE_VERSION}\n"
        ),
        "",
    )


def test_a_missing_ci_yml_is_red(
    current: Current, capfd: pytest.CaptureFixture[str]
) -> None:
    """No ci.yml in the canon tree: red, naming the incomplete tree."""
    current.answers(MISE_VERSION)
    current.ci.unlink()
    assert verdict(current, capfd) == (
        belt_current.EXIT_RED,
        "",
        (
            f"lint:belt-current: {current.ci} is missing, so the mise version CI"
            " runs cannot\n"
            "  be read. The belt's canon tree is incomplete.\n"
        ),
    )


@pytest.mark.parametrize(
    "text",
    [
        "jobs: {}\n",
        (
            "        with:\n          version: 2026.11.7\n"
            "      - uses: jdx/mise-action@v5\n"
        ),
        "      - uses: jdx/mise-action@v5\nversion: 2026.11.7\n",
        "      - uses: jdx/mise-action@v5\n          version:\n",
    ],
    ids=["no step", "pin before the step", "unindented pin", "empty pin"],
)
def test_no_pin_is_red(
    current: Current, capfd: pytest.CaptureFixture[str], text: str
) -> None:
    """No version after a mise-action step: red, nothing to compare."""
    current.answers(MISE_VERSION)
    current.ci.write_text(text, encoding="utf-8")
    assert verdict(current, capfd) == (
        belt_current.EXIT_RED,
        "",
        (
            f"lint:belt-current: no mise-action version pin found in {current.ci}\n"
            "  (lint:installer-pinned requires one), so there is nothing to compare.\n"
        ),
    )


@pytest.mark.parametrize(
    "body",
    [None, "exit 3", "exit 0", 'echo " x"'],
    ids=["no mise", "mise fails", "mise says nothing", "no first word"],
)
def test_an_unreadable_mise_is_red(
    current: Current, capfd: pytest.CaptureFixture[str], body: str | None
) -> None:
    """No mise on PATH, or none that answers: red, by name."""
    if body is not None:
        current.mise(body)
    assert verdict(current, capfd) == (
        belt_current.EXIT_RED,
        "",
        "lint:belt-current: could not read this machine's mise version\n",
    )


def test_no_workflow_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """No ci.yml named: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        belt_current.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt belt-current: error: the following arguments are required: CI_WORKFLOW"
    )


def test_the_task_reads_the_canons_ci_yml(
    current: Current,
    tmp_path: Path,
    env: support.Env,
    canon: support.Canon,
    task_run: support.TaskRunner,
) -> None:
    """The task's file, in a repository pinning another tree: green (#1988)."""
    current.answers(MISE_VERSION)
    current.monkeypatch.setenv("PATH", current.path)
    tree = canon(tmp_path / "tree", stubs={".github/workflows/ci.yml": CI})
    repo = tmp_path / "repo"
    workflows = repo / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "gate.yml").write_text(
        "jobs:\n  ci:\n    uses: example-org/.github/.github/workflows/"
        f"ci.yml@{'b' * 40} # v1.3.0\n",
        encoding="utf-8",
    )
    as_mise = task_run(TASK)
    environ = env(
        tmp_path,
        ORG_CANON_DIR=str(tree),
        ORG_PYTHON=sys.executable,
        PATH=current.path,
    )
    done = subprocess.run(
        as_mise.argv,
        cwd=repo,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == (
        f"lint:belt-current: mise {MISE_VERSION}; CI runs {MISE_VERSION}\n"
    )


def test_an_unset_canon_is_red_by_name(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> None:
    """The task's file with no ORG_CANON_DIR: bash names the missing belt."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(tmp_path, ORG_CANON_DIR="", ORG_PYTHON=sys.executable) | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 1
    assert done.stderr.endswith(
        "ORG_CANON_DIR: unset — no belt (CI: MISE_GLOBAL_CONFIG_FILE;"
        " local: lefthook run post-checkout)\n"
    ), done.stderr
