"""release:preview's own help, belt/release_preview.py (#2706, #2803).

Its skip, its start of stele and its usage error are
tests/unit/test_stele_commands.py's, beside lint:version-mirrors'.
"""

import pytest

from belt import release_preview


def test_the_help_says_what_the_command_answers(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        release_preview.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt release-preview [-h]",
        "",
        "release:preview: what the next release would be, read-only, not in ci.",
    ]
