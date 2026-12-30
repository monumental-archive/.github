"""Say what a Rust artifact compiles in, for the licence texts it carries (#3446).

The Rust half of belt/release/notices.py: `rust`, handed to its `fill`,
and `owed`, the part of it the repository's tracked files decide.

What is compiled in is cargo's own answer: `cargo metadata` for the
target, from the lock as it is and with the build's features, walked over
normal dependencies from the packages shipped. The workspace's own crates
are the repository's, under its `LICENSES/`; each other one's files are
carried. One that is not from crates.io has its source in its directory's
name: cargo builds two crates of one name and version into one program
where they are from two sources (cargo 1.97.1). The full texts are
those of every licence the crates declare, and the standard library's
notices are the toolchain's.

A `*-linux-musl` binary links musl in as well, from the toolchain's own
`libc.a`. musl is carried as a package like any other: its notice is the
canon's copy of the one musl's release holds, at the version that library
states, since no file of the toolchain holds it (#3612).

Imported, never run; stdlib only.
"""

import re
import urllib.parse
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    licence_texts,
    rustc,
    tree,
    typed_std,
)
from belt.release import notices

if TYPE_CHECKING:
    from pathlib import Path

# What cargo calls crates.io, whichever protocol it reads it by.
CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"
# musl's own notice, `<version>/COPYRIGHT` each, as its release holds it.
MUSL = tree.MISE / "toolchain-notices" / "musl"
# musl's `__libc_version`: a C string that is a version and nothing else.
VERSION = re.compile(r"(?<![ -~])\d+\.\d+\.\d+(?=\0)")


class Crate(NamedTuple):
    """A crate of cargo's graph: what is read of its manifest, and where it is."""

    id: str
    name: str
    version: str
    manifest: Path
    licence: str
    licence_file: Path | None
    origin: str


class Compiled(NamedTuple):
    """The crates compiled into an artifact: the repository's own, and the rest."""

    ours: list[Crate]
    others: list[Crate]


def origin(source: str | None) -> str:
    """Name where a crate is from, as one path component.

    `source` is cargo's own word for it, None for a path, of which a lock
    holds one for a name and a version.

    Returns:
        Empty for crates.io, `path` for a path, else the source with each
        character a file's name may not hold on every platform escaped.

    """
    if source is None:
        return "path"
    return "" if source == CRATES_IO else urllib.parse.quote_plus(source)


def crate(value: object, where: str) -> Crate:
    """Read one package of cargo's metadata, `where` naming it.

    Returns:
        The crate; a licence it does not name is an expression of none.

    """
    package = decoded.as_object(value, where)

    def text(key: str) -> str:
        return decoded.as_str(package.get(key), f"{where}.{key}")

    def path(key: str) -> Path:
        return decoded.as_path(package.get(key), f"{where}.{key}")

    return Crate(
        text("id"),
        text("name"),
        text("version"),
        path("manifest_path"),
        text("license") if package.get("license") is not None else "",
        None if package.get("license_file") is None else path("license_file"),
        origin(None if package.get("source") is None else text("source")),
    )


def linked(value: object, where: str) -> tuple[str, list[str]]:
    """Read one node of cargo's resolved graph, `where` naming it.

    Returns:
        A crate's id, and the id of each it has as a normal dependency:
        a build script's and a test's are not in what it builds.

    """
    node = decoded.as_object(value, where)
    normal = []
    for i, item in enumerate(decoded.as_array(node.get("deps"), f"{where}.deps")):
        at = f"{where}.deps[{i}]"
        dep = decoded.as_object(item, at)
        kinds = decoded.as_array(dep.get("dep_kinds"), f"{at}.dep_kinds")
        if any(
            decoded.as_object(kind, f"{at}.dep_kinds[{k}]").get("kind") is None
            for k, kind in enumerate(kinds)
        ):
            normal.append(decoded.as_str(dep.get("pkg"), f"{at}.pkg"))
    return decoded.as_str(node.get("id"), f"{where}.id"), normal


