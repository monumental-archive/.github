"""Rows for pytest_run.py: the line every pytest run of the belt's is (#2401).

The environment is stood in: pytest_env.py's own rows build it.
"""

import os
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
