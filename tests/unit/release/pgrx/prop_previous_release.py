"""previous_release.py's one predecessor, on any graph and any listing.

The properties of `test_pgrx_build.py`'s PreviousRelease and
OnePredecessor rows (#1556, #1592), over generated upgrade graphs,
release listings, versions and crate directories
(tests/support/prop_pgrx_releases.py). The first properties test the
helper's pure functions; the last run the command itself, `gh` answered
in this process (tests/support/answering.py, #3656).

The predecessor is no longer GitHub's latest release (#1592): it is the
newest version the extension's upgrade graph upgrades TO, LOWER than the
version under release, that a non-draft release carries tarballs for,
and that release's tag whatever it is named. So:

- V: `predecessor` is the numerically greatest graph target lower than
  the version, among those the listing carries (a release on an older
  line never upgrades from a newer one), whatever order the
  listing and the directory come in, with the first release in listing
  order that carries it; nothing when no target is carried.
- V: the guard refuses exactly when this version is not already
  carried, a predecessor exists, and the upgrade script
  `<name>--<prev>--<version>.sql` is not among the `sql/` directory's
  files; the refusal names `<crate>/sql/` and that script, and the
  predecessor's release.
- V: fetch wants the predecessor's tarball of the cell exactly when the
  guard has a predecessor to check, and names it by the cell.
- V: the extension's name is what `basename DIR | tr - _` prints, for
  any crate directory below the checkout, trailing slashes or not.
- R: any listing text is read without a raise, each row a tab-split
  line of it, and judged.
- V: a `sql/` directory lists its files and nothing else in it, and an
  absent one lists none.
- V: `guard` ends with `gh`'s status where the listing failed, refuses
  exactly the stranded release, and is green on any other.
- V: `fetch` unpacks the predecessor's tarball and prints its version
  exactly where the forge serves it; it is green and silent where there
  is none, ends with `gh`'s status where the listing failed, and refuses
  an archive cut short.
- R: any bytes `gh` prints are a listing or a refusal.
- R: a version with no digit in it is refused by name, in either mode.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import posixpath
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release.pgrx import previous_release as previous
from tests.support import archives
from tests.support.answering import Answer, answering
from tests.support.prop_pgrx_releases import (
    ARCHES,
    EDGES,
    MAJORS,
    VERSION,
    Forge,
    history,
    model,
    rows,
    scripts,
)


def not_dots(segment: str) -> bool:
    """Say whether a path segment is anything but `.` or `..`.

    Returns:
        True for a segment that names an entry.

    """
    return segment not in {".", ".."}


SEGMENT = st.from_regex(r"[A-Za-z0-9_.][A-Za-z0-9_.-]{0,8}", fullmatch=True).filter(
    not_dots
)
CRATE = st.lists(SEGMENT, min_size=1, max_size=3).map("/".join)
# Numerically 1.0.10 is newer; as text it sorts first.
CARRIES_1_0_10 = "demo-1.0.10-pg18-linux-amd64.tar.gz"
CARRIES_1_0_2 = "demo-1.0.2-pg18-linux-amd64.tar.gz"
# An older line: releasing 1.2.3 beside a published 1.3.0.
CARRIES_1_3_0 = "demo-1.3.0-pg18-linux-amd64.tar.gz"
# A listing that lists the newer of two carried targets first, and one
# whose newest carried target is above the version released.
STRING_SORTED: list[tuple[str, str]] = [
    ("v1.0.10", CARRIES_1_0_10),
    ("v1.0.2", CARRIES_1_0_2),
]
NEWER_FIRST: list[tuple[str, str]] = [
    ("v1.3.0", CARRIES_1_3_0),
    ("v1.0.10", CARRIES_1_0_10),
]
TO_1_0_10: list[tuple[str, str]] = [("0.2.0", "1.0.2"), ("1.0.2", "1.0.10")]
TO_1_3_0: list[tuple[str, str]] = [("1.0.2", "1.0.10"), ("1.0.10", "1.3.0")]


# V: the predecessor is the definition's, in any order.
@given(rows("demo"), EDGES, VERSION, st.sampled_from(["listed", "reversed"]))
@example(listing=STRING_SORTED, edges=TO_1_0_10, version="1.2.3", order="listed")
@example(listing=NEWER_FIRST, edges=TO_1_3_0, version="1.2.3", order="listed")
def test_the_greatest_carried_target(
    listing: list[tuple[str, str]],
    edges: list[tuple[str, str]],
    version: str,
    order: str,
) -> None:
    """The newest installable target below `version`, its first carrier."""
    want = model(listing, edges, "demo", version)
    names = scripts("demo", edges)
    graph = previous.graph_of(names[::-1] if order == "reversed" else names, "demo")
    got = previous.predecessor(listing, graph, "demo", version)
    assert want == (None if got is None else (got.version, got.tag))


# V: a stranded installation, and only that, is refused.
@given(st.data(), CRATE, EDGES, VERSION)
def test_refused_exactly_when_stranded(
    data: st.DataObject,
    crate: str,
    edges: list[tuple[str, str]],
    version: str,
) -> None:
    """The model's verdict is the guard's, and the refusal names the path."""
    name = posixpath.basename(crate).replace("-", "_")
    listing = data.draw(rows(name))
    # Whether the tree carries the direct script to `version` itself.
    scripted = data.draw(st.booleans())
    rerun = any(a.startswith(f"{name}-{version}-pg") for _, a in listing)
    prev = model(listing, edges, name, version)
    names = scripts(name, edges)
    if prev is not None and scripted:
        names.append(f"{name}--{prev[0]}--{version}.sql")
    verdict = previous.judge(listing, names, crate, version)
    stranded = not (rerun or prev is None or scripted or (prev[0], version) in edges)
    assert verdict.refused == stranded, verdict.message
    if stranded and prev is not None:
        assert verdict.message == (
            f"no upgrade path {crate}/sql/{name}--{prev[0]}--{version}.sql"
            f" from published {prev[0]} ({prev[1]})"
            " — existing installations would be stranded"
        )


# V: fetch wants the predecessor the guard checks, named by the cell.
@given(st.data(), CRATE, EDGES, VERSION, st.sampled_from(["16", "18"]))
def test_fetch_wants_the_predecessor_s_cell(
    data: st.DataObject,
    crate: str,
    edges: list[tuple[str, str]],
    version: str,
    pg: str,
) -> None:
    """None on a re-run or a first publish; else the model's, by cell."""
    name = posixpath.basename(crate).replace("-", "_")
    listing = data.draw(rows(name))
    rerun = any(a.startswith(f"{name}-{version}-pg") for _, a in listing)
    prev = model(listing, edges, name, version)
    got = previous.wanted(listing, scripts(name, edges), crate, version, (pg, "arm64"))
    if rerun or prev is None:
        assert got is None
    else:
        asset = f"{name}-{prev[0]}-pg{pg}-linux-arm64.tar.gz"
        assert got == (previous.Predecessor(*prev), asset)


