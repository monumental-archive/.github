"""lint:action-pins's own help, belt/action_pins.py (#2706, #2803).

Its skip, its start of pinact, its red and its usage error are
tests/unit/test_tool_commands.py's, beside every command of its shape.
"""

import pytest

from belt import action_pins


def test_the_help_says_what_the_command_does(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        action_pins.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt action-pins [-h]",
        "",
        "lint:action-pins: every `uses:` carries a version comment beside its SHA.",
    ]
