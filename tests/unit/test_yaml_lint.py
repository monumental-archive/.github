"""lint:yaml leaves alone what `mise lock` writes (#3280).

The row plants the recorded `aube-lock.yaml` of a small npm tool, beside
a lock at the root and one in a subdirectory, and one bad YAML file
outside both, and calls belt/yaml_lint.py's `main` in this process with
the belt's real yamllint. The table of every branch is
tests/unit/test_tool_commands.py's; this file runs under the belt's
tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

from belt import launcher, yaml_lint
from tests.support import mise_npm
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest


def test_only_the_file_outside_mises_trees_is_named(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The hand-written file's flow mapping is red; the lockfile's are not read."""
    support.tool("yamllint")
    as_task("lint:yaml")
    mise_npm.plant(tmp_path)
    mise_npm.plant(tmp_path / "sub")
    (tmp_path / "bad.yaml").write_text("---\na: {b: 1}\n...\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: yaml_lint.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    named = [line for line in out.splitlines() if line and not line.startswith(" ")]
    assert named == ["bad.yaml"], out
    assert "(braces)" in out, out