# V: the name is `basename DIR | tr - _`.
@given(CRATE, st.integers(0, 2))
def test_basename(crate: str, slashes: int) -> None:
    """Trailing slashes or not, the last segment, dashes as underscores."""
    assert previous.extension_name(crate + "/" * slashes) == posixpath.basename(
        crate
    ).replace("-", "_")


# R: any listing text is read, and judged, without a raise.
@given(st.text(max_size=40), VERSION)
@example("\t\rb\tc\n", "1.0.2")
def test_any_listing_is_read_and_judged(text: str, version: str) -> None:
    """Each row a tab-split line; a verdict, never a raise."""
    listing = previous.parse_listing(text)
    want = [
        (tag, asset)
        for tag, sep, asset in (line.partition("\t") for line in decoded.lines(text))
        if sep
    ]
    assert listing == want
    verdict = previous.judge(
        listing, scripts("crate", [("0.2.0", "1.0.2")]), "crate", version
    )
    assert verdict.message


STATUS = st.sampled_from([0, 0, 0, 1, 4])
# Mostly a version above every other, as the one a release cuts is.
NEXT = st.just("11.0.0") | VERSION
# What a tarball holds is only carried: extraction reads no name.
MEMBERS = {"pkgroot/demo.control": b"x=1"}
ARCHIVE = archives.packed(MEMBERS)


def plant(root: Path, crate: str, names: list[str]) -> None:
    """Lay the crate's `sql/` directory out, a directory beside its files."""
    sql = root / crate / "sql"
    (sql / "nested--1.0.0--9.9.9.sql").mkdir(parents=True)
    for name in names:
        (sql / name).write_text("")


# V: the files, and only the files.
@given(
    st.none()
    | st.dictionaries(SEGMENT.map(str.lower), st.sampled_from(["file", "directory"]))
)
def test_a_directory_lists_its_files(entries: dict[str, str] | None) -> None:
    """A directory in it is no script, and an absent one has none."""
    with tempfile.TemporaryDirectory() as tmp:
        sql = Path(tmp) / "sql"
        if entries is not None:
            sql.mkdir()
        for name, kind in (entries or {}).items():
            if kind == "file":
                (sql / name).write_text("")
            else:
                (sql / name).mkdir()
        listed = previous.scripts_in(sql)
    files = [name for name, kind in (entries or {}).items() if kind == "file"]
    assert sorted(listed) == sorted(files)


