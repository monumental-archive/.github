"""source_archive.py, the source-archive build, on any repository and git.

The properties of `test_source_archive.py`'s fixed rows (#1556), over
generated owners, repository names and versions, and over what git
writes and lists. `git` is replaced in-process: `archive` writes the
drawn bytes, of the build and of the check build; `ls-files` lists the
drawn number of paths.

- V: the asset is dist/<name>-<VERSION>.tar.gz, archived under the
  prefix <name>-<VERSION>/ from the tag v<VERSION>, where <name> is the
  repository's name after the owner with exactly one leading dot
  stripped: `.github` ships `github`, `..x` ships `.x`, and a name with
  no leading dot ships as it is.
- V: the archive ships exactly when both builds are the same bytes, they
  read as a gzipped tar, and it lists more than half as many entries as
  the tree tracks; each other case is its own refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import gzip
import hashlib
import io
import tarfile
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, tracked
from belt.release import source_archive as source
from tests.support.ended import ended
from tests.support.outcome import outcome

# GitHub's own alphabets: an owner is letters, digits and hyphens; a
# repository name adds dots and underscores, and is never `.` or `..`.
OWNER = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9-]{0,10}", fullmatch=True)


def not_dots(name: str) -> bool:
    """Say whether a repository name is anything but `.` or `..`.

    Returns:
        True for a name GitHub allows.

    """
    return name not in {".", ".."}


NAME = st.from_regex(r"[A-Za-z0-9._-]{1,12}", fullmatch=True).filter(not_dots)
VERSION = st.from_regex(
    r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(-[a-z0-9.]{1,6})?", fullmatch=True
)


def tarball(entries: int = 2, salt: str = "") -> bytes:
    """Make one small gzip tarball, the same bytes for the same arguments.

    Returns:
        Its bytes.

    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for i in range(entries):
            info = tarfile.TarInfo(f"p/{salt}file{i}")
            info.mtime = 0
            tar.addfile(info, io.BytesIO(b""))
    return gzip.compress(buf.getvalue(), compresslevel=1, mtime=0)


class FakeGit:
    """A stand-in `git`: `ls-files` lists paths, `archive` writes the next build."""

    def __init__(self, builds: tuple[bytes, bytes], files: int) -> None:
        """Hold what each build writes, with no `git archive` call seen."""
        self.calls: list[list[str]] = []
        self.builds = iter(builds)
        self.files = files

    def __call__(self, _what: str, args: list[str], _root: Path | None = None) -> bytes:
        """Answer one run, keeping an `archive` call's arguments.

        Returns:
            What git would print.

        """
        if args[0] == "ls-files":
            return b"".join(b"%d\0" % number for number in range(self.files))
        self.calls.append(args)
        Path(args[args.index("-o") + 1]).write_bytes(next(self.builds))
        return b""


# V: the name after the owner, one leading dot stripped.
@given(OWNER, NAME, VERSION)
@example("monumental-archive", ".github", "1.70.2")
@example("o", "..x", "1.0.0")
@example("o", "x.", "1.0.0")
def test_one_leading_dot_stripped(owner: str, name: str, version: str) -> None:
    """The asset, its prefix and the tag follow the stripped name."""
    shipped = name.removeprefix(".")
    base = f"{shipped}-{version}"
    data = tarball()
    git = FakeGit((data, data), 2)
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(tracked, "answer", git)
        patched.chdir(tmp)
        patched.setenv("VERSION", version)
        patched.setenv("GITHUB_REPOSITORY", f"{owner}/{name}")
        notice = source.build()
        dist = sorted(p.name for p in (Path(tmp) / "dist").iterdir())
    assert dist == [f"{base}.tar.gz"]
    assert notice.startswith(f"{base}.tar.gz: "), notice
    assert len(git.calls) == 2  # the build, then the check build
    for call in git.calls:
        assert f"--prefix={base}/" in call
        assert call[-1] == f"v{version}"


def sha(data: bytes) -> str:
    """Hash bytes as the step does.

    Returns:
        The sha256, hex.

    """
    return hashlib.sha256(data).hexdigest()


class Written(NamedTuple):
    """What git writes for one build: a tar of `entries`, cut to `kept`."""

    entries: int
    salt: str
    kept: float

    def content(self) -> bytes:
        """Write it.

        Returns:
            Its bytes; the whole archive where `kept` is 1.

        """
        data = tarball(self.entries, self.salt)
        return data[: int(len(data) * self.kept)]


WRITTEN = st.builds(
    Written,
    entries=st.integers(0, 6),
    salt=st.sampled_from(["", "", "x"]),
    kept=st.sampled_from([1.0, 1.0, 1.0]) | st.floats(0, 1, exclude_max=True),
)


# V: the archive ships, or the first thing wrong with it is said.
@given(
    WRITTEN.flatmap(lambda one: st.tuples(st.just(one), st.just(one) | WRITTEN)),
    st.integers(0, 14),
)
@example((Written(3, "", 1), Written(3, "x", 1)), 3)  # same length, other bytes
@example((Written(3, "", 1), Written(3, "", 1)), 6)  # exactly half
@example((Written(3, "", 0), Written(3, "", 0)), 1)  # nothing written, twice
@example((Written(0, "", 1), Written(0, "", 1)), 0)  # an empty tree
def test_an_archive_ships_only_whole_and_reproduced(
    builds: tuple[Written, Written], files: int
) -> None:
    """Against what git wrote each time and how many files it tracks."""
    first, check = (build.content() for build in builds)
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(tracked, "answer", FakeGit((first, check), files))
        patched.chdir(tmp)
        patched.setenv("VERSION", "1.0.0")
        patched.setenv("GITHUB_REPOSITORY", "o/r")
        did = ended("source-archive", lambda: source.main([]))
    entries = builds[0].entries
    refused = "::error::source-archive: "
    if first != check:
        said = f"source archive is not deterministic ({sha(first)} vs {sha(check)})"
        assert (did.status, did.err) == (1, f"{refused}{said}\n")
    elif builds[0].kept < 1:
        assert did.status == 1
        assert did.err.startswith(f"{refused}the archive does not read: ")
    elif 2 * entries <= files:
        said = f"archive lists {entries} entries for {files} tracked files"
        assert (did.status, did.err) == (1, f"{refused}{said}\n")
    else:
        said = f"r-1.0.0.tar.gz: {entries} entries, digest {sha(first)}"
        assert did == (0, f"::notice::{said}\n", "")


@given(st.binary(max_size=40) | st.binary(max_size=40).map(gzip.compress))
def test_bytes_that_are_no_archive_are_refused(data: bytes) -> None:
    """By name, and never a traceback."""
    with tempfile.TemporaryDirectory() as tmp:
        shipped = Path(tmp, "x.tar.gz")
        shipped.write_bytes(data)
        found = outcome(lambda: source.entries(shipped))
    assert isinstance(found, findings.RefusedError)
    assert str(found).startswith("the archive does not read: ")
