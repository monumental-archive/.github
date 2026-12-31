"""Table tests for `audit:lock-idempotent`: belt/lock_idempotent.py (#2191).

Each row plants a git tree with tracked locks and configs, and on a PATH
of its own a stub `mise`. The stub logs the directory it ran in and the
environment the check handed it, then does what STUB_MODE says: `same`
leaves the copied lock as it is, `fresh` writes STUB_FRESH over it,
`fail` prints a line to each stream and exits 1, `dirty` writes a file
into the planted tree. Every row calls the command's `main` in this
process, the skip row among them (#2706). Each branch's message is
asserted whole.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, lock_idempotent, mise_lock, tracked
from belt.skipped import Skip
from tests.support import mise_npm
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

TASK = "audit:lock-idempotent"
MISE = """\
import json, os, pathlib, sys
here = pathlib.Path.cwd()
seen = {
    "argv": sys.argv[1:],
    "cwd": str(here),
    "locked": os.environ.get("MISE_LOCKED"),
    "environments": os.environ["MISE_ENV"],
    "machine": {k: v for k, v in os.environ.items() if k.startswith("CONDA_")},
    "conf": os.environ["MISE_CONFIG_DIR"],
    "conf_entries": os.listdir(os.environ["MISE_CONFIG_DIR"]),
    "trusted": os.environ["MISE_TRUSTED_CONFIG_PATHS"],
    "files": sorted(os.listdir(here)),
    "trees": {
        str(path.relative_to(here)): path.read_text()
        for path in here.glob(".mise/**/*")
        if path.is_file()
    },
}
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(seen) + "\\n")
mode = os.environ["STUB_MODE"]
if mode == "fresh":
    (here / "mise.lock").write_text(os.environ["STUB_FRESH"])
elif mode == "fail":
    print("mise resolving", flush=True)
    print("mise ERROR no registry answered", file=sys.stderr)
    sys.exit(1)
elif mode == "dirty":
    (pathlib.Path(os.environ["TOP"]) / "stray.txt").write_text("x")
"""
LOCK = """\
lockfile_version = 4

[[tools.rg]]
version = "14.1.1"

[[tools.rg]]
version = "13.0.0"

[[tools.jq]]
version = "1.7"
"""
PLATFORMS = """\
[[tools.rg]]
version = "14.1.1"

[tools.rg."platforms.linux-x64"]
checksum = "sha256:00"

[tools.rg."platforms.macos-arm64"]
checksum = "sha256:00"
"""


class Tree:
    """A planted repository with a stub mise first on its PATH."""

    def __init__(self, root: Path, log: Path, *, env: support.Env) -> None:
        """Hold the tree, the stub's log and the tree's environment."""
        self.dir = root
        self.log = log
        self.env = env(root.parent / "home")

    def add(self, where: str, text: str = "", *, track: bool = True) -> None:
        """Plant a file, and track it unless told not to."""
        path = self.dir / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if track:
            add = ["git", "add", "--", where]
            subprocess.run(add, cwd=self.dir, env=self.env, check=True)

    def commit(self) -> None:
        """Commit what is tracked, so the tree is clean."""
        commit = ["git", "commit", "-q", "--no-gpg-sign", "-m", "planted"]
        subprocess.run(commit, cwd=self.dir, env=self.env, check=True)

    def calls(self) -> list[dict[str, object]]:
        """Read the stub's log.

        Returns:
            One record per `mise` run, in order.

        """
        if not self.log.exists():
            return []
        lines = self.log.read_bytes().splitlines()
        return [decoded.as_object(decoded.load_json(line), "log") for line in lines]


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Tree:
    """Plant a repository and the stub; stand in the repository.

    Returns:
        The tree.

    """
    base = Path(str(tmp_path)).resolve()
    root = base / "repo"
    bin_dir = base / "bin"
    root.mkdir()
    store.plant(bin_dir / "mise", f"#!{sys.executable}\n{MISE}")
    planted = Tree(root, bin_dir / "log", env=env)
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    git = Path(support.tool("git")).parent
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{git}")
    monkeypatch.setenv("TOP", str(root))
    monkeypatch.setenv("STUB_LOG", str(planted.log))
    monkeypatch.setenv("STUB_MODE", "same")
    monkeypatch.setenv("MISE_LOCKED", "1")
    monkeypatch.chdir(root)
    as_task(TASK)
    subprocess.run(["git", "init", "-q"], cwd=root, env=planted.env, check=True)
    return planted


def judged(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = lock_idempotent.main([])
    out, err = capfd.readouterr()
    return status, out, err


def test_an_unchanged_lock_passes_in_scratch(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lock `mise lock` leaves alone: ok, run in scratch."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    tree.add("mise.local.toml", "[tools]\n", track=False)
    status, out, err = judged(capfd)
    assert (status, err) == (0, "")
    assert out == (
        f"{TASK}: mise.lock is what `mise lock` writes today\n"
        f"{TASK}: ok — 1 lock(s), working tree unchanged\n"
    )
    [call] = tree.calls()
    scratch = Path(str(call["trusted"]))
    assert call["argv"] == ["lock"]
    assert call["cwd"] == str(scratch / "tree1")
    assert call["files"] == ["mise.lock", "mise.toml"]
    assert call["locked"] == "0"
    assert (call["conf"], call["conf_entries"]) == (str(scratch / "conf"), [])
    assert not scratch.exists()


def test_each_platform_is_solved_for_the_tables_machine(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runs are belt/mise_lock.py's, never this machine's own (#3932)."""
    monkeypatch.setenv("CONDA_OVERRIDE_OSX", "26.0")
    tree.add("mise.lock", PLATFORMS)
    tree.add("mise.toml", "[tools]\n")
    status, _, err = judged(capfd)
    assert (status, err) == (0, "")
    assert [(call["argv"], call["machine"]) for call in tree.calls()] == [
        (["lock", "--platform", key], mise_lock.NO_GPU | mise_lock.MACHINES[key])
        for key in ("linux-x64", "macos-arm64")
    ]


