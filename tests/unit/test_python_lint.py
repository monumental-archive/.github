"""lint:python runs both of its checks and is red once (#2500).

The command holds two checks, `ruff check` and `ruff format --check`,
and neither needs the other's result. A red from the first once ended
the task before the second ran, so a file with a lint finding and a
formatting difference showed its second finding only after the first
was mended.

Each row calls belt/python_lint.py's `main` in this process with the
belt's real ruff at the delivered config, in a tree tracking one file.
The first holds both findings, and asserts both of the task's messages.
The others are a ruff config with no Python beside it, naming a selector
ruff has renamed or a rule by its code (#2851): ruff's rules for its own
config see only a file they are handed. The table of every branch is
tests/unit/test_tool_commands.py's; this file runs under the belt's
tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, python_lint

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# An unused import for `ruff check`, and `x=1` for the formatter.
PLANTED = '"""A planted module."""\n\nimport os\n\nx=1\n'
CHECK = (
    "lint:python: findings above — run fix:python for ruff's safe fixes;"
    " the rest by hand\n"
)
FORMAT = "lint:python: formatting differs from the org's — run fix:python\n"


@pytest.fixture
def linted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Callable[[str, str], int]:
    """Give a row the command, run in a tree tracking one file.

    Returns:
        The runner: the file's name and text in; the command's status as
        the launcher ends it, out.

    """

    def run(name: str, text: str) -> int:
        as_task("lint:python")
        (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return launcher.ended(lambda: python_lint.main([]))

    return run


def test_a_check_finding_does_not_hide_a_format_finding(
    linted: Callable[[str, str], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """A file red under both checks gets both messages and exit 1."""
    status = linted("planted.py", PLANTED)
    out, err = capfd.readouterr()
    assert status == 1
    assert "unused-import" in out
    assert "1 file would be reformatted" in out
    assert err == CHECK + FORMAT


@pytest.mark.parametrize(
    ("selector", "finding"),
    [
        ("TCH", "renamed-rule: [*] Rule selector `TCH` redirects to `TC`"),
        ("F401", "rule-codes-in-selectors: [*] Rule code used instead of name"),
    ],
)
def test_a_ruff_config_is_linted_with_no_python_tracked(
    selector: str,
    finding: str,
    linted: Callable[[str, str], int],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A renamed or coded selector is red by ruff's own rule (#2851)."""
    status = linted("ruff.toml", f'[lint]\nselect = ["{selector}"]\n')
    out, err = capfd.readouterr()
    assert status == 1
    assert finding in out
    assert err == CHECK


def test_help_names_the_command_and_its_rule(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the usage and the rule, the module's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        python_lint.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        "usage: belt python-lint [-h]\n\n"
        "lint:python: ruff's lint and format check over the Python and ruff's"
        " configs.\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )


def test_each_red_check_raises_its_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """A group of the two refusals, `ruff check`'s first."""
    (tmp_path / "planted.py").write_text(PLANTED)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^findings above — "),
        pytest.RaisesExc(findings.RefusedError, match=r"^formatting differs "),
        match=r"^lint:python is red$",
    ):
        python_lint.main([])
