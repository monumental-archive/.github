"""source_archive.py, the source-archive build, on any repository name.

The property of `test_source_archive.py`'s fixed rows (#1556), over
generated owners, repository names and versions. `git` is replaced
in-process: `archive` writes one fixed tarball, `ls-files` lists as
many paths as it holds.

- V: the asset is dist/<name>-<VERSION>.tar.gz, archived under the
  prefix <name>-<VERSION>/ from the tag v<VERSION>, where <name> is the
  repository's name after the owner with exactly one leading dot
  stripped: `.github` ships `github`, `..x` ships `.x`, and a name with
  no leading dot ships as it is.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import tarfile
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import tracked
from belt.release import source_archive as source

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


def tarball() -> bytes:
    """Make one small gzip tarball, the same bytes every call.

    Returns:
        Its bytes.

    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=1) as tar:
        for i in range(2):
            info = tarfile.TarInfo(f"p/file{i}")
            info.mtime = 0
            tar.addfile(info, io.BytesIO(b""))
    return buf.getvalue()


ARCHIVE = tarball()


class FakeGit:
    """A stand-in `git`: `ls-files` lists two files, `archive` writes one."""

    def __init__(self) -> None:
        """Start with no `git archive` call seen."""
        self.calls: list[list[str]] = []

    def __call__(self, _what: str, args: list[str], _root: Path | None = None) -> bytes:
        """Answer one run, keeping an `archive` call's arguments.

        Returns:
            What git would print.

        """
        if args[0] == "ls-files":
            return b"a\0b\0"
        self.calls.append(args)
        Path(args[args.index("-o") + 1]).write_bytes(ARCHIVE)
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
    git = FakeGit()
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
