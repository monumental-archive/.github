"""belt/go_modules.py: the modules every Go task runs over (#2191).

Each row plants a git tree and stands in it, with a PATH that holds a
`go` or does not, and calls `found`, or `directories`, which asks for no
go (#2885), in this process.
"""

import subprocess
from pathlib import Path

import pytest

from belt import findings, go_modules
from belt.skipped import Skip
from tests.support import shared as support
from tests.support import standins


@pytest.fixture
def tree(tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant an empty repository, a PATH with git alone, and stand in it.

    Returns:
        The PATH's directory, for a row to plant a `go` in.

    """
    root, bin_dir = tmp_path / "repo", tmp_path / "bin"
    root.mkdir()
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    for name, value in env(tmp_path / "home").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.chdir(root)
    subprocess.run(["git", "init", "-q"], check=True)
    return bin_dir


def track(*names: str) -> None:
    """Write each file empty and stage it."""
    for name in names:
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text("")
    subprocess.run(["git", "add", "--", *names], check=True)


def test_each_module_s_directory_in_git_s_order(
    tree: Path, store: standins.Store
) -> None:
    """The root as `.`, a vendored module left out."""
    store.toolchain(tree / "go", "#!/bin/sh\n")
    track("go.mod", "tools/go.mod", "vendor/x/go.mod")
    assert go_modules.found() == [".", "tools"]


@pytest.mark.usefixtures("tree")
def test_no_module_is_none_whether_or_not_go_is_there() -> None:
    """Nothing tracked: the skip, and no refusal for the missing go."""
    track("README.md")
    assert go_modules.found() == Skip("no go.mod tracked")


@pytest.mark.usefixtures("tree")
def test_the_directories_are_read_with_no_go() -> None:
    """The tree alone answers: the skip, then the module, no go on PATH."""
    track("README.md")
    assert go_modules.directories() == Skip("no go.mod tracked")
    track("tools/go.mod")
    assert go_modules.directories() == ["tools"]


def test_a_module_and_no_go_raises_the_refusal(
    tree: Path, store: standins.Store
) -> None:
    """A tracked go.mod with no go pinned: refused, never skipped."""
    store.plant(tree / "mise", standins.MISE)
    track("go.mod")
    with pytest.raises(findings.RefusedError) as refused:
        go_modules.found()
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        standins.unpinned("go"),
        "",
        1,
    )
