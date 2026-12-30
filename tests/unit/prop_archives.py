"""archives.py's one unpacker, on archives nobody packed.

The properties of `test_archives.py`'s fixed rows (#3651):

- T: files packed under names of their own come out as they went in,
  without a setuid or setgid bit.
- V: whatever members an archive holds, nothing is written outside the
  destination.
- V: an archive with a byte changed or its end lost gives the tree it
  was packed from, or is refused; never another tree.
- R: an archive ends in a tree or in `findings.RefusedError`, its members
  in conflict with each other among them.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import stat
import tarfile
import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import archives, findings
from tests.support.outcome import outcome

KINDS = (
    tarfile.REGTYPE,
    tarfile.DIRTYPE,
    tarfile.SYMTYPE,
    tarfile.LNKTYPE,
    tarfile.FIFOTYPE,
    tarfile.CHRTYPE,
)
# Where a member or a link may point: inside, above, and the directory
# beside the destination by its whole path, which `{}` stands for.
PLACE = st.sampled_from([
    *("a", "a/b", "b", "./a", "a/../b", ".", ""),
    *("..", "../x", "../../x", "a/../../x", "{}/x", "/{}/x"),
]) | st.text(st.characters(exclude_characters="/", max_codepoint=0x2FF), max_size=6)
MODE = st.integers(0, 0o7777)
# What an extended header may say of a member: the names tarfile reads.
EXTENDED = st.dictionaries(
    st.sampled_from([
        *("path", "linkpath", "size", "mtime", "uid", "uname"),
        *("GNU.sparse.map", "GNU.sparse.size", "GNU.sparse.major"),
    ]),
    st.sampled_from(["", "0", "1", "-1", "1e400", "nan", "x,y", "../x", "a\0b"])
    | st.text(max_size=4),
    max_size=2,
)


class Member(NamedTuple):
    """One member to pack."""

    kind: bytes
    name: str
    link: str
    mode: int
    payload: bytes
    extended: dict[str, str]


MEMBER = st.builds(
    Member, st.sampled_from(KINDS), PLACE, PLACE, MODE, st.binary(max_size=8), EXTENDED
)
FILES = st.dictionaries(
    st.from_regex(r"[a-c]{1,2}/[a-z]{1,4}", fullmatch=True),
    st.tuples(MODE, st.binary(max_size=20)),
    max_size=4,
)


def packed(members: list[Member], beside: str = "") -> bytes:
    """Pack members into a gzipped tar archive.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for member in members:
            info = tarfile.TarInfo(member.name.replace("{}", beside))
            info.type, info.mode = member.kind, member.mode
            info.linkname = member.link.replace("{}", beside)
            info.pax_headers = {
                name: value.replace("{}", beside)
                for name, value in member.extended.items()
            }
            info.size = len(member.payload)
            tar.addfile(info, io.BytesIO(member.payload))
    return buffer.getvalue()


def files(held: dict[str, tuple[int, bytes]]) -> bytes:
    """Pack plain files.

    Returns:
        The archive's bytes.

    """
    return packed([
        Member(tarfile.REGTYPE, name, "", mode, payload, {})
        for name, (mode, payload) in held.items()
    ])


def tree(root: Path) -> dict[str, bytes]:
    """Read every file under a directory, its owner let to read each.

    Returns:
        Each file's bytes, by its path.

    """
    found = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            path.chmod(0o600)
            found[str(path.relative_to(root))] = path.read_bytes()
    return found


# T: what was packed is what comes out.
@given(FILES, st.sampled_from(["path", "bytes"]))
def test_files_come_out_as_packed(
    held: dict[str, tuple[int, bytes]], given_as: str
) -> None:
    """Each file, from a path or from its bytes, its special bits dropped."""
    archive = files(held)
    with tempfile.TemporaryDirectory() as tmp:
        into, source = Path(tmp) / "into", Path(tmp) / "a.tar.gz"
        source.write_bytes(archive)
        archives.extract(source if given_as == "path" else archive, into)
        for path in into.rglob("*"):
            assert not path.stat().st_mode & (stat.S_ISUID | stat.S_ISGID)
        assert tree(into) == {name: payload for name, (_, payload) in held.items()}


# V and R: any members at all.
@given(st.lists(MEMBER, max_size=4))
@example([
    Member(tarfile.SYMTYPE, "a", "../x", 0o777, b"", {}),
    Member(tarfile.REGTYPE, "a/b", "", 0o644, b"out", {}),
])
# An unassigned code point, which APFS holds in no name.
@example([Member(tarfile.REGTYPE, "\u0378", "", 0o644, b"", {})])
# tarfile copies a directory it cannot link to, its mode with it.
@example([
    Member(tarfile.DIRTYPE, "a", "", 0o555, b"", {}),
    Member(tarfile.LNKTYPE, "b", "a", 0o644, b"", {}),
    Member(tarfile.REGTYPE, "b/c", "", 0o644, b"", {}),
])
def test_nothing_is_written_outside(members: list[Member]) -> None:
    """The directory beside the destination is as it was, however it ends."""
    with tempfile.TemporaryDirectory() as tmp:
        deep = Path(tmp) / "one" / "two"
        into, beside = deep / "into", deep / "beside"
        beside.mkdir(parents=True)
        (beside / "x").write_bytes(b"kept")
        archive = packed(members, str(beside))
        outcome(lambda: archives.extract(archive, into))
        around = {p for p in Path(tmp).rglob("*") if not p.is_relative_to(into)}
        assert around == {deep.parent, deep, beside, beside / "x"}
        assert (beside / "x").read_bytes() == b"kept"


# V: damage is seen.
@given(FILES, st.integers(0), st.none() | st.integers(0, 255))
def test_a_damaged_archive_never_gives_another_tree(
    held: dict[str, tuple[int, bytes]], place: int, value: int | None
) -> None:
    """The tree it was packed from, or a refusal naming the archive."""
    whole = bytearray(files(held))
    at = place % len(whole)
    if value is None:
        del whole[at:]
    else:
        whole[at] = value
    with tempfile.TemporaryDirectory() as tmp:
        into, source = Path(tmp) / "into", Path(tmp) / "a.tar.gz"
        source.write_bytes(whole)
        got = outcome(lambda: archives.extract(source, into))
        if isinstance(got, findings.RefusedError):
            assert got.subject == str(source)
            return
        assert tree(into) == {name: payload for name, (_, payload) in held.items()}
