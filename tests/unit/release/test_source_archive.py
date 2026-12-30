"""Run belt/release/source_archive.py, the source-archive build, on a stub git.

#1384 moved the step "Build the archive twice and prove determinism"
out of build-source-archive.yml into the helper, refusals unchanged.

WHAT RUNS. The command's `main`, called in this process (#1698, #2177),
with a stub `git` first on PATH. The stub answers `archive` by copying
the row's planted .tar.gz for each call in turn (the first build, then
the check build) to the `-o` path, and `ls-files` with the row's count
of tracked paths. The archives are real gzip tarballs, so the helper
counts real entries.
"""

import gzip
import hashlib
import io
import itertools
import os
import sys
import tarfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, launcher
from belt.release import source_archive

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

COMMAND = "source-archive"
VERSION = "1.3.4"

GIT_STUB = """#!/usr/bin/env bash
# Stub `git`: `archive ... -o OUT REF` copies the next planted archive;
# `ls-files` lists STUB_TRACKED names; STUB_FAIL fails `archive`.
set -euo pipefail
printf '%s\\n' "$*" >> "${STUB_LOG}"
case $1 in
  ls-files) for ((i = 0; i < STUB_TRACKED; i++)); do printf 'file%s\\0' "${i}"; done ;;
  archive)
    if [[ -n ${STUB_FAIL} ]]; then echo "fatal: not a valid object" >&2; exit 128; fi
    n=$(cat "${STUB_COUNTER}" 2> /dev/null || echo 0)
    echo $((n + 1)) > "${STUB_COUNTER}"
    out=""
    while [[ $# -gt 0 ]]; do
      if [[ $1 == -o ]]; then out=$2; fi
      shift
    done
    cp "${STUB_PLANTED}/${n}.tar.gz" "${out}"
    ;;
  *) echo "git stub: refusing $*" >&2; exit 2 ;;
esac
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["source-archive"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def tarball(entries: int, salt: str = "") -> bytes:
    """Make a gzip tarball with a number of file entries.

    Returns:
        Its bytes, identical for identical arguments.

    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for i in range(entries):
            data = f"{salt}{i}\n".encode()
            info = tarfile.TarInfo(f"p/file{i}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


@dataclass
class Run:
    """What the helper did."""

    returncode: int
    stdout: str
    stderr: str
    git: list[str]
    shipped: list[str]


@dataclass
class Archiving:
    """One release laid out: where the stub logs and the helper ships."""

    git_log: Path
    dist: Path

    def ran(self, status: int, said: tuple[str, str]) -> Run:
        """Read what the command's run did.

        Returns:
            Its status, output, the git log and what dist/ holds.

        """
        out, err = said
        log, dist = self.git_log, self.dist
        return Run(
            status,
            out,
            err,
            log.read_text().splitlines() if log.exists() else [],
            sorted(p.name for p in dist.iterdir()) if dist.is_dir() else [],
        )


class Archive(Protocol):
    """What the `archive` fixture hands a row."""

    def __call__(
        self,
        archives: tuple[bytes, bytes],
        tracked: int,
        repo: str = ...,
        *,
        fail: bool = ...,
    ) -> Archiving:
        """Run archive."""
        ...


@pytest.fixture
def archive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
) -> Archive:
    """Lay out two planted builds and a tracked count for the command.

    Returns:
        A function that lays out one release and returns it.

    """
    made = itertools.count()

    def lay_out(
        archives: tuple[bytes, bytes],
        tracked: int,
        repo: str = "monumental-archive/edtf",
        *,
        fail: bool = False,
    ) -> Archiving:
        tmp = tmp_path / f"archive{next(made)}"
        stubs, planted, work = tmp / "bin", tmp / "planted", tmp / "work"
        for p in (planted, work):
            p.mkdir(parents=True)
        store.plant(stubs / "git", GIT_STUB)
        for i, data in enumerate(archives):
            (planted / f"{i}.tar.gz").write_bytes(data)
        log = tmp / "git.log"
        environ = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            VERSION=VERSION,
            GITHUB_REPOSITORY=repo,
            STUB_LOG=str(log),
            STUB_COUNTER=str(tmp / "counter"),
            STUB_PLANTED=str(planted),
            STUB_TRACKED=str(tracked),
            STUB_FAIL="1" if fail else "",
        )
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(work)
        monkeypatch.setattr(sys, "argv", [COMMAND])
        return Archiving(log, work / "dist")

    return lay_out


def sha(data: bytes) -> str:
    """Hash planted bytes.

    Returns:
        The hex sha256.

    """
    return hashlib.sha256(data).hexdigest()