# V: the command's status is the verdict, over the tree and the forge.
@given(st.data(), CRATE, NEXT, STATUS)
def test_the_guard_ends_as_it_judges(
    data: st.DataObject,
    crate: str,
    version: str,
    listed: int,
) -> None:
    """Refused where stranded; `gh`'s status where nothing was read."""
    name = posixpath.basename(crate).replace("-", "_")
    edges, listing = data.draw(history(name))
    names = data.draw(st.sampled_from([scripts(name, edges), None]))
    known = edges if names is not None else []
    forge = Forge(listing, listed=listed)
    prev = model(listing, known, name, version)
    rerun = any(asset.startswith(f"{name}-{version}-pg") for _, asset in listing)
    stranded = not (rerun or prev is None or (prev[0], version) in known)
    argv = [f"--repo=acme/{name}", f"--version={version}", f"--crate-dir={crate}"]
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.chdir(tmp),
        answering(forge.answer) as tools,
    ):
        if names is not None:
            plant(Path(tmp), crate, names)
        if stranded and not listed:
            with pytest.raises(findings.RefusedError, match="no upgrade path"):
                previous.main(["guard", *argv])
        else:
            assert previous.main(["guard", *argv]) == listed
    # Green says why, in one notice; a refusal and a failed read say none.
    noted = tools.out.startswith("::notice::")
    assert noted == (not listed and not stranded), tools.out


# V: what is fetched is the predecessor's cell, or nothing, and says so.
@given(
    st.data(),
    CRATE,
    NEXT,
    st.tuples(st.sampled_from(MAJORS), st.sampled_from(ARCHES)),
)
def test_fetch_unpacks_what_the_forge_serves(
    data: st.DataObject,
    crate: str,
    version: str,
    cell: tuple[str, str],
) -> None:
    """The version on stdout, and the tarball unpacked, or neither."""
    name = posixpath.basename(crate).replace("-", "_")
    edges, listing = data.draw(history(name))
    listed, downloaded = data.draw(STATUS), data.draw(STATUS)
    kept = data.draw(st.just(len(ARCHIVE)) | st.integers(0, len(ARCHIVE) - 1))
    forge = Forge(listing, lambda _: downloaded or ARCHIVE[:kept], listed)
    prev = model(listing, edges, name, version)
    rerun = any(asset.startswith(f"{name}-{version}-pg") for _, asset in listing)
    pg, arch = cell
    served = (
        not (listed or downloaded or rerun)
        and prev is not None
        and (prev[1], f"{name}-{prev[0]}-pg{pg}-linux-{arch}.tar.gz") in listing
    )
    argv = [f"--repo=acme/{name}", f"--version={version}", f"--crate-dir={crate}"]
    argv += [f"--pg={pg}", f"--arch={arch}", "--tarball=prev.tar.gz", "--dest=prevroot"]
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.chdir(tmp),
        answering(forge.answer) as tools,
    ):
        plant(Path(tmp), crate, scripts(name, edges))
        if served and kept < len(ARCHIVE):
            with pytest.raises(findings.RefusedError) as refused:
                previous.main(["fetch", *argv])
            assert refused.value.subject == "prev.tar.gz"
        else:
            assert previous.main(["fetch", *argv]) == listed
            held = {
                path.relative_to("prevroot").as_posix(): path.read_bytes()
                for path in Path("prevroot").rglob("*")
                if path.is_file()
            }
            assert held == (MEMBERS if served else {})
    whole = served and kept == len(ARCHIVE)
    assert tools.out == (f"{prev[0]}\n" if whole and prev else "")
    assert tools.err.startswith("::notice::") == (not listed and not served)


# R: no argument ends in another exception than the belt's own refusal.
@given(
    st.sampled_from(["guard", "fetch"]),
    st.text(st.characters(codec="utf-8").filter(lambda c: not c.isdecimal())),
    EDGES,
)
def test_what_is_no_version_is_refused(
    mode: str, version: str, edges: list[tuple[str, str]]
) -> None:
    """No digit, so no part of it is a number: the refusal quotes it."""
    argv = [mode, "--repo=acme/demo", f"--version={version}", "--crate-dir=demo"]
    if mode == "fetch":
        argv += ["--pg=18", "--arch=amd64", "--tarball=t", "--dest=d"]
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.chdir(tmp),
        answering(Forge([]).answer),
    ):
        plant(Path(tmp), "demo", scripts("demo", edges))
        with pytest.raises(findings.RefusedError) as refused:
            previous.main(argv)
    assert str(refused.value) == f"{version!r} is not a version, X.Y.Z"


# R: nor does what gh prints.
@given(st.binary() | st.text().map(str.encode), STATUS)
def test_any_listing_gh_prints_is_read_or_refused(out: bytes, status: int) -> None:
    """A failed read keeps gh's status, whatever it printed."""
    with contextlib.suppress(findings.RefusedError):
        with answering(lambda _: Answer(status, out)):
            ended, listing = previous.listing("acme/demo")
        assert ended == status
        assert not (status and listing)
