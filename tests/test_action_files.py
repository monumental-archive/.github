"""Table tests for belt/action_files.py, the one selection (#1448, #2007).

Each row calls the command's `main` in this process, in a planted git
tree: every selection prints its tracked files NUL-separated, in the
order the selections are named; an empty tree prints nothing and
passes; a tree git cannot read is a finding naming the selection; an
unknown selection is a usage error. Which files each selection takes
(by file name, at any depth, outside vendor/, tracked only) is
tests/test_action_lints.py's `test_action_files_at_any_depth_and_nothing_else`.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import os
from typing import TYPE_CHECKING

import pytest

from belt import action_files
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support

TASK = "lint:zizmor"
USAGE = 2
FILES = {
    ".github/workflows/ci.yml": "",
    "actions/x/action.yml": "",
    "workflow-templates/gate.yml": "",
    "README.md": "",
}


@fixture
def _task(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every row as a task does, with no `GIT_*` variable."""
    as_task(TASK)
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)


pytestmark = pytest.mark.usefixtures("_task")


def plant(tree: Path, files: dict[str, str], track: support.Track) -> None:
    """Write and track the files in the tree."""
    for name, text in files.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    track(tree)


@fixture
def planted(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Stand in a tree tracking FILES.

    Returns:
        The tree.

    """
    plant(tmp_path, FILES, track)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("selections", "want"),
    [
        (["workflows"], [".github/workflows/ci.yml"]),
        (["actions"], [".github/workflows/ci.yml", "actions/x/action.yml"]),
        (["templates"], ["workflow-templates/gate.yml"]),
        (
            ["actions", "templates"],
            [
                ".github/workflows/ci.yml",
                "actions/x/action.yml",
                "workflow-templates/gate.yml",
            ],
        ),
        (
            ["templates", "workflows"],
            ["workflow-templates/gate.yml", ".github/workflows/ci.yml"],
        ),
    ],
)
def test_each_selection_prints_its_files(
    selections: list[str],
    want: list[str],
    planted: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """NUL-separated, every entry terminated, in the order named."""
    assert planted.is_dir()
    status = action_files.main(selections)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == "".join(f"{path}\0" for path in want)


def test_an_empty_tree_prints_nothing(
    tmp_path: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing selected is an empty list, not a failure."""
    plant(tmp_path, {"README.md": ""}, track)
    monkeypatch.chdir(tmp_path)
    status = action_files.main(["actions"])
    assert (status, capfd.readouterr()) == (0, ("", ""))


def test_a_name_is_printed_as_on_disk(
    tmp_path: Path,
    track: support.Track,
    capfdbinary: pytest.CaptureFixture[bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name with a space and a non-ASCII letter is one entry, unquoted."""
    plant(tmp_path, {".github/workflows/a b\u00e9.yml": ""}, track)
    monkeypatch.chdir(tmp_path)
    status = action_files.main(["workflows"])
    out, _err = capfdbinary.readouterr()
    assert (status, out) == (0, ".github/workflows/a b\u00e9.yml\0".encode())


def test_git_failing_is_a_finding(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a repository git exits 128: named, never an empty list."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    status = action_files.main(["workflows", "templates"])
    out, err = capfd.readouterr()
    assert (status, out) == (action_files.EXIT_RED, "")
    lines = err.splitlines()
    assert lines[0] == f"{TASK}: git could not list the workflows (exit 128)"
    assert lines[1].startswith("  fatal: not a git repository"), err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        ([], "the following arguments are required: SELECTION"),
        (["actions", "docs"], "argument SELECTION: invalid choice: 'docs'"),
    ],
)
def test_a_usage_error_exits_2(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The parser refuses the call by name."""
    with pytest.raises(SystemExit) as exited:
        action_files.main(argv)
    assert exited.value.code == USAGE
    assert f"belt action-files: error: {error}" in capfd.readouterr().err
