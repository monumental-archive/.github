"""`belt lock-follow` on a planted tree, against a stand-in mise (#3461).

The stand-in logs each call with the two variables the command sets,
then does to the tree what STUB_WRITES says: a path to its new text, or
to null for a file it removes. The real mise is
tests/repo/test_lock_follow.py's.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import launcher, lock_follow
from belt.release.targets import EXIT_UNREADABLE
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

MISE = """\
import json, os, pathlib, sys
with open(os.environ["STUB_LOG"], "a") as log:
    seen = [os.environ.get("MISE_LOCKED", "-"), os.environ["MISE_ENV"], *sys.argv[1:]]
    log.write(" ".join(seen) + "\\n")
call = " ".join(sys.argv[1:])
if sys.argv[1] == os.environ.get("STUB_FAILS"):
    sys.exit(3)
if call == "lock --check" and "STUB_REFUSES" in os.environ:
    sys.exit(os.environ["STUB_REFUSES"])
if sys.argv[1] == "lock" and call != "lock --check":
    for name, text in json.loads(os.environ["STUB_WRITES"]).items():
        path = pathlib.Path(name)
        if text is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
"""
GRAPH_TOOLS = "python aqua:astral-sh/uv"
OLD_GRAPH = ".mise/locks/npm-x/1.0.0/aube-lock.yaml"
NEW_GRAPH = ".mise/locks/npm-x/2.0.0/aube-lock.yaml"
HELD = {
    "mise.toml": "",
    "mise.go.toml": "",
    "mise.rust.toml": "",
    "sub/mise.sql.toml": "",
    "mise.lock": "# old\n",
    "mise.go.lock": "# old go\n",
    "mise.rust.lock": "# rust\n",
    OLD_GRAPH: "old graph\n",
}


def locked(platform: str) -> str:
    """Write a lock that holds one tool, for one platform.

    Returns:
        The lock's text.

    """
    return f'[[tools.x]]\nversion = "1"\n[tools.x."platforms.{platform}"]\n'


class Tree:
    """A committed repository the row stands in, with its hand-over."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold the tree, its candidates directory and the stub's log."""
        self.root = root
        self.monkeypatch = monkeypatch
        self.log = root.parent / "log"
        self.candidates = root.parent / "handed" / "candidates"

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def plant(self, files: dict[str, str]) -> None:
        """Write files and commit them."""
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", "planted")

    def follow(self, writes: dict[str, str | None]) -> int:
        """Run the command with a mise that makes `writes`.

        Returns:
            Its status.

        """
        self.monkeypatch.setenv("STUB_WRITES", json.dumps(writes))
        return launcher.launch(["lock-follow"])

    def handed(self) -> dict[str, str]:
        """Read every file handed over.

        Returns:
            Each one's text by its path below the hand-over's directory.

        """
        top = self.candidates.parent
        return {
            path.relative_to(top).as_posix(): path.read_text()
            for path in sorted(top.rglob("*"))
            if path.is_file()
        }


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Tree:
    """Stand in an empty repository, the stand-in mise first on PATH.

    Returns:
        The tree.

    """
    root = tmp_path / "repo"
    root.mkdir()
    bins = tmp_path / "bin"
    store.plant(bins / "mise", f"#!{sys.executable}\n{MISE}")
    planted = Tree(root, monkeypatch)
    for name, value in env(tmp_path / "home").items():
        monkeypatch.setenv(name, value)
    git = Path(support.tool("git")).parent
    monkeypatch.setenv("PATH", f"{bins}:{git}:/usr/bin:/bin")
    monkeypatch.setenv("STUB_LOG", str(planted.log))
    monkeypatch.setenv("LOCK_CANDIDATES", str(planted.candidates))
    monkeypatch.chdir(root)
    as_task("lock-follow")
    planted.git("init", "-q")
    return planted


