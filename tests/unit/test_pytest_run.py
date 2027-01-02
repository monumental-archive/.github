"""Rows for pytest_run.py: the line every pytest run of the belt's is (#2401).

The environment is stood in: pytest_env.py's own rows build it. The row
that runs pytest runs it on the environment this suite runs in.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from belt import pytest_env, pytest_run
from belt.no_repository import NO_REPOSITORY
from belt.tree import MISE
from tests.support.measured import VENV, ExecdError, recorded


@pytest.fixture
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name an interpreter in place of building the environment."""
    monkeypatch.setattr(pytest_env, "python", lambda: VENV)


pytestmark = pytest.mark.usefixtures("_environment")


def own() -> list[str]:
    """Spell the belt's own arguments.

    Returns:
        The delivered configuration, then the working directory as root.

    """
    return ["-c", str(MISE / "pytest.toml"), "--rootdir", str(Path.cwd())]


def test_a_command_is_a_module_of_the_environment() -> None:
    """Under what is named, the command's own arguments first."""
    assert pytest_run.command(["pytest", "-q"], "-m", "coverage") == [
        *(VENV, "-m", "coverage", "-m", "pytest", "-q"),
        *own(),
    ]


def test_the_belts_arguments_go_before_the_terminator() -> None:
    """After `--` pytest would read each as a path (#4037)."""
    assert pytest_run.command(["pytest", "-q", "--", "-odd.py"]) == [
        *(VENV, "-m", "pytest", "-q"),
        *own(),
        *("--", "-odd.py"),
    ]


def test_the_real_pytest_collects_a_file_after_the_terminator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path that begins with a dash is a path there, and its test is found."""
    (tmp_path / "-odd.py").write_text("def test_it():\n    pass\n")
    monkeypatch.setattr(pytest_env, "python", lambda: sys.executable)
    monkeypatch.chdir(tmp_path)
    command = pytest_run.command(["pytest", "--collect-only", "-q", "--", "-odd.py"])
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines()[0] == "-odd.py::test_it"


def test_pytest_run_becomes_pytest_with_the_belts_arguments_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Options before paths, as given, and a `-c` of theirs before the belt's."""
    monkeypatch.setattr(os, "execvpe", recorded)
    given = ["-v", "-n", "auto", "-c", "own.toml", "--durations=0", "tests/x"]
    with pytest.raises(ExecdError) as became:
        pytest_run.main(given)
    assert became.value.argv == [VENV, "-m", "pytest", *given, *own()]
    assert became.value.env == os.environ | NO_REPOSITORY
