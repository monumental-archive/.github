"""skipped.py: a command's skip line, under its task's name (#2706)."""

from typing import TYPE_CHECKING

from belt import skipped

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from tests.support import shared as support


def test_the_skip_is_the_task_s_line_and_clean(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """`<task>: <why>, skipped` on standard output, and 0."""
    as_task("lint:sql")
    status = skipped.skipped("no SQL tracked")
    assert (status, capfd.readouterr()) == (
        0,
        ("lint:sql: no SQL tracked, skipped\n", ""),
    )


def test_a_subject_follows_the_task(
    as_task: Callable[[str], None], flushed: Callable[[], support.Flushed]
) -> None:
    """`<task>: <subject>: <why>, skipped`, flushed, and 0 (#2887)."""
    as_task("lint:x")
    out = flushed()
    status = skipped.skipped("no file", subject="go")
    line = "lint:x: go: no file, skipped\n"
    assert (status, out.at, out.getvalue()) == (0, [line], line)


def test_unnamed_the_skip_names_the_running_program(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Where mise named no task, the finding writer's own fallback names it."""
    monkeypatch.setattr("sys.argv", ["sql-lint"])
    status = skipped.skipped("no SQL tracked")
    assert (status, capfd.readouterr()) == (
        0,
        ("sql-lint: no SQL tracked, skipped\n", ""),
    )


def test_the_skip_is_flushed_as_it_is_printed(
    as_task: Callable[[str], None], flushed: Callable[[], support.Flushed]
) -> None:
    """The line reaches the log at once, before anything after it (#1872)."""
    as_task("lint:sql")
    out = flushed()
    skipped.skipped("no SQL tracked")
    assert out.at == ["lint:sql: no SQL tracked, skipped\n"]