def test_every_changed_lock_of_the_tree_is_a_candidate(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The environment locks and .mise/locks/ included; the removed one listed."""
    tree.plant(HELD)
    status = tree.follow({
        "mise.lock": "# new\n",
        "mise.go.lock": "# new go\n",
        "mise.rust.lock": "# rust\n",
        NEW_GRAPH: "new graph\n",
        OLD_GRAPH: None,
        "stray.txt": "no lock\n",
    })
    assert status == 0
    assert tree.handed() == {
        "candidates/mise.lock": "# new\n",
        "candidates/mise.go.lock": "# new go\n",
        f"candidates/{NEW_GRAPH}": "new graph\n",
        "candidates.deleted": f"{OLD_GRAPH}\n",
    }
    assert sorted(capfd.readouterr().out.splitlines()) == [
        f"removed {OLD_GRAPH}",
        f"wrote {NEW_GRAPH}",
        "wrote mise.go.lock",
        "wrote mise.lock",
    ]


def test_a_tree_whose_locks_are_current_writes_nothing(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Said, and no hand-over is made."""
    tree.plant(HELD)
    assert tree.follow({"mise.lock": "# old\n"}) == 0
    assert not tree.candidates.parent.exists()
    assert capfd.readouterr().out == "every lock is current\n"


def test_uv_is_installed_before_the_lock_is_written(tree: Tree) -> None:
    """By the belt's name for it, with Python; every environment at the root."""
    tree.plant(HELD)
    assert tree.follow({}) == 0
    assert tree.log.read_text() == (
        f"0 go,rust install {GRAPH_TOOLS}\n0 go,rust lock\n"
        "- go,rust config ls\n- go,rust lock --check\n"
    )


def test_each_platform_the_locks_name_is_a_run_of_its_own(tree: Tree) -> None:
    """Those of every lock of the tree, by belt/mise_lock.py's one function."""
    tree.plant(
        HELD | {"mise.lock": locked("macos-x64"), "mise.go.lock": locked("linux-x64")}
    )
    assert tree.follow({}) == 0
    assert tree.log.read_text().splitlines()[1:-2] == [
        "0 go,rust lock --platform linux-x64",
        "0 go,rust lock --platform macos-x64",
    ]


def test_a_lock_that_cannot_be_read_is_the_finding(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named, with what is wrong in it, and nothing is handed over."""
    tree.plant(HELD | {"mise.go.lock": "tools = 1\n"})
    assert tree.follow({}) == EXIT_UNREADABLE
    said = "lock-follow: mise.go.lock: cannot be read — tools is not an object\n"
    assert capfd.readouterr().err.startswith(said)
    assert not tree.candidates.parent.exists()


def test_a_tree_with_no_environment_locks_the_base(tree: Tree) -> None:
    """MISE_ENV is stated empty, so none of the caller's is locked."""
    tree.monkeypatch.setenv("MISE_ENV", "theirs")
    tree.plant({"mise.toml": ""})
    assert tree.follow({}) == 0
    assert tree.log.read_text() == (
        f"0  install {GRAPH_TOOLS}\n0  lock\n-  config ls\n-  lock --check\n"
    )


def test_a_removal_alone_is_handed_over(tree: Tree) -> None:
    """One path a line; the directory the artifact is read from is there, empty."""
    tree.plant(HELD)
    assert tree.follow({OLD_GRAPH: None, "mise.go.lock": None}) == 0
    assert tree.candidates.is_dir()
    assert tree.handed() == {"candidates.deleted": f"{OLD_GRAPH}\nmise.go.lock\n"}


def test_with_no_candidates_directory_the_tree_alone_is_written(tree: Tree) -> None:
    """As a bump made by hand runs it."""
    tree.monkeypatch.setenv("LOCK_CANDIDATES", "")
    tree.plant(HELD)
    assert tree.follow({"mise.lock": "# new\n"}) == 0
    assert (tree.root / "mise.lock").read_text() == "# new\n"
    assert not tree.candidates.parent.exists()


@pytest.mark.parametrize(
    ("fails", "said"),
    [
        ("install", f"`mise install {GRAPH_TOOLS}` exited 3"),
        ("lock", "`mise lock` exited 3"),
    ],
)
def test_a_mise_that_cannot_is_the_finding(
    tree: Tree, capfd: pytest.CaptureFixture[str], fails: str, said: str
) -> None:
    """Red, naming the call, and nothing is handed over."""
    tree.monkeypatch.setenv("STUB_FAILS", fails)
    tree.plant(HELD)
    assert tree.follow({"mise.lock": "# new\n"}) == 1
    assert capfd.readouterr().err == f"lock-follow: {said}\n"
    assert not tree.candidates.parent.exists()


def test_no_mise_is_the_finding(
    tree: Tree, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Named, with the system's reason and its status."""
    tree.plant(HELD)
    tree.monkeypatch.setenv("PATH", support.git_only(tmp_path / "bare"))
    assert tree.follow({}) == 127
    assert capfd.readouterr().err == "lock-follow: mise: No such file or directory\n"


def test_a_lock_mise_would_refuse_is_the_finding(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`mise lock` ends 0 on a version with no release (#3548): red, not handed over."""
    said = "  - No lockfile URL found for aqua:x/y@1.0.0 on platform linux-x64"
    tree.monkeypatch.setenv("STUB_REFUSES", said)
    tree.plant(HELD)
    assert tree.follow({"mise.lock": "# new\n"}) == 1
    refused = "lock-follow: `mise lock --check` refuses the locks\n"
    assert capfd.readouterr().err == f"{refused}  {said}\n"
    assert not tree.candidates.parent.exists()


def test_a_git_that_cannot_list_the_locks_is_the_finding(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The repository broken under the listing: red, and nothing is handed over."""
    tree.plant(HELD)
    assert tree.follow({"mise.lock": "# new\n", ".git/HEAD": ""}) == 1
    said = "lock-follow: git could not list the locks that moved (exit 128): "
    assert capfd.readouterr().err.startswith(said)
    assert not tree.candidates.parent.exists()


def test_no_mise_toml_tracked_is_a_skip(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Said by name, before mise is started."""
    tree.plant({"README.md": ""})
    assert tree.follow({}) == 0
    assert capfd.readouterr().out == "lock-follow: no mise.toml tracked, skipped\n"
    assert not tree.log.exists()


def test_the_list_of_removed_locks_is_beside_the_candidates() -> None:
    """`<dir>.deleted`, whatever the directory is called."""
    assert lock_follow.deletions(Path("/t/x/dir")) == Path("/t/x/dir.deleted")
