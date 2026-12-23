"""fix:python holds the fixer contract with the real ruff (#2496).

A fixer writes what the machine can and exits 0; it exits non-zero only
when it could not run, and what remains is its lint's to report. The
row calls belt/python_fix.py's `main` in this process with the belt's
real ruff at the delivered config, in a tree tracking a finding ruff
cannot fix beside a line its formatter rewraps. A second row plants a
ruff config naming a selector ruff renamed (#2851). The table of every
branch is tests/unit/test_tool_commands.py's; this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, python_fix

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# S307, which ruff reports and never rewrites, beside a line past the
# length that ruff format rewraps.
PYTHON = (
    '"""A module."""\n'
    "\n"
    'value = eval("1")\n'
    'names = {"alpha": 1111111111, "beta": 2222222222, "gamma": 3333333333,'
    ' "delta": 4444444444}\n'
)


def test_python_formats_past_a_finding_ruff_cannot_fix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The finding is left at 0, and the long line is still rewrapped."""
    as_task("fix:python")
    (tmp_path / "a.py").write_text(PYTHON)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: python_fix.main([])) == 0
    after = (tmp_path / "a.py").read_text()
    assert 'value = eval("1")\n' in after
    assert PYTHON.splitlines()[3] not in after
    assert '    "alpha": 1111111111,\n' in after


def test_a_renamed_selector_is_written_as_its_new_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """A ruff config is fixed with no Python tracked (#2851)."""
    as_task("fix:python")
    config = tmp_path / "ruff.toml"
    config.write_text('[lint]\nselect = ["TCH"]\n')
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: python_fix.main([])) == 0
    assert config.read_text() == '[lint]\nselect = ["TC"]\n'


def test_help_names_the_command_and_its_rule(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the usage and the rule, the module's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        python_fix.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        "usage: belt python-fix [-h]\n\n"
        "fix:python: ruff's safe fixes, then its format, over what lint:python"
        " reads.\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
