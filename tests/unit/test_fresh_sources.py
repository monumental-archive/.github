"""Table tests for `belt fresh-sources`: belt/fresh_sources.py, in process (#3389).

Each row plants a git tree whose files are all as old as OLD, stands in
it and calls the command's `main`; `--library`'s have a toolchain
planted beside it, which a stand-in rustc names. What cargo makes of the
times is tests/repo/test_fresh_sources.py's.
"""

import os
import time
from typing import TYPE_CHECKING

import pytest

from belt import findings, fresh_sources, tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

NIGHTLY = "nightly-2026-11-01"
RUSTUP = f"#!/bin/sh\necho {NIGHTLY}\necho rust-src\n"
# Names the toolchain it is run under, as rustup's proxy does.
RUSTC = """\
#!/bin/sh
[ "$*" = "--print sysroot" ] && echo "${STUB_HOME}/${RUSTUP_TOOLCHAIN}"
"""
CORE = "lib/rustlib/src/rust/library/core/src/lib.rs"
VENDORED = "lib/rustlib/src/rust/library/vendor/a b/lib.rs"
COMPILED = "lib/rustlib/x86_64-unknown-linux-gnu/lib/libcore.rlib"

# A time long before any run of the suite.
OLD = 1_000_000_000


@pytest.fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant a repository of two old files and stand in it.

    Returns:
        The tree.

    """
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    for name in ("Cargo.toml", "src/a b.rs"):
        (root / name).write_text("")
        os.utime(root / name, (OLD, OLD))
    track(root)
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def toolchain(
    tree: Path, tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Plant the declared nightly beside the tree, every file as old as OLD.

    Returns:
        The nightly's directory.

    """
    assert tree.is_dir()
    root = tmp_path / NIGHTLY
    for name in (CORE, VENDORED, COMPILED):
        (root / name).parent.mkdir(parents=True)
        (root / name).write_text("")
        os.utime(root / name, (OLD, OLD))
    store.toolchain(tmp_path / "bin" / "rustup", RUSTUP)
    store.toolchain(tmp_path / "bin" / "rustc", RUSTC)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=os.pathsep)
    monkeypatch.setenv("STUB_HOME", str(tmp_path))
    monkeypatch.setenv("FUZZ_TOOLCHAIN", NIGHTLY)
    monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")
    return root


def test_library_gives_every_file_under_the_library_source_the_epoch(
    tree: Path, toolchain: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The source alone, a link to nothing passed over, and no tracked file."""
    (toolchain / CORE).with_name("link").symlink_to("nowhere")
    assert fresh_sources.main(["--library"]) == 0
    for name in (CORE, VENDORED):
        aged = (toolchain / name).stat()
        assert (aged.st_atime, aged.st_mtime) == (0, 0)
    assert (toolchain / COMPILED).stat().st_mtime == OLD
    assert (tree / "Cargo.toml").stat().st_mtime == OLD
    assert capfd.readouterr() == (
        f"fresh-sources: 2 files of {NIGHTLY}'s library given the epoch\n",
        "",
    )


def test_without_library_no_file_outside_the_repository_is_touched(
    tree: Path, toolchain: Path
) -> None:
    """The toolchain keeps its times where the tracked files take new ones."""
    assert fresh_sources.main([]) == 0
    assert (tree / "Cargo.toml").stat().st_mtime > OLD
    for name in (CORE, VENDORED, COMPILED):
        assert (toolchain / name).stat().st_mtime == OLD


@pytest.mark.usefixtures("toolchain")
def test_library_with_no_nightly_declared_is_the_search_s_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No toolchain is guessed at: the search could not build either."""
    monkeypatch.delenv("FUZZ_TOOLCHAIN")
    with pytest.raises(findings.RefusedError, match=r"^FUZZ_TOOLCHAIN is not declared"):
        fresh_sources.main(["--library"])


def test_every_tracked_file_gets_the_present_time(
    tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each one's time is the command's, and the line counts them."""
    before = time.time()
    assert fresh_sources.main([]) == 0
    after = time.time()
    for name in ("Cargo.toml", "src/a b.rs"):
        # A file system may keep a time coarser than the clock's.
        assert before - 1 <= (tree / name).stat().st_mtime <= after + 1
    assert capfd.readouterr() == (
        "fresh-sources: 2 tracked files given the present time\n",
        "",
    )


def test_an_untracked_file_is_left(tree: Path) -> None:
    """What the job restored or made keeps its own time."""
    built = tree / "built"
    built.write_text("")
    os.utime(built, (OLD, OLD))
    assert fresh_sources.main([]) == 0
    assert built.stat().st_mtime == OLD


def test_a_tracked_name_with_no_file_is_passed_over(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A link to nothing and a deleted file: neither made, the rest done."""
    (tree / "link").symlink_to("nowhere")
    track(tree)
    (tree / "Cargo.toml").unlink()
    assert fresh_sources.main([]) == 0
    assert (tree / "src" / "a b.rs").stat().st_mtime > OLD
    assert not (tree / "nowhere").exists()
    assert not (tree / "Cargo.toml").exists()
    assert capfd.readouterr().out == (
        "fresh-sources: 1 tracked files given the present time\n"
    )


def test_a_git_that_cannot_answer_ends_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository: git's refusal, and no line that says it was done."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the tracked files \(exit 128\):",
    ):
        fresh_sources.main([])
