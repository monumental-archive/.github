"""Table tests for `belt own-config`, and for what holds a mise (#3550)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from belt import own_config

HELD = {
    "MISE_CONFIG_DIR": "/temp/gate-config",
    "MISE_IGNORED_CONFIG_PATHS": "/work/repo",
    "MISE_TASK_DISABLE_PATHS": "/work/repo",
    "MISE_CEILING_PATHS": "/work/repo",
    "ORG_GATE_CHECKOUT": "/work/repo",
}
# Writes the names of HELD it was started with, then ends 3.
SAYS = f"""\
import os
print([name for name in {[*HELD]} if name in os.environ])
raise SystemExit(3)
"""


def test_a_mise_is_held_to_one_directory_and_no_file_of_the_checkout() -> None:
    """Mise's own directory of config, and three ways to say what is not read."""
    held = own_config.held(Path("/temp/gate-config"), Path("/work/repo"))
    assert held == HELD


def test_the_own_config_is_read_with_none_of_it() -> None:
    """Everything else of the job's stands."""
    env = {"PATH": "/bin", "MISE_LOCKED": "1"}
    assert own_config.own(env | HELD) == env


def test_a_job_that_is_not_held_is_as_it_was() -> None:
    """A clone's MISE_CONFIG_DIR is the person's own."""
    env = {"PATH": "/bin", "MISE_CONFIG_DIR": "/home/me/mise"}
    assert own_config.own(env) == env


@pytest.mark.parametrize("held", [True, False], ids=["held", "not held"])
def test_the_command_runs_out_of_the_gates_hold(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], *, held: bool
) -> None:
    """Its options are its own, and its status the command's."""
    for name, value in HELD.items() if held else ():
        monkeypatch.setenv(name, value)
    assert own_config.main([sys.executable, "-c", SAYS]) == 3
    assert capfd.readouterr() == ("[]\n", "")


def test_no_command_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """It says so, and runs nothing."""
    with pytest.raises(SystemExit) as ended:
        own_config.main([])
    assert ended.value.code == 2
    assert capfd.readouterr().err == (
        "usage: belt own-config [-h] ...\nbelt own-config: error: no command\n"
    )
