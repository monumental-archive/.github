"""The action lints' one selection, and the tools the gate installs for it (#1448).

lint:actions-allowed, lint:action-pins and lint:zizmor once read only
`.github/actions/`, and an action published from
`actions/<name>/action.yml` was read by none of the three. They share
belt/selections.py's `actions`: every tracked workflow and action
definition, at any depth, by file name, outside vendor/. And
mise/gate-tools.toml installs pinact and zizmor wherever the selection
reads a file. The tasks' own rows are tests/repo/test_action_lints.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import gate_tools, selections

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


def test_action_definitions_at_any_depth_and_nothing_else(
    tmp_path: Path, track: support.Track
) -> None:
    """By file name, tracked, outside vendor/."""
    for name in (
        "action.yml",
        "actions/x/action.yml",
        "a/b/c/action.yaml",
        ".github/actions/y/action.yml",
        ".github/workflows/ci.yml",
        ".github/workflows/release.yaml",
        "vendor/v/action.yml",
        "my-action.yml",
        "actions/x/action.yml.bak",
        ".github/dependabot.yml",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    track(tmp_path)
    (tmp_path / "untracked").mkdir()
    (tmp_path / "untracked" / "action.yml").write_text("")
    assert selections.selected("actions", root=tmp_path) == [
        ".github/actions/y/action.yml",
        ".github/workflows/ci.yml",
        ".github/workflows/release.yaml",
        "a/b/c/action.yaml",
        "action.yml",
        "actions/x/action.yml",
    ]


@pytest.mark.parametrize("key", ["aqua:suzuki-shunsuke/pinact", "zizmor"])
def test_a_top_level_action_alone_installs_pinact_and_zizmor(key: str) -> None:
    """A tree whose only action file is actions/x/action.yml."""
    reasons = gate_tools.needed(
        gate_tools.load_table(), ["actions/x/action.yml"], "", set()
    )
    assert reasons[key] == "needed: actions/x/action.yml is tracked"
