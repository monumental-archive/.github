"""fix:python holds the fixer contract with the real ruff (#2496).

A fixer writes what the machine can and exits 0; it exits non-zero only
when it could not run, and what remains is its lint's to report. The
rows call belt/python_fix.py's `main` in this process with the belt's
real ruff at the delivered config, in a tree tracking a finding ruff
cannot fix beside a line its formatter rewraps, then a ruff config naming
a selector ruff renamed (#2851). The others, with ruff recorded and not
started, show it applies where lint:python does (#3638). The table of
every other branch is tests/unit/test_tool_commands.py's; this file runs
under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, python_fix, tool_run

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
# A project file uv reads, with nothing of ruff's in it.
PROJECT = '[project]\nname = "validator"\nversion = "0.0.0"\n'


@pytest.fixture
def fixed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Callable[[dict[str, str]], int]:
    """Give a row the command, run in a tree tracking its files.

    Returns:
        The runner: each file's text by its name in; the command's status
        as the launcher ends it, out.

    """

    def run(files: dict[str, str]) -> int:
        as_task("fix:python")
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return launcher.ended(lambda: python_fix.main([]))

    return run


@pytest.fixture
def starts(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record each start of ruff, which then does not run.

    Returns:
        The files each start is handed, filled as they are made.

    """
    calls: list[list[str]] = []

    def over(_command: list[str], files: list[str]) -> int:
        calls.append(files)
        return 0

    monkeypatch.setattr(tool_run, "over", over)
    return calls


def test_python_formats_past_a_finding_ruff_cannot_fix(
    tmp_path: Path, fixed: Callable[[dict[str, str]], int]
) -> None:
    """The finding is left at 0, and the long line is still rewrapped."""
    assert fixed({"a.py": PYTHON}) == 0
    after = (tmp_path / "a.py").read_text()
    assert 'value = eval("1")\n' in after
    assert PYTHON.splitlines()[3] not in after
    assert '    "alpha": 1111111111,\n' in after


def test_a_renamed_selector_is_written_as_its_new_name(
    tmp_path: Path, fixed: Callable[[dict[str, str]], int]
) -> None:
    """A ruff config is fixed with no Python tracked (#2851)."""
    assert fixed({"ruff.toml": '[lint]\nselect = ["TCH"]\n'}) == 0
    assert (tmp_path / "ruff.toml").read_text() == '[lint]\nselect = ["TC"]\n'


def test_another_tool_s_project_file_starts_no_ruff(
    fixed: Callable[[dict[str, str]], int],
    starts: list[list[str]],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A `pyproject.toml` alone with no `[tool.ruff]` is the skip (#3638)."""
    assert (fixed({"pyproject.toml": PROJECT}), starts) == (0, [])
    assert capfd.readouterr() == (
        "fix:python: no Python or ruff config tracked, skipped\n",
        "",
    )


@pytest.mark.parametrize(
    ("files", "handed"),
    [
        pytest.param(
            {"pyproject.toml": PROJECT + "[tool.ruff]\n"},
            ["pyproject.toml"],
            id="ruff table",
        ),
        pytest.param(
            {"pyproject.toml": PROJECT, "z.py": PYTHON},
            ["z.py", "pyproject.toml"],
            id="python",
        ),
    ],
)
def test_both_starts_are_handed_every_file(
    files: dict[str, str],
    handed: list[str],
    fixed: Callable[[dict[str, str]], int],
    starts: list[list[str]],
) -> None:
    """The Python and every configuration file, where ruff applies (#3638)."""
    assert (fixed(files), starts) == (0, [handed, handed])
