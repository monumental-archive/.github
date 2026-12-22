"""Table tests for belt/selections.py, the one selection of each kind.

Each row calls the command's `main` in this process, in a planted git
tree: every selection prints its tracked files NUL-separated, in the
order the selections are named; an empty tree prints nothing and
passes; a tree git cannot read is a finding naming the selection; an
unknown selection is a usage error (#1448, #2007). Which files the
action selection takes (by file name, at any depth, outside vendor/,
tracked only) is tests/unit/test_action_lints.py's
`test_action_definitions_at_any_depth_and_nothing_else`; which files
each other kind takes, and leaves, is `test_each_kind_selects_its_own`
here (#2295).

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import selections, tracked

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:zizmor"
USAGE = 2
FILES = {
    ".github/workflows/ci.yml": "",
    "actions/x/action.yml": "",
    "workflow-templates/gate.yml": "",
    "README.md": "",
}


@pytest.fixture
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
        path.write_text(text)
    track(tree)


@pytest.fixture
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
    ("names", "want"),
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
    names: list[str],
    want: list[str],
    planted: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """NUL-separated, every entry terminated, in the order named."""
    assert planted.is_dir()
    status = selections.main(names)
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
    status = selections.main(["actions"])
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
    status = selections.main(["workflows"])
    out, _err = capfdbinary.readouterr()
    assert (status, out) == (0, ".github/workflows/a b\u00e9.yml\0".encode())


def test_git_failing_is_the_one_error(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a repository git exits 128: its refusal, never an empty list."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the tracked files \(exit 128\):"
            " fatal: not a git repository"
        ),
    ):
        selections.main(["workflows", "templates"])
    assert capfd.readouterr() == ("", "")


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
        selections.main(argv)
    assert exited.value.code == USAGE
    assert f"belt selections: error: {error}" in capfd.readouterr().err


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as exited:
        selections.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt selections [-h] SELECTION [SELECTION ...]",
        "",
        "Print the tracked files each selection names, NUL-separated",
    ]


# Each kind's files on one tree: the paths a kind selects, and beside
# them the near misses it leaves (#2295).
KINDS = {
    "Dockerfile": "",
    "sub/Dockerfile": "",
    "sub/Dockerfile.x": "",
    "Dockerfile.dev": "",
    "app.Dockerfile": "",
    "sub/Dockerfiles.md": "",
    "vendor/Dockerfile": "",
    "go.mod": "",
    "a/go.mod": "",
    "a/b/go.mod": "",
    "vendor/x/go.mod": "",
    "a/b/vendor/x/go.mod": "",
    "a/go.sum": "",
    "Cargo.toml": "",
    "crates/x/Cargo.toml": "",
    "Cargo.lock": "",
    "fuzz/Cargo.lock": "",
    "vendor/y/Cargo.toml": "",
    "README.markdown": "",
    "docs/x.md": "",
    "mise.lock": "",
    ".config/mise/mise.lock": "",
    "db/schema.sql": "",
    "belt/x.py": "",
    "belt/x.pyi": "",
    "belt/x.pyc": "",
    "ruff.toml": "",
    "a/ruff.toml": "",
    "a/my-ruff.toml": "",
    ".ruff.toml": "",
    "a/.ruff.toml": "",
    "pyproject.toml": "",
    "a/b/pyproject.toml": "",
    "vendor/z/pyproject.toml": "",
}


@pytest.mark.parametrize(
    ("name", "want"),
    [
        pytest.param(
            "dockerfiles",
            [
                "Dockerfile",
                "Dockerfile.dev",
                "app.Dockerfile",
                "sub/Dockerfile",
                "sub/Dockerfile.x",
            ],
            id="dockerfiles: a nested Dockerfile.<x> is one",
        ),
        pytest.param(
            "go-modules",
            ["a/b/go.mod", "a/go.mod", "go.mod"],
            id="go-modules: no vendored module at any depth",
        ),
        pytest.param(
            "cargo-manifests",
            ["Cargo.toml", "crates/x/Cargo.toml"],
            id="cargo-manifests",
        ),
        pytest.param(
            "cargo-locks", ["Cargo.lock", "fuzz/Cargo.lock"], id="cargo-locks"
        ),
        pytest.param(
            "markdown",
            ["README.markdown", "docs/x.md", "sub/Dockerfiles.md"],
            id="markdown",
        ),
        pytest.param(
            "mise-locks", [".config/mise/mise.lock", "mise.lock"], id="mise-locks"
        ),
        pytest.param("sql", ["db/schema.sql"], id="sql"),
        pytest.param("python", ["belt/x.py", "belt/x.pyi"], id="python"),
        pytest.param(
            "ruff-configs",
            [
                ".ruff.toml",
                "a/.ruff.toml",
                "a/b/pyproject.toml",
                "a/ruff.toml",
                "pyproject.toml",
                "ruff.toml",
            ],
            id="ruff-configs",
        ),
    ],
)
def test_each_kind_selects_its_own(
    name: str,
    want: list[str],
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every file of the kind, at the root and any depth; none in vendor/."""
    plant(tmp_path, KINDS, track)
    monkeypatch.chdir(tmp_path)
    assert sorted(selections.selected(name)) == want


def test_a_vendored_go_module_is_not_selected(
    tmp_path: Path, track: support.Track
) -> None:
    """`a/b/vendor/x/go.mod` is a dependency's module, not the tree's (#2295)."""
    plant(tmp_path, {"go.mod": "", "a/b/vendor/x/go.mod": ""}, track)
    assert selections.selected("go-modules", root=tmp_path) == ["go.mod"]
