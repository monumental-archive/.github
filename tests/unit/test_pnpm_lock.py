"""Rows for pnpm_lock.py, the one reader of the root lockfile (#3084)."""

import re
from typing import TYPE_CHECKING

import pytest

from belt import findings, pnpm_lock

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

LOCK = "lockfileVersion: '9.0'\n"


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give the row a directory to plant in, and step into it.

    Returns:
        The directory.

    """
    planted = tmp_path / "tree"
    planted.mkdir()
    monkeypatch.chdir(planted)
    return planted


def test_an_untracked_lockfile_is_none(tree: Path, track: support.Track) -> None:
    """On disk and not git's: not the repository's."""
    track(tree)
    (tree / "pnpm-lock.yaml").write_text(LOCK)
    assert pnpm_lock.read() is None


def test_a_tracked_lockfile_is_its_text(tree: Path, track: support.Track) -> None:
    """Its lines, a CRLF read as LF."""
    (tree / "pnpm-lock.yaml").write_bytes(b"lockfileVersion: '9.0'\r\n")
    track(tree)
    assert pnpm_lock.read() == LOCK


def test_a_lockfile_that_is_not_utf8_is_refused(
    tree: Path, track: support.Track
) -> None:
    """The decoder's words, the lockfile the subject."""
    (tree / "pnpm-lock.yaml").write_bytes(b"lockfileVersion: \xff\n")
    track(tree)
    with pytest.raises(findings.RefusedError) as refused:
        pnpm_lock.read()
    assert (refused.value.subject, str(refused.value)) == (
        "pnpm-lock.yaml",
        "not UTF-8: byte 17 cannot be decoded",
    )


def test_a_lockfile_that_is_a_directory_is_refused(
    tree: Path, track: support.Track
) -> None:
    """Tracked as a file, a directory on disk: the read's own words."""
    lockfile = tree / "pnpm-lock.yaml"
    lockfile.write_text(LOCK)
    track(tree)
    lockfile.unlink()
    lockfile.mkdir()
    with pytest.raises(findings.RefusedError) as refused:
        pnpm_lock.read()
    assert (refused.value.subject, str(refused.value)) == (
        "pnpm-lock.yaml",
        "[Errno 21] Is a directory: 'pnpm-lock.yaml'",
    )


def test_a_path_from_below_the_top_is_read_there(
    tree: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two directories down: git and the read both take the path."""
    (tree / "pnpm-lock.yaml").write_text(LOCK)
    track(tree)
    (tree / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(tree / "a" / "b")
    assert pnpm_lock.read("../../pnpm-lock.yaml") == LOCK


@pytest.mark.parametrize(
    ("line", "entry"),
    [
        ("  vitest@4.1.12:", True),
        ("  vitest@4.1.12(vite@8.4.5):", True),
        ("  '@fast-check/vitest@0.6.2(vitest@5.1.2)':", False),
        ("      vitest: 5.1.2(vite@8.4.5)", False),
        ("        version: 0.6.2(vitest@5.1.2)", False),
        ("  vitest-extra@1.0.0:", False),
    ],
)
def test_an_entry_is_a_packages_own_key(line: str, *, entry: bool) -> None:
    """Pnpm's own lines: a key names its package, a dependency or peer does not."""
    lock = f"packages:\n\n{line}\n"
    pattern = pnpm_lock.ENTRY.format(name="vitest")
    assert (re.search(pattern, lock) is not None) == entry
