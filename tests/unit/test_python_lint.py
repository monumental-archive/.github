"""lint:python runs both of its checks and is red once (#2500).

The command holds two checks, `ruff check` and `ruff format --check`,
and neither needs the other's result. A red from the first once ended
the task before the second ran, so a file with a lint finding and a
formatting difference showed its second finding only after the first
was mended.

The row calls belt/python_lint.py's `main` in this process with the
belt's real ruff at the delivered config, in a tree tracking one file
that holds both findings, and asserts both of the task's messages. The
table of every branch is tests/unit/test_tool_commands.py's; this file
runs under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

from belt import launcher, python_lint

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests.support import shared as support

# An unused import for `ruff check`, and `x=1` for the formatter.
PLANTED = '"""A planted module."""\n\nimport os\n\nx=1\n'
CHECK = (
    "lint:python: findings above — run fix:python for ruff's safe fixes;"
    " the rest by hand\n"
)
FORMAT = "lint:python: formatting differs from the org's — run fix:python\n"


def test_a_check_finding_does_not_hide_a_format_finding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """A file red under both checks gets both messages and exit 1."""
    as_task("lint:python")
    (tmp_path / "planted.py").write_text(PLANTED)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: python_lint.main([]))
    out, err = capfd.readouterr()
    assert status == 1
    assert "unused-import" in out
    assert "1 file would be reformatted" in out
    assert err == CHECK + FORMAT