def test_a_failed_platform_is_named(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first that fails ends the directory's runs."""
    tree.add("mise.lock", PLATFORMS)
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fail")
    assert judged(capfd) == (
        1,
        "",
        (
            "mise resolving\n"
            "mise ERROR no registry answered\n"
            f"{TASK}: CANNOT_JUDGE mise.lock — `mise lock --platform linux-x64`"
            " failed in\n"
            "  scratch (above). Not judged, not passed.\n"
        ),
    )


def test_every_config_beside_a_lock_is_copied(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Locks in two directories: each its own scratch tree, its tracked configs."""
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("b/mise.lock", LOCK)
    tree.add("b/mise.toml", "[tools]\n")
    tree.add("vendor/mise.lock", LOCK)
    status, out, err = judged(capfd)
    assert (status, err) == (0, "")
    assert out == (
        f"{TASK}: a/mise.lock is what `mise lock` writes today\n"
        f"{TASK}: b/mise.lock is what `mise lock` writes today\n"
        f"{TASK}: ok — 2 lock(s), working tree unchanged\n"
    )
    first, second = tree.calls()
    scratch = Path(str(first["trusted"]))
    assert first["cwd"] == str(scratch / "tree1" / "a")
    assert first["files"] == ["mise.lock", "mise.toml"]
    assert second["cwd"] == str(scratch / "tree2" / "b")
    assert second["files"] == ["mise.lock", "mise.toml"]


def test_one_run_regenerates_every_lock_of_a_directory(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With each environment named, so no tool is resolved twice (#3460).

    Each lock is judged by itself, and one whose own config is not tracked
    is a stray, whatever other config sits beside it.
    """
    for name in ("mise", "mise.go", "mise.rust"):
        tree.add(f"{name}.lock", LOCK)
        tree.add(f"{name}.toml", "[tools]\n")
    tree.add("mise.sql.lock", LOCK)
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", LOCK.replace("1.7", "1.8"))
    status, out, err = judged(capfd)
    assert status == 1
    assert out == (
        f"{TASK}: mise.go.lock is what `mise lock` writes today\n"
        f"{TASK}: mise.rust.lock is what `mise lock` writes today\n"
    )
    assert f"{TASK}: mise.sql.lock has no tracked config beside it —\n" in err
    assert f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n" in err
    drifted = f"{TASK}: drifted from today's resolution: mise.sql.lock mise.lock\n"
    assert drifted in err
    [call] = tree.calls()
    assert call["environments"] == "go,rust"
    assert call["files"] == [
        *("mise.go.lock", "mise.go.toml"),
        *("mise.lock", "mise.rust.lock", "mise.rust.toml", "mise.toml"),
    ]


def test_what_a_config_includes_from_its_tree_is_copied(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A local include at its place in scratch; a fetched one is mise's (#3459)."""
    remote = "git::https://github.com/octo/canon.git//mise/include/base.toml?ref=1"
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", f'include = ["own/base.toml", "{remote}"]\n')
    tree.add("a/own/base.toml", "[tools]\n")
    status, _, err = judged(capfd)
    assert (status, err) == (0, "")
    [call] = tree.calls()
    assert call["files"] == ["mise.lock", "mise.toml", "own"]


def test_the_tracked_trees_beside_a_lock_are_copied(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The tree `mise lock` wrote is at its place in scratch, as is a nested one's.

    An untracked file under `.mise/locks/`, another lock's tree and a file
    beside `locks/` are not copied (#3280).
    """
    recorded = {
        path: (mise_npm.RECORDED / mise_npm.FILES[path]).read_text()
        for path in (mise_npm.AUBE_LOCK, mise_npm.PACKAGE)
    }
    for d in ("a", "b"):
        tree.add(f"{d}/mise.lock", LOCK)
        tree.add(f"{d}/mise.toml", mise_npm.CONFIG)
    for path, text in recorded.items():
        tree.add(f"a/{path}", text)
    tree.add("a/.mise/locks/loose.yaml", "x\n", track=False)
    tree.add("a/.mise/tasks/t", "x\n")
    status, _, err = judged(capfd)
    assert (status, err) == (0, "")
    assert [call["trees"] for call in tree.calls()] == [recorded, {}]


def test_a_lock_without_its_config_is_a_stray(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked config does not count: the lock is a stray, and drifted."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n", track=False)
    assert judged(capfd) == (
        1,
        "",
        (
            f"{TASK}: mise.lock has no tracked config beside it —\n"
            "  nothing to regenerate it from. A lock without its config is a\n"
            "  stray; delete it or commit the config that produced it.\n"
            f"{TASK}: drifted from today's resolution: mise.lock\n"
            "  Regenerating is not the whole fix, and that is the accepted cost\n"
            "  (#904): prove the newly resolved assets actually run (#899 ran every\n"
            "  binary in ubuntu:24.04 on both architectures), then commit the lock\n"
            "  in a change of its own.\n"
        ),
    )
    assert tree.calls() == []


def test_a_failed_lock_cannot_judge(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`mise lock` exits 1 on both: each lock's output, in order, and CANNOT_JUDGE."""
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("b/mise.lock", LOCK)
    tree.add("b/mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fail")
    assert judged(capfd) == (
        1,
        "",
        (
            "mise resolving\n"
            "mise ERROR no registry answered\n"
            f"{TASK}: CANNOT_JUDGE a/mise.lock — `mise lock` failed in\n"
            "  scratch (above). Not judged, not passed.\n"
            "mise resolving\n"
            "mise ERROR no registry answered\n"
            f"{TASK}: CANNOT_JUDGE b/mise.lock — `mise lock` failed in\n"
            "  scratch (above). Not judged, not passed.\n"
        ),
    )
    assert [Path(str(c["cwd"])).name for c in tree.calls()] == ["a", "b"]


@pytest.mark.parametrize(
    "gone", ["a/mise.lock", "a/mise.toml", f"a/{mise_npm.PACKAGE}"]
)
def test_a_tracked_file_gone_from_the_disk_leaves_the_rest_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str], gone: str
) -> None:
    """A lock, config or tree file gone: refused by name, the next lock judged."""
    tree.add(f"a/{mise_npm.PACKAGE}", "{}\n")
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("b/mise.lock", LOCK)
    tree.add("b/mise.toml", "[tools]\n")
    (tree.dir / gone).unlink()
    assert judged(capfd) == (
        1,
        f"{TASK}: b/mise.lock is what `mise lock` writes today\n",
        (
            f"{TASK}: {gone}: cannot be read — [Errno 2] No such file or directory:"
            f" '{gone}'\n"
            "  a file this cannot read is not one it may pass\n"
        ),
    )
    assert [Path(str(c["cwd"])).name for c in tree.calls()] == ["b"]


def test_a_drifted_lock_names_the_entries_that_moved(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One entry changed, one dropped, one added: each named, then the diff."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    fresh = (
        'lockfile_version = 4\n\n[[tools.rg]]\nversion = "14.1.1"\n\n'
        '[[tools.rg]]\nversion = "13.0.1"\n\n[[tools.yq]]\nversion = "4"\n'
    )
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", fresh)
    status, out, err = judged(capfd)
    [call] = tree.calls()
    written = f"{call['cwd']}/mise.lock"
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n"
        "  entries that moved (tool#occurrence):\n"
        "  jq#1 (dropped)\n"
        "  rg#2\n"
        "  yq#1 (added)\n"
        "    --- mise.lock\n"
        f"    +++ {written}\n"
        "    @@ -4,7 +4,7 @@\n"
        '     version = "14.1.1"\n'
        "     \n"
        "     [[tools.rg]]\n"
        '    -version = "13.0.0"\n'
        '    +version = "13.0.1"\n'
        "     \n"
        "    -[[tools.jq]]\n"
        '    -version = "1.7"\n'
        "    +[[tools.yq]]\n"
        '    +version = "4"\n'
        f"{TASK}: drifted from today's resolution: mise.lock\n"
        "  Regenerating is not the whole fix, and that is the accepted cost\n"
        "  (#904): prove the newly resolved assets actually run (#899 ran every\n"
        "  binary in ubuntu:24.04 on both architectures), then commit the lock\n"
        "  in a change of its own.\n"
    )


def test_a_lock_with_no_tools_has_no_entries(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A committed lock with no `tools` table: every fresh entry is added."""
    tree.add("mise.lock", "lockfile_version = 4\n")
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", LOCK)
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n"
        "  entries that moved (tool#occurrence):\n"
        "  jq#1 (added)\n"
        "  rg#1 (added)\n"
        "  rg#2 (added)\n"
        "    --- mise.lock\n"
    ), err


def test_a_difference_outside_the_entries_is_said(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a comment differs: no entry moved, and the finding says so."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", f"# @generated\n{LOCK}")
    status, out, err = judged(capfd)
    [call] = tree.calls()
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n"
        "  the difference is outside every [[tools.*]] entry:\n"
        "    --- mise.lock\n"
        f"    +++ {call['cwd']}/mise.lock\n"
        "    @@ -1,3 +1,4 @@\n"
        "    +# @generated\n"
    )


def test_a_changed_tree_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run writes into the tree: red, naming before and after."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "dirty")
    assert judged(capfd) == (
        1,
        f"{TASK}: mise.lock is what `mise lock` writes today\n",
        (
            f"{TASK}: the working tree CHANGED during the check —\n"
            "  it must run entirely in scratch. Before:\n"
            "    A  mise.lock\n"
            "    A  mise.toml\n"
            "  After:\n"
            "    A  mise.lock\n"
            "    A  mise.toml\n"
            "    ?? stray.txt\n"
        ),
    )


def test_a_changed_tree_and_a_stray_are_both_said(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tree changes and a lock is a stray: both findings, red once."""
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("b/mise.lock", LOCK)
    tree.commit()
    monkeypatch.setenv("STUB_MODE", "dirty")
    status, _, err = judged(capfd)
    assert status == 1
    assert err == (
        f"{TASK}: b/mise.lock has no tracked config beside it —\n"
        "  nothing to regenerate it from. A lock without its config is a\n"
        "  stray; delete it or commit the config that produced it.\n"
        f"{TASK}: the working tree CHANGED during the check —\n"
        "  it must run entirely in scratch. Before:\n"
        "    (clean)\n"
        "  After:\n"
        "    ?? stray.txt\n"
        f"{TASK}: drifted from today's resolution: b/mise.lock\n"
        "  Regenerating is not the whole fix, and that is the accepted cost\n"
        "  (#904): prove the newly resolved assets actually run (#899 ran every\n"
        "  binary in ubuntu:24.04 on both architectures), then commit the lock\n"
        "  in a change of its own.\n"
    )


def test_a_clean_tree_that_changes_says_clean(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A committed tree before the run is spelled `(clean)`."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    tree.commit()
    monkeypatch.setenv("STUB_MODE", "dirty")
    status, _, err = judged(capfd)
    assert status == 1
    assert err.endswith(
        "  it must run entirely in scratch. Before:\n"
        "    (clean)\n"
        "  After:\n"
        "    ?? stray.txt\n"
    )


def test_every_stray_is_named_in_the_sum(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two strays: both judged, both named in the one drifted finding."""
    tree.add("a/mise.lock", LOCK)
    tree.add("b/mise.lock", LOCK)
    stray = (
        "has no tracked config beside it —\n"
        "  nothing to regenerate it from. A lock without its config is a\n"
        "  stray; delete it or commit the config that produced it.\n"
    )
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: a/mise.lock {stray}"
        f"{TASK}: b/mise.lock {stray}"
        f"{TASK}: drifted from today's resolution: a/mise.lock b/mise.lock\n"
        "  Regenerating is not the whole fix, and that is the accepted cost\n"
        "  (#904): prove the newly resolved assets actually run (#899 ran every\n"
        "  binary in ubuntu:24.04 on both architectures), then commit the lock\n"
        "  in a change of its own.\n"
    )


@pytest.mark.parametrize(
    ("fresh", "where"),
    [
        pytest.param("tools = 1\n", "tools is not an object", id="tools"),
        pytest.param("[tools]\nrg = 1\n", "rg is not a list", id="a tool"),
    ],
)
def test_a_fresh_lock_of_the_wrong_shape_is_refused_naming_it(
    fresh: str,
    where: str,
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loader's refusal is written, naming the lock it read."""
    tree.add("mise.lock", PLATFORMS)
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", fresh)
    assert judged(capfd)[0::2] == (
        1,
        f"{TASK}: {tree.calls()[0]['cwd']}/mise.lock: {where}\n",
    )


def test_a_committed_lock_of_the_wrong_shape_is_refused_naming_it(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """By its path in the tree, before mise runs; the next directory's is judged."""
    tree.add("a/mise.lock", "tools = 1\n")
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", FRESH)
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{TASK}: a/mise.lock: cannot be read — tools is not an object\n"
        "  a file this cannot read is not one it may pass\n"
        f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n"
    )
    assert err.endswith(drifted("mise.lock"))


def test_a_git_that_cannot_say_the_trees_state_ends_the_task(
    tree: Tree, capfd: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """`git status` failing is git's error, never two empty states that agree."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    real = support.tool("git")
    store.plant(
        tree.log.parent / "git",
        "#!/bin/sh\n"
        f'[ "$1" = status ] && exit {support.GIT_FATAL}\n'
        f'exec "{real}" "$@"\n',
    )
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not read the tree's state \(exit {support.GIT_FATAL}\): $",
    ):
        lock_idempotent.main([])
    capfd.readouterr()


def test_arguments_are_refused(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command takes none: argparse's refusal, nothing run."""
    tree.add("mise.lock", LOCK)
    monkeypatch.setattr(sys, "argv", [TASK])
    with pytest.raises(SystemExit) as ended:
        lock_idempotent.main(["extra"])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr().err.endswith("error: unrecognized arguments: extra\n")
    assert tree.calls() == []


def drifted(*locks: str) -> str:
    """Spell the run's last finding, naming the drifted locks.

    Returns:
        The finding as the run writes it.

    """
    return (
        f"{TASK}: drifted from today's resolution: {' '.join(locks)}\n"
        "  Regenerating is not the whole fix, and that is the accepted cost\n"
        "  (#904): prove the newly resolved assets actually run (#899 ran every\n"
        "  binary in ubuntu:24.04 on both architectures), then commit the lock\n"
        "  in a change of its own.\n"
    )


FRESH = 'lockfile_version = 4\n\n[[tools.rg]]\nversion = "14.1.1"\n'


def status(tree: Tree) -> str:
    """Read the planted tree's state, untracked files included.

    Returns:
        `git status --porcelain`'s text.

    """
    return subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=tree.dir,
        env=tree.env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def beside(tree: Tree, top: Path) -> list[Path]:
    """List every path under `top` outside the planted repository.

    Returns:
        The paths, sorted; nothing under `tree.dir`, nor it.

    """
    return sorted(
        path
        for entry in top.iterdir()
        if entry != tree.dir
        for path in (entry, *entry.rglob("*"))
    )


def test_a_drifted_lock_is_handed_over_at_its_path(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """LOCK_CANDIDATES set: each fresh lock at its path, its words beside them."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", "[tools]\n")
    tree.add("b/mise.lock", LOCK)
    tree.commit()
    candidates = tmp_path / "handed" / "candidates"
    monkeypatch.setenv("LOCK_CANDIDATES", str(candidates))
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", FRESH)
    status_before = status(tree)
    code, out, err = judged(capfd)
    assert (code, out) == (1, "")
    assert err.endswith(drifted("a/mise.lock", "b/mise.lock", "mise.lock")), err
    assert status(tree) == status_before == ""
    handed = sorted(
        p.relative_to(candidates).as_posix()
        for p in candidates.rglob("*")
        if p.is_file()
    )
    assert handed == ["a/mise.lock", "mise.lock"]
    assert (candidates / "mise.lock").read_text() == FRESH
    assert (candidates / "a" / "mise.lock").read_text() == FRESH
    assert lock_idempotent.summary(candidates) == tmp_path / "handed" / "candidates.md"
    assert (tmp_path / "handed" / "candidates.md").read_text() == (
        "a/mise.lock is NOT what `mise lock` writes today.\n"
        "entries that moved (tool#occurrence):\n"
        "jq#1 (dropped)\n"
        "rg#2 (dropped)\n"
        "mise.lock is NOT what `mise lock` writes today.\n"
        "entries that moved (tool#occurrence):\n"
        "jq#1 (dropped)\n"
        "rg#2 (dropped)\n"
    )


def test_a_clean_lock_hands_nothing_over(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """LOCK_CANDIDATES set, every lock what `mise lock` writes: nothing made."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    tree.commit()
    candidates = tmp_path / "handed" / "candidates"
    monkeypatch.setenv("LOCK_CANDIDATES", str(candidates))
    code, _, err = judged(capfd)
    assert (code, err) == (0, "")
    assert not (tmp_path / "handed").exists()
    assert status(tree) == ""


@pytest.mark.parametrize("handed", [None, ""], ids=["unset", "empty"])
def test_without_lock_candidates_nothing_is_written(
    handed: str | None,
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """No directory named: a drifted lock is red, and no file is written."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    tree.commit()
    if handed is None:
        monkeypatch.delenv("LOCK_CANDIDATES", raising=False)
    else:
        monkeypatch.setenv("LOCK_CANDIDATES", handed)
    monkeypatch.setenv("STUB_MODE", "fresh")
    monkeypatch.setenv("STUB_FRESH", FRESH)
    # Everything beside the planted repository but the stub's own log,
    # which the run writes. The repository is `status(tree)`'s: its
    # `.git` is written by git's own detached maintenance (#2755).
    before = sorted({*beside(tree, tmp_path), tree.log})
    code, out, err = judged(capfd)
    assert (code, out) == (1, "")
    assert err.startswith(f"{TASK}: mise.lock is NOT what `mise lock` writes today.\n")
    assert beside(tree, tmp_path) == before
    assert status(tree) == ""


def test_a_stray_is_not_handed_over(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A lock with no config beside it has no fresh text to hand over."""
    tree.add("mise.lock", LOCK)
    tree.commit()
    candidates = tmp_path / "handed" / "candidates"
    monkeypatch.setenv("LOCK_CANDIDATES", str(candidates))
    code, _, err = judged(capfd)
    assert code == 1
    assert "mise.lock has no tracked config beside it" in err
    assert not (tmp_path / "handed").exists()


def test_no_lock_prints_the_skip_line(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked mise.lock, an untracked one beside: the skip, mise never run.

    The selection is the belt's (`selections.selected("mise-locks")`, #2295).
    """
    tree.add("mise.toml", "[tools]\n")
    tree.add("mise.lock", LOCK, track=False)
    assert judged(capfd) == (0, f"{TASK}: no mise.lock tracked, skipped\n", "")
    assert tree.calls() == []


def test_output_that_is_not_utf_8_is_shown(
    tree: Tree, capfd: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """Mise's words with each such byte as its escape, then the refusal."""
    tree.add("mise.lock", LOCK)
    tree.add("mise.toml", "[tools]\n")
    failing = "#!/bin/sh\nprintf 'no \\377\\n'\nexit 1\n"
    store.plant(tree.log.parent / "mise", failing)
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err.startswith(f"no \\xff\n{TASK}: CANNOT_JUDGE mise.lock")


@pytest.mark.parametrize("above", ["", "../.."], ids=["absolute", "climbing"])
def test_an_include_from_outside_the_repository_is_refused(
    above: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named as this audit's limit; the file is not touched, and mise not asked."""
    beside = tree.dir.parent / "beside.toml"
    beside.write_text("[tools]\n")
    beside.chmod(0o444)
    entry = f"{above or beside.parent}/beside.toml"
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", f'include = ["{entry}"]\n')
    assert judged(capfd) == (
        1,
        "",
        (
            f"{TASK}: a/mise.toml: includes {entry}, which this audit does not"
            " follow —\n"
            "  it runs `mise lock` on a copy of the repository's own files, and\n"
            "  an entry that is absolute or leaves the repository is none.\n"
        ),
    )
    assert tree.calls() == []


def test_a_file_included_after_a_remote_one_is_named(tree: Tree) -> None:
    """The remote is mise's to fetch, and ends no list."""
    tree.add("mise.toml", 'include = ["git::https://x.org/y.git//z", "own.toml"]\n')
    assert lock_idempotent.included_by("mise.toml") == ["own.toml"]


def test_an_include_no_path_can_hold_is_refused(tree: Tree) -> None:
    """By the entry and the config it is in."""
    tree.add("a/mise.toml", 'include = ["a\\u0000b"]\n')
    with pytest.raises(decoded.UndecodableError) as refused:
        lock_idempotent.included_by("a/mise.toml")
    assert str(refused.value) == "an entry of a/mise.toml's include is not a path"


def test_an_include_above_the_config_and_in_the_repository_is_copied(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """At its own path in the scratch tree, where the copied config finds it."""
    tree.add("own.toml", "[tools]\n")
    tree.add("a/mise.lock", LOCK)
    tree.add("a/mise.toml", 'include = ["../own.toml"]\n')
    scratch = tree.dir.parent / "scratch"
    (scratch / "conf").mkdir(parents=True)
    top = lock_idempotent.regenerated(["a/mise.lock"], scratch, 1)
    assert (top / "own.toml").read_text() == "[tools]\n"
    assert capfd.readouterr() == ("", "")


def test_no_mise_leaves_each_lock_unjudged(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Refused by name for each directory, and never a traceback."""
    for name in ("mise", "a/mise"):
        tree.add(f"{name}.lock", LOCK)
        tree.add(f"{name}.toml", "[tools]\n")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bare"))
    said = f"{TASK}: mise: No such file or directory\n"
    assert judged(capfd) == (1, "", said * 2)


def test_a_failed_lock_is_refused_after_its_output(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`regenerated` says mise's output, then raises the locks' one refusal."""
    for name in ("mise", "mise.rust"):
        tree.add(f"{name}.lock", LOCK)
        tree.add(f"{name}.toml", "[tools]\n")
    monkeypatch.setenv("STUB_MODE", "fail")
    scratch = tree.dir.parent / "scratch"
    (scratch / "conf").mkdir(parents=True)
    with pytest.raises(findings.RefusedError) as refused:
        lock_idempotent.regenerated(["mise.lock", "mise.rust.lock"], scratch, 1)
    assert (
        str(refused.value),
        refused.value.detail,
        refused.value.subject,
        refused.value.status,
    ) == (
        "CANNOT_JUDGE mise.lock mise.rust.lock — `mise lock` failed in",
        ("scratch (above). Not judged, not passed.",),
        "",
        1,
    )
    assert capfd.readouterr() == (
        "",
        "mise resolving\nmise ERROR no registry answered\n",
    )


def test_the_tracked_locks_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert lock_idempotent.locks() == Skip("no mise.lock tracked")
    planted = tmp_path / "mise/mise.lock"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert lock_idempotent.locks() == ["mise/mise.lock"]
