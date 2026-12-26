"""job_summary.py: a line in the log and on the run's page (#3296)."""

from typing import TYPE_CHECKING

import pytest

from belt import job_summary

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support


@pytest.fixture
def page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name a page that holds a line, as a runner's step does.

    Returns:
        The page.

    """
    named = tmp_path / "page"
    named.write_text("# A page\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(named))
    return named


def test_a_line_is_said_and_added(
    page: Path, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Under the task's name in the log; an item after what the page held."""
    as_task("audit:badges")
    job_summary.say("one")
    job_summary.say("two")
    assert capfd.readouterr() == ("audit:badges: one\naudit:badges: two\n", "")
    assert page.read_text() == "# A page\n- one\n- two\n"


def test_an_item_is_on_the_page_alone(
    page: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The log is the caller's to write."""
    job_summary.item("one")
    assert capfd.readouterr() == ("", "")
    assert page.read_text() == "# A page\n- one\n"


@pytest.mark.parametrize("named", [None, ""], ids=["unset", "empty"])
def test_with_no_page_a_line_is_only_said(
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    flushed: Callable[[], support.Flushed],
    named: str | None,
) -> None:
    """Off a runner: the log alone, flushed as it is printed (#1872)."""
    as_task("audit:badges")
    if named is not None:
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", named)
    out = flushed()
    job_summary.say("x")
    assert out.at == ["audit:badges: x\n"]
