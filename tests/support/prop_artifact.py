"""The one generator of a downloaded artifact's tree (#3650).

An artifact is a directory another job wrote, so a property that hands
one to the belt draws every entry of it: `entries(paths)` draws a list,
each at a path `paths` draws and of any kind a tree can hold, and `lay`
writes the list under a directory. What `lay` returns is what the
directory then holds: an entry whose path an earlier one already took,
or whose name the machine's file system does not write, is not laid.

`NAME` draws one name of a path, `PATH` a path of a few.

What the two promise, held here: each entry laid is there, of its own
kind, with its own bytes, and no other entry is but the directories
above them.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hypothesis import given
from hypothesis import strategies as st

from tests.support import machine

type Kind = Literal["file", "sealed", "link", "pipe", "directory", "closed"]


@dataclass(frozen=True)
class Entry:
    """One entry of an artifact.

    A sealed one is a file nobody may read, a closed one a directory nobody
    may list.
    """

    path: str
    kind: Kind
    text: bytes


def nameable(name: str) -> bool:
    """Say whether a directory can hold an entry of this name.

    Returns:
        False for the empty name, `.`, `..` and one with a slash or a NUL.

    """
    return name not in {"", ".", ".."} and not {"/", "\0"} & set(name)


# Few plain names, so that entries share directories; any text; and any
# bytes, since a file's name on Linux need not be UTF-8.
NAME: st.SearchStrategy[str] = st.one_of(
    st.sampled_from(["a", "b.txt", "C-1", "_"]),
    st.text(max_size=8).filter(nameable),
    st.binary(max_size=8).map(os.fsdecode).filter(nameable),
)
PATH: st.SearchStrategy[str] = st.lists(NAME, min_size=1, max_size=4).map("/".join)
# Most are files, so that a tree with nothing else in it comes up.
KIND: st.SearchStrategy[Kind] = st.sampled_from([
    "file",
    "file",
    "file",
    "file",
    "sealed",
    "link",
    "pipe",
    "directory",
    "closed",
])


def entries(
    paths: st.SearchStrategy[str], kinds: st.SearchStrategy[Kind] = KIND
) -> st.SearchStrategy[list[Entry]]:
    """Draw an artifact whose entries are at the paths `paths` draws.

    Returns:
        The strategy.

    """
    return st.lists(st.builds(Entry, paths, kinds, st.binary(max_size=8)), max_size=6)


def write(where: Path, entry: Entry) -> None:
    """Write one entry at a path nothing is at."""
    match entry.kind:
        case "directory":
            where.mkdir()
        case "closed":
            where.mkdir()
            machine.seal(where)
        case "pipe":
            os.mkfifo(where)
        case "link":
            where.symlink_to("/dev/null")
        case "file" | "sealed":
            with where.open("xb") as out:
                out.write(entry.text)
            if entry.kind == "sealed":
                machine.seal(where)


def lay(root: Path, drawn: list[Entry]) -> list[Entry]:
    """Write an artifact's entries under `root`, which exists.

    Returns:
        The entries `root` now holds, in the order drawn.

    """
    laid = []
    for entry in drawn:
        where = root / entry.path
        try:
            where.parent.mkdir(parents=True, exist_ok=True)
            write(where, entry)
        except OSError:
            continue
        laid.append(entry)
    return laid


@dataclass(frozen=True)
class Download:
    """An artifact as a download leaves it: what is at its path, and in it.

    `place` is None where no artifact matched, so nothing is there.
    """

    place: Kind | None
    entries: list[Entry]

    def lay(self, candidates: Path) -> list[Entry]:
        """Write the download at `candidates`, in a directory that exists.

        Returns:
            The entries a directory there now holds.

        """
        if self.place is not None:
            write(candidates, Entry("", self.place, b"x"))
        return lay(candidates, self.entries) if self.place == "directory" else []


def downloads(
    drawn: st.SearchStrategy[list[Entry]],
) -> st.SearchStrategy[Download]:
    """Draw a download of an artifact with the entries `drawn` draws.

    Most are the directory a download makes; the job that wrote the
    artifact decides whether another is.

    Returns:
        The strategy.

    """
    whole = st.builds(Download, st.just("directory"), drawn)
    return whole | whole | st.builds(Download, st.none() | KIND, drawn)


def kind_of(where: Path) -> str:
    """Name the kind of what is at a path, whether or not it can be read.

    Returns:
        The kind.

    """
    if where.is_symlink():
        return "link"
    if where.is_dir():
        return "directory"
    return "pipe" if where.is_fifo() else "file"


@given(entries(PATH))
def test_what_is_laid_is_what_is_there(drawn: list[Entry]) -> None:
    """Every entry laid, of its kind; every other entry a directory."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        laid = {entry.path: entry for entry in lay(root, drawn)}
        for path, entry in laid.items():
            kind = kind_of(root / path)
            unread = {"sealed": "file", "closed": "directory"}
            assert kind == unread.get(entry.kind, entry.kind)
            if entry.kind == "file":
                assert (root / path).read_bytes() == entry.text
        others = [
            p for p in root.rglob("*") if p.relative_to(root).as_posix() not in laid
        ]
        assert {kind_of(p) for p in others} <= {"directory"}
