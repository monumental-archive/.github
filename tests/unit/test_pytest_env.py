"""Rows for pytest_env.py: the belt's pytest environment, built from its lock (#2498).

Each row calls `pytest_env.python` in this process with the module's
`MISE` naming a belt: the canon's own, whose tracked project the suite
runs in, or a planted one. A refusal row asserts the whole finding.
One row shows ORG_BELT_DIR is not read (#2638).
"""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, pytest_env
from belt.tree import MISE
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "test:python-properties"
LABEL = TASK
PYTHON3 = support.tool("python3")
UV = support.tool("uv")


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as a task runs it, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def path_of(tmp_path: Path, *tools: str) -> str:
    """Plant a PATH holding only the named tools.

    Returns:
        The directory, a PATH of one entry.

    """
    bins = tmp_path / "bin"
    bins.mkdir()
    for tool in tools:
        (bins / Path(tool).name).symlink_to(tool)
    return str(bins)


def test_the_tracked_project_builds_every_package(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon's project: its interpreter, which imports all five packages."""
    python = pytest_env.python(LABEL)
    assert capfd.readouterr() == ("", "")
    assert python == str(MISE / "pytest" / ".venv" / "bin" / "python")
    done = subprocess.run(
        [python, "-c", "import pytest, xdist, coverage, hypothesis, mutmut"],
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")


@pytest.fixture
def unlocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant a belt whose project has a pyproject.toml and no uv.lock.

    Returns:
        The project's directory.

    """
    project = tmp_path / "belt" / "pytest"
    project.mkdir(parents=True)
    shutil.copy(MISE / "pytest" / "pyproject.toml", project)
    monkeypatch.setattr(pytest_env, "MISE", project.parent)
    monkeypatch.setenv("PATH", path_of(tmp_path, PYTHON3, UV))
    return project


def test_a_project_with_no_lock_is_refused_in_uvs_words(
    unlocked: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pyproject.toml and no uv.lock: uv's refusal carried whole, under the leg."""
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.python(f"{TASK}: python")
    refused.value.write()
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: python: the pytest environment ({unlocked}) cannot be built from"
            " its lock:\n"
            "  error: Unable to find lockfile at `uv.lock`, but `--locked` was"
            " provided. To create a lockfile, run `uv lock` or `uv sync`"
            " without the flag.\n"
        ),
    )


def test_the_variable_is_not_read(
    unlocked: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """ORG_BELT_DIR and ORG_CANON_DIR naming an empty tree: the planted belt."""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("ORG_BELT_DIR", str(empty))
    monkeypatch.setenv("ORG_CANON_DIR", str(empty))
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.python(LABEL)
    refused.value.write()
    assert capfd.readouterr().err.startswith(
        f"{TASK}: the pytest environment ({unlocked}) cannot be built from"
    )


def test_no_python3_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `python3` on PATH: refused with the remedy."""
    monkeypatch.setenv("PATH", path_of(tmp_path, UV))
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.python(LABEL)
    refused.value.write()
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: python3 missing — the pytest environment is built on"
            " the belt's python pin; run: mise install\n"
        ),
    )


def test_no_uv_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `uv` on PATH: the remedy, one finding through the launcher (#2675)."""
    monkeypatch.setenv("PATH", path_of(tmp_path, PYTHON3))
    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setattr(findings, "_count", [0])

    class Command:
        """A command whose main builds the pytest environment."""

        @staticmethod
        def main(argv: list[str]) -> int:
            """Build it.

            Returns:
                0, never reached: the build refuses.

            """
            assert not argv
            pytest_env.python(LABEL)
            return 0

    def found(command: str) -> Command:
        assert command == "planted"
        return Command()

    monkeypatch.setattr(launcher, "found", found)
    assert launcher.launch(["planted"]) == 1
    assert capfd.readouterr() == (
        "",
        f"{TASK}: uv missing — the belt pins aqua:astral-sh/uv; run: mise install\n",
    )
    assert findings.written() == 1


@pytest.mark.parametrize(
    ("label", "subject"),
    [
        ("audit:mutants: python: leg", "python: leg"),
        ("other: python", ""),
        ("audit:mutants", ""),
    ],
)
def test_the_label_adds_what_follows_the_task_s_name(
    label: str, subject: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rest after the task's own name and ": ", else nothing (#1934)."""
    monkeypatch.setenv("MISE_TASK_NAME", "audit:mutants")
    assert findings.leg(label) == subject


def test_the_leg_heads_the_finding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A caller's leg is the finding's subject, after the task's name."""
    monkeypatch.setenv("PATH", path_of(tmp_path, PYTHON3))
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.python(f"{TASK}: python")
    refused.value.write()
    assert capfd.readouterr().err.startswith(f"{TASK}: python: uv missing — ")


def stand_in_python(tmp_path: Path, version: str) -> str:
    """Plant a PATH whose `python3` answers `--version` with `version`.

    Returns:
        The directory, a PATH of one entry.

    """
    bins = tmp_path / version
    bins.mkdir()
    stub = bins / "python3"
    stub.write_text(f"#!/bin/sh\necho 'Python {version}'\n")
    stub.chmod(0o755)
    return str(bins)


def test_the_key_is_the_lock_and_the_suites_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same lock and Python name one key; a new Python, or lock, another."""
    lock = tmp_path / "belt" / "pytest" / "uv.lock"
    lock.parent.mkdir(parents=True)
    lock.write_bytes(b"version = 1\n")
    monkeypatch.setattr(pytest_env, "MISE", lock.parent.parent)
    monkeypatch.setenv("PATH", stand_in_python(tmp_path, "3.14.1"))
    first = pytest_env.key(LABEL)
    assert first == hashlib.sha256(b"version = 1\nPython 3.14.1\n").hexdigest()
    assert pytest_env.key(LABEL) == first
    monkeypatch.setenv("PATH", stand_in_python(tmp_path, "3.14.2"))
    bumped = pytest_env.key(LABEL)
    lock.write_bytes(b"version = 2\n")
    relocked = pytest_env.key(LABEL)
    assert first != bumped != relocked != first


def test_no_python3_names_no_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `python3` on PATH: the key is refused with the same remedy."""
    monkeypatch.setenv("PATH", path_of(tmp_path, UV))
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.key(LABEL)
    refused.value.write()
    assert capfd.readouterr().err == (
        f"{TASK}: python3 missing — the pytest environment is built on"
        " the belt's python pin; run: mise install\n"
    )


def test_a_python3_that_cannot_say_its_version_names_no_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A `python3` that exits non-zero (mise's shim, unconfigured): its words."""
    bins = tmp_path / "bin"
    bins.mkdir()
    stub = bins / "python3"
    stub.write_text("#!/bin/sh\necho 'mise ERROR no python configured' >&2\nexit 1\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bins))
    with pytest.raises(findings.RefusedError) as refused:
        pytest_env.key(f"{TASK}: python")
    refused.value.write()
    assert capfd.readouterr().err == (
        f"{TASK}: python: {stub} cannot say its version, so the environment has no"
        " key:\n"
        "  mise ERROR no python configured\n"
    )