# Two equal builds of the tagged tree pass.
def test_two_equal_builds_ship_one_archive(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """Both builds archive the tag under the release's prefix."""
    data = tarball(5)
    archiving = archive((data, data), tracked=5)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    base = f"edtf-{VERSION}"
    assert f"::notice::{base}.tar.gz: 5 entries, digest {sha(data)}\n" == run.stdout
    assert run.shipped == [f"{base}.tar.gz"]
    archives = [x for x in run.git if x.startswith("archive")]
    assert len(archives) == 2  # the build, then the check build
    assert (
        f"archive --format=tar.gz --prefix={base}/ -o dist/{base}.tar.gz v{VERSION}"
    ) == archives[0]
    assert archives[1].startswith(f"archive --format=tar.gz --prefix={base}/ -o ")
    assert archives[1].endswith(f"/{base}.check.tar.gz v{VERSION}")


def test_a_dist_the_tree_already_holds_is_shipped_into(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """A checkout that tracks dist/ gets the archive beside its files."""
    data = tarball(3)
    archiving = archive((data, data), tracked=3)
    archiving.dist.mkdir()
    (archiving.dist / "tracked.txt").write_text("x\n")
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.shipped == [f"edtf-{VERSION}.tar.gz", "tracked.txt"]


def test_a_dot_repository_gets_a_visible_name(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """The .github repository's asset is github-<version>.tar.gz."""
    data = tarball(2)
    archiving = archive((data, data), tracked=2, repo="monumental-archive/.github")
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.shipped == [f"github-{VERSION}.tar.gz"]


def test_more_than_half_the_tracked_files_is_enough(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """Four entries for seven tracked files: 4 > 7 // 2."""
    data = tarball(4)
    archiving = archive((data, data), tracked=7)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr


# One row per refusal, each message asserted.
def test_two_builds_that_differ_are_refused(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """The archive is not reproducible, so nothing can check it."""
    a, b = tarball(5), tarball(5, salt="x")
    archiving = archive((a, b), tracked=5)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert (
        f"::error::source-archive: source archive is not deterministic"
        f" ({sha(a)} vs {sha(b)})\n"
    ) == run.stderr
    assert "ls-files" not in run.git


@pytest.mark.parametrize(("entries", "tracked"), [(3, 7), (2, 4)])
def test_half_the_tracked_files_is_refused(
    capfd: pytest.CaptureFixture[str], archive: Archive, entries: int, tracked: int
) -> None:
    """Three entries for seven tracked files, and exactly half, are too few."""
    data = tarball(entries)
    archiving = archive((data, data), tracked=tracked)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == (
        f"::error::source-archive: archive lists {entries} entries"
        f" for {tracked} tracked files\n"
    )


def test_an_empty_archive_is_refused(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """No entries at all is a truncated stream."""
    data = tarball(0)
    archiving = archive((data, data), tracked=4)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert (
        run.stderr
        == "::error::source-archive: archive lists 0 entries for 4 tracked files\n"
    )


@pytest.mark.parametrize(
    ("kept", "why"),
    [
        (0, "empty file"),
        (-30, "Compressed file ended before the end-of-stream marker"),
        # Every entry reads: only the checksum at its end is cut.
        (-1, "Compressed file ended before the end-of-stream marker"),
    ],
)
def test_an_archive_that_does_not_read_is_refused(
    capfd: pytest.CaptureFixture[str], archive: Archive, kept: int, why: str
) -> None:
    """The same bytes twice, and no archive: a finding, never a traceback."""
    data = tarball(4)[:kept]
    archiving = archive((data, data), tracked=1)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr.startswith(
        f"::error::source-archive: the archive does not read: {why}"
    )


def test_a_failing_git_fails_the_step_in_its_words(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """A tag git cannot archive: one finding, git's status and message in it."""
    data = tarball(1)
    archiving = archive((data, data), tracked=1, fail=True)
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == (
        "source-archive: git could not archive v1.3.4 (exit 128):"
        " fatal: not a valid object\n"
    )
    assert not run.stdout


@pytest.mark.parametrize("name", ["VERSION", "GITHUB_REPOSITORY"])
def test_an_input_not_set_is_refused(
    archive: Archive, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name the step does not set is refused before git runs."""
    data = tarball(1)
    archiving = archive((data, data), tracked=1)
    monkeypatch.delenv(name)
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        source_archive.build()
    assert not archiving.git_log.exists()


def test_a_repository_of_another_shape_is_refused(
    capfd: pytest.CaptureFixture[str], archive: Archive
) -> None:
    """A finding before git runs, never a traceback (#3723)."""
    data = tarball(1)
    archiving = archive((data, data), tracked=1, repo="edtf")
    status = launcher.ended(lambda: source_archive.main([]))
    run = archiving.ran(status, capfd.readouterr())
    assert (run.returncode, run.stderr) == (
        1,
        "source-archive: 'edtf' is not a repository's owner/name\n",
    )
    assert not archiving.git_log.exists()


def test_two_builds_that_differ_raise_their_refusal(archive: Archive) -> None:
    """The build raises the refusal, annotated, status 1, naming no file."""
    a, b = tarball(5), tarball(5, salt="x")
    archive((a, b), tracked=5)
    with pytest.raises(findings.RefusedError) as refused:
        source_archive.build()
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        f"source archive is not deterministic ({sha(a)} vs {sha(b)})",
        "",
        1,
        True,
    )
