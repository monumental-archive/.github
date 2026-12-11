"""fix:markdown holds the fixer contract with the real rumdl (#2496).

A fixer writes what the machine can and exits 0; it exits non-zero only
when it could not run, and what remains is its lint's to report. The
rows call belt/markdown_fix.py's `main` in this process with the belt's
real rumdl, in a tree tracking a finding rumdl cannot fix beside one it
can: at the delivered config, the fixable one is written; at a config
rumdl cannot read (the module's `MISE` planted on an empty directory),
rumdl could not run, the status is non-zero and nothing is written.
The table of every branch is tests/unit/test_tool_commands.py's; this
file runs under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

from belt import launcher, markdown_fix

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests.support import shared as support

# MD033, raw HTML, which rumdl reports and never rewrites, beside MD009,
# trailing spaces, which it removes.
MARKDOWN = "# Title\n\n<div>raw</div>\n\nA line with trailing spaces.   \n"


def fixed(
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> int:
    """Track the markdown in the tree, and run the fixer there.

    Returns:
        The command's status, as the launcher ends it.

    """
    as_task("fix:markdown")
    (tree / "a.md").write_text(MARKDOWN)
    track(tree)
    monkeypatch.chdir(tree)
    return launcher.ended(lambda: markdown_fix.main([]))


def test_markdown_fixes_past_a_finding_rumdl_cannot_fix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The raw HTML is left at 0, and the trailing spaces are removed."""
    assert fixed(tmp_path, monkeypatch, track, as_task) == 0
    after = (tmp_path / "a.md").read_text()
    assert after == MARKDOWN.replace("spaces.   \n", "spaces.\n")


def test_markdown_under_a_config_rumdl_refuses_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """No config where the command names one: rumdl could not run, non-zero."""
    empty = tmp_path / "belt"
    empty.mkdir()
    monkeypatch.setattr(markdown_fix, "MISE", empty)
    tree = tmp_path / "tree"
    tree.mkdir()
    assert fixed(tree, monkeypatch, track, as_task) != 0
    assert (tree / "a.md").read_text() == MARKDOWN