def compiled_in(document: dict[str, object], packages: list[str]) -> Compiled:
    """Walk cargo's resolved graph from the packages shipped.

    Metadata that is not the shape cargo prints is the reader's refusal.

    Returns:
        The crates compiled into them, themselves included, split into
        the workspace's own and every other's, in cargo's order.

    Raises:
        findings.RefusedError: the workspace has no package by a name.

    """
    listed = decoded.as_array(document.get("packages"), "packages")
    crates = [crate(p, f"packages[{i}]") for i, p in enumerate(listed)]
    members = decoded.as_array(document.get("workspace_members"), "workspace_members")
    resolve = decoded.as_object(document.get("resolve"), "resolve")
    nodes = decoded.as_array(resolve.get("nodes"), "resolve.nodes")
    graph = dict(linked(n, f"resolve.nodes[{i}]") for i, n in enumerate(nodes))
    ours = {c.name: c.id for c in crates if c.id in members}
    for name in packages:
        if name not in ours:
            raise findings.RefusedError(
                f"the workspace has no package {name}", annotate=True
            )
    waiting = [ours[name] for name in packages]
    reached: set[str] = set()
    while waiting:
        found = waiting.pop()
        if found not in reached:
            reached.add(found)
            waiting += graph[found]
    inside = [c for c in crates if c.id in reached]
    return Compiled(
        [c for c in inside if c.id in members],
        [c for c in inside if c.id not in members],
    )


def stated(library: bytes) -> list[str]:
    """Read the versions a build of musl states.

    The library is read as Latin-1, which gives every byte one character,
    so no byte of an archive is refused.

    Returns:
        Each version that is a whole string of the library, once, in
        order: the compiler's, inside a longer string, is none.

    """
    text = library.decode(
        "latin-1",  # pragma: no mutate -- a codec's name is read in any case
    )
    return sorted({typed_std.required(found) for found in VERSION.finditer(text)})


def musl(library: Path) -> notices.Package:
    """Name the musl that a target links in, by its `libc.a`.

    Returns:
        musl at the version the library states, its source the canon's
        notice for it.

    Raises:
        findings.RefusedError: the toolchain has no such library, it
            states no version or more than one, or the canon holds no
            notice for the one it states.

    """
    if not library.is_file():
        raise findings.RefusedError(
            f"the toolchain ships no {library}, the musl its target links in",
            annotate=True,
        )
    versions = stated(library.read_bytes())
    if len(versions) != 1:
        raise findings.RefusedError(
            f"{library} states {' and '.join(versions) or 'no version'},"
            " where musl states its one version",
            annotate=True,
        )
    (version,) = versions
    if not (MUSL / version / "COPYRIGHT").is_file():
        raise findings.RefusedError(
            f"the canon holds no notice for musl {version}:"
            f" mise/toolchain-notices/musl/{version}/COPYRIGHT",
            annotate=True,
        )
    return notices.Package("musl", version, MUSL / version)


def owed(shipment: notices.Shipment, directory: Path) -> None:
    """Write what the crates compiled into packages of the workspace here owe.

    `cargo metadata` fetches the source of every crate the target needs,
    so a machine that builds for another can answer. The licences are
    every crate's, the repository's own with them; cargo allowed
    `MIT/Apache-2.0` for `OR` once.

    Raises:
        findings.RefusedError: metadata that is not the shape cargo
            prints, by the reader's reason.

    """
    asked = ["--format-version", "1", "--locked", "--filter-platform", shipment.target]
    if shipment.features:
        asked += ["--no-default-features", "--features", shipment.features]
    document = cargo_workspace.metadata(asked)
    try:
        compiled = compiled_in(document, shipment.packages)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"cargo metadata: {err}", annotate=True) from err
    packages = [
        notices.Package(c.name, c.version, c.manifest.parent, c.licence_file, c.origin)
        for c in compiled.others
    ]
    licences = {
        name
        for c in (*compiled.ours, *compiled.others)
        for name in licence_texts.identifiers(c.licence.replace("/", " "))
    }
    notices.owe(packages, licences, directory)


def rust(shipment: notices.Shipment, directory: Path) -> None:
    """Fill the directory for Rust packages of the workspace here.

    The crates' part, and then the toolchain's: the standard library's
    notices, and musl's with MIT's text where the target links musl in. The
    toolchain is the one `rustc` names, and it is the caller's to have here
    the one that built.
    """
    owed(shipment, directory)
    toolchain = rustc.sysroot()
    if shipment.target.endswith("-linux-musl"):
        installed = toolchain / "lib" / "rustlib" / shipment.target / "lib"
        library = installed / "self-contained" / "libc.a"
        notices.owe([musl(library)], {"MIT"}, directory)
    pages = [toolchain / "share" / "doc" / "rust" / "COPYRIGHT-library.html"]
    notices.toolchain(pages, directory)
