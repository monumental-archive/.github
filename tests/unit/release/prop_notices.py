"""notices.py, on any package's files and any the repository tracks (#3652).

The properties of `test_notices.py`'s fixed rows, over generated sources,
manifests and tracked files, laid out on disk. The listing is given in
place of git's.

- V: what is carried of a package is every file with a licence's or a
  notice's name, or under a directory of one, and the file its manifest
  names, each at its own path under the package's directory and nowhere
  else; with the files tracked for it at its version where it ships no
  text of its own. One with neither is refused, by name and version, and
  the other versions tracked are said.
- V: the repository's tracked texts are carried whole, or their absence is
  refused.
- V: the full text of each licence named is carried, or each the canon
  holds none for is refused; and the toolchain's notices, or the first it
  lacks.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
import operator
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import tracked
from belt.release import notices
from tests.support.outcome import words
from tests.unit.release import texts

if TYPE_CHECKING:
    from collections.abc import Generator

# How docs/release.md says a licence's or a notice's name starts.
BEGINS = (
    "licence",
    "license",
    "copying",
    "notice",
    "copyright",
    "unlicense",
    "patents",
)
# No two differ in case alone: a Mac's disk would hold them as one.
ELEMENT = st.sampled_from([
    "LICENSE",
    "Licence-MIT",
    "copying.txt",
    "NOTICE",
    "Copyright",
    "UNLICENSE",
    "patents.md",
    "licenses.rs",
    "License.PY",
    "licenses",
    "my-license",
    "docs",
    "src",
    "lib.rs",
    "terms.txt",
])


def standing(paths: list[str]) -> list[str]:
    """Keep the paths that can stand together, none a directory of another.

    Returns:
        Each path once, in order.

    """
    kept: list[str] = []
    for path in paths:
        if not any(
            f"{a}/".startswith(f"{b}/") for k in kept for a, b in [(k, path), (path, k)]
        ):
            kept.append(path)
    return kept


FILES = st.lists(
    st.lists(ELEMENT, min_size=1, max_size=3).map("/".join), max_size=5
).map(standing)
VERSION = st.sampled_from(["0.9.0", "1.0.0", "1.0.1"])
PACKAGE = st.sampled_from(["a", "ab", "host/a", "b"])
ORIGIN = st.sampled_from(["", "", "path", "git%2Bx"])


def directory(name: str, version: str, origin: str) -> str:
    """Name a package's directory.

    Returns:
        The name, its origin last where it has one.

    """
    return "@".join([name, version, *([origin] if origin else [])])


class Source(NamedTuple):
    """A package's files, and the one its manifest names.

    `beside` is a file of the directory above, where a workspace keeps
    the one its members share.
    """

    name: str
    version: str
    origin: str
    files: list[str]
    licence_file: str | None
    beside: str | None


@st.composite
def sources(draw: st.DrawFn) -> Source:
    """Draw a package, its manifest naming a file inside, outside or gone.

    Returns:
        The package.

    """
    files = draw(FILES)
    beside = draw(st.none() | ELEMENT)
    named = [None, "gone.txt", "docs/gone/terms.txt", "../gone.txt", *files]
    if beside:
        named += [f"../{beside}", f"src/../../{beside}"]
    return Source(
        draw(PACKAGE),
        draw(VERSION),
        draw(ORIGIN),
        files,
        draw(st.sampled_from(named)),
        beside,
    )


SOURCES = st.lists(sources(), max_size=3, unique_by=operator.itemgetter(slice(3)))
# What the repository tracks, by package and version.
KEPT = st.lists(
    st.tuples(
        st.builds(directory, PACKAGE, VERSION, ORIGIN),
        st.sampled_from(["COPYING-T", "more/NOTICE-T"]),
    ),
    max_size=4,
    unique=True,
).map(lambda kept: [f"THIRD-PARTY-LICENSES/{name}/{file}" for name, file in kept])


def owed(source: Source) -> tuple[dict[str, str], bool]:
    """Say what is carried of a package, and whether one text is its own.

    Returns:
        Each file's text by its path, a file from beside the package at
        the root; and whether it ships a text of its own.

    """
    carried = {
        file: f"{file}\n"
        for file in source.files
        if any(part.lower().startswith(BEGINS) for part in file.split("/"))
    }
    own = [file for file in carried if file.lower().startswith(BEGINS)]
    named = source.licence_file
    if named and ".." in named:
        named = named.rpartition("/")[2]
        directory = any(file.startswith(f"{named}/") for file in source.files)
        if named == source.beside and not directory:
            carried.setdefault(named, f"{named} beside\n")
    if named in source.files:
        carried[named] = f"{named}\n"
    if named in carried:
        own.append(named)
    return carried, any(not file.lower().endswith((".rs", ".py")) for file in own)


@contextlib.contextmanager
def repository(kept: list[str]) -> Generator[Path]:
    """Stand in a repository that tracks these files, each its own name.

    Yields:
        A directory beside it.

    """

    def tracks(*specs: str) -> list[str]:
        (directory,) = specs
        return [path for path in kept if path.startswith(directory)]

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(texts.unpacked(Path(scratch, "repository"), *kept))
        patched.setattr(tracked, "tracked", tracks)
        yield Path(scratch)


def laid(source: Source, root: Path) -> notices.Package:
    """Unpack a package, and the file beside it.

    Returns:
        The package, as a half names it.

    """
    unpacked = texts.unpacked(root / "package", *source.files)
    if source.beside:
        (root / source.beside).write_text(f"{source.beside} beside\n")
    licence_file = None if source.licence_file is None else Path(source.licence_file)
    return notices.Package(
        source.name, source.version, unpacked, licence_file, source.origin
    )


@given(SOURCES, KEPT)
@example([Source("a", "1.0.0", "", [], "../LICENSE", "LICENSE")], [])
@example([Source("a", "1.0.0", "", ["terms.txt"], "../terms.txt", "terms.txt")], [])
@example([Source("a", "1.0.0", "", ["docs"], "docs", None)], [])
def test_each_package_s_files_are_carried_or_it_is_refused(
    packages: list[Source], kept: list[str]
) -> None:
    """V, and nothing is written outside a package's own directory."""
    want: dict[str, str] = {}
    refused = []
    for source in packages:
        ours = directory(*source[:3])
        carried, own = owed(source)
        at = f"THIRD-PARTY-LICENSES/{ours}/"
        mine = [path for path in kept if path.startswith(at)]
        if not own:
            carried |= {path.removeprefix(at): f"{path}\n" for path in mine}
            if not mine:
                refused.append(ours)
        want |= {f"{ours}/{path}": text for path, text in carried.items()}
    with repository(kept) as beside:
        given_packages = [
            laid(source, beside / f"source{index}")
            for index, source in enumerate(packages)
        ]
        stage = beside / "stage"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            said = words(lambda: notices.carry(given_packages, stage / "out"))
        written = texts.names(stage)
    # Each text a package's own file or directory stands in the place of.
    hidden = [
        source
        for source in packages
        if (named := source.licence_file or "").startswith(("../", "src/../"))
        and named.rpartition("/")[2] == source.beside
        and any(f"{file}/".startswith(f"{source.beside}/") for file in source.files)
    ]
    assert out.getvalue().count("::warning::") == len(hidden)
    assert said == [
        f"{ours} ships no licence file, and this repository tracks none for it"
        f" at THIRD-PARTY-LICENSES/{ours}/"
        for ours in refused
    ]
    for package in given_packages:
        prefix = f"THIRD-PARTY-LICENSES/{package.name}@"
        others = {
            path.removeprefix(prefix).split("/")[0]
            for path in kept
            if path.startswith(prefix)
        }
        assert notices.untracked(package, kept).detail == tuple(
            f"tracked at another version: {other}" for other in sorted(others)
        )
    assert written == {f"out/{path}": text for path, text in want.items()}


