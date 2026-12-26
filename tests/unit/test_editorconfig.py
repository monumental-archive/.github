"""lint:editorconfig leaves alone what `mise lock` writes (#3280).

The row plants the recorded `aube-lock.yaml` of a small npm tool, which
has two lines over the YAML cap, beside a lock at the root and one in a
subdirectory, and one bad YAML file outside both, and calls
belt/editorconfig.py's `main` in this process with the belt's real
editorconfig-checker. The table of every branch is
tests/unit/test_tool_commands.py's; this file runs under the belt's
tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

from belt import editorconfig, launcher
from tests.support import mise_npm
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

# The org's cap on a YAML line, as scaffold/.editorconfig states it.
CAPPED = "root = true\n\n[*.{yml,yaml}]\nmax_line_length = 130\n"


def test_only_the_file_outside_mises_trees_is_named(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The hand-written file's long line is red; the lockfile's are not read."""
    support.tool("editorconfig-checker")
    as_task("lint:editorconfig")
    mise_npm.plant(tmp_path)
    mise_npm.plant(tmp_path / "sub")
    (tmp_path / ".editorconfig").write_text(CAPPED)
    (tmp_path / "bad.yaml").write_text(f"a: {'b' * 130}\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: editorconfig.main([]))
    said = "".join(capfd.readouterr())
    assert status == 1, said
    assert "bad.yaml" in said, said
    assert "aube-lock.yaml" not in said, said
