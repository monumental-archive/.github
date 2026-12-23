"""fix:actions's own help, belt/actions_fix.py (#2706, #2803).

Its skip, its start of pinact, its red and its usage error are
tests/unit/test_tool_commands.py's, beside every command of its shape.
"""

import pytest

from belt import actions_fix


def test_the_help_says_what_the_command_does(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        actions_fix.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt actions-fix [-h]",
        "",
        "fix:actions: pinact pins every `uses:` and writes its version comment.",
    ]