@given(st.lists(ELEMENT, max_size=4, unique=True), st.lists(ELEMENT, max_size=2))
def test_the_repository_s_own_texts_are_carried_or_refused(
    tracks: list[str], others: list[str]
) -> None:
    """V: those under `LICENSES/`, and no other file."""
    own = [f"LICENSES/{name}" for name in tracks]
    kept = [*own, *(f"other/{name}" for name in dict.fromkeys(others))]
    with repository(kept) as beside:
        said = words(lambda: notices.own(beside / "stage"))
        written = texts.names(beside / "stage")
    assert written == {path: f"{path}\n" for path in own}
    assert said == (
        []
        if own
        else [
            "no tracked LICENSES/ — an artifact carries its repository's licence texts"
        ]
    )


ID = st.sampled_from(["MIT", "GPL-2.0-only", "0BSD", "Zlib"])


@given(st.lists(ID, unique=True), st.lists(ID | st.text(max_size=5)))
def test_each_full_text_is_carried_or_refused(
    held: list[str], named: list[str]
) -> None:
    """V: every one that is missing is refused, and then none is written."""
    missing = sorted(set(named) - set(held))
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        root = Path(scratch)
        folder = texts.unpacked(
            root / "texts", "README.md", *(f"{h}.txt" for h in held)
        )
        patched.setattr(notices, "TEXTS", folder)
        assert notices.held() == sorted(held)
        said = words(lambda: notices.full_texts(named, root / "out"))
        written = texts.names(root / "out")
    assert said == [
        f"the canon holds no text for {name}: mise/licence-texts/{name}.txt"
        for name in missing
    ]
    carried = () if missing else set(named)
    assert written == {f"_texts/{name}.txt": f"{name}.txt\n" for name in carried}


@given(st.lists(st.booleans(), max_size=4))
def test_a_toolchain_s_notices_are_carried_or_the_first_missing_refused(
    ships: list[bool],
) -> None:
    """V: each file the toolchain ships, up to one it does not."""
    names = [f"NOTICE-{index}" for index in range(len(ships))]
    there = [name for name, is_there in zip(names, ships, strict=True) if is_there]
    first = ships.index(False) if False in ships else len(ships)
    with tempfile.TemporaryDirectory() as scratch:
        root = texts.unpacked(Path(scratch, "toolchain"), *there)
        out = Path(scratch, "out")
        said = words(lambda: notices.toolchain([root / name for name in names], out))
        written = texts.names(out)
    assert written == {f"_toolchain/{name}": f"{name}\n" for name in names[:first]}
    assert said == [
        f"the toolchain ships no {root / name}, its standard library's notices"
        for name in names[first : first + 1]
    ]
