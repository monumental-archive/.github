"""Say what a Rust artifact compiles in, for the licence texts it carries (#3446).

The Rust half of belt/release/notices.py, `rust`, handed to its `fill`.

What is compiled in is cargo's own answer: `cargo metadata` for the
target, from the lock as it is and with the build's features, walked over
normal dependencies from the packages shipped. The workspace's own crates
are the repository's, under its `LICENSES/`; each other one's files are
carried. The full texts are those of every licence the crates declare,
and the standard library's notices are the toolchain's.

Imported, never run; stdlib only.
"""

import subprocess
from pathlib import Path
from typing import NamedTuple

from belt import cargo_workspace, decoded, findings, licence_texts
from belt.release import notices


class Crate(NamedTuple):
    """A crate of cargo's graph: what is read of its manifest, and where it is."""

    id: str
    name: str
    version: str
    manifest: Path
    licence: str
    licence_file: Path | None


class Compiled(NamedTuple):
    """The crates compiled into an artifact: the repository's own, and the rest."""

    ours: list[Crate]
    others: list[Crate]


def crate(value: object, where: str) -> Crate:
    """Read one package of cargo's metadata, `where` naming it.

    Returns:
        The crate; a licence it does not name is an expression of none.

    """
    package = decoded.as_object(value, where)

    def text(key: str) -> str:
        return decoded.as_str(package.get(key), f"{where}.{key}")

    return Crate(
        text("id"),
        text("name"),
        text("version"),
        Path(text("manifest_path")),
        text("license") if package.get("license") is not None else "",
        None if package.get("license_file") is None else Path(text("license_file")),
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


def rust(shipment: notices.Shipment, directory: Path) -> None:
    """Fill the directory for Rust packages of the workspace here.

    `cargo metadata` fetches the source of every crate the target needs,
    so a runner that built elsewhere can answer. The toolchain is the one
    `rustc` names, and it is the caller's to have here the one that built.
    A `*-linux-musl` binary links musl in, which only COPYRIGHT.html
    names. The licences are every crate's, the repository's own with
    them; cargo allowed `MIT/Apache-2.0` for `OR` once.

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
    notices.carry(
        [
            notices.Package(c.name, c.version, c.manifest.parent, c.licence_file)
            for c in compiled.others
        ],
        directory,
    )
    notices.full_texts(
        {
            name
            for c in (*compiled.ours, *compiled.others)
            for name in licence_texts.identifiers(c.licence.replace("/", " "))
        },
        directory,
    )
    said = subprocess.run(
        ["rustc", "--print", "sysroot"], check=True, stdout=subprocess.PIPE, text=True
    ).stdout
    documents = Path(said.removesuffix("\n")) / "share" / "doc" / "rust"
    pages = ["COPYRIGHT-library.html"]
    if shipment.target.endswith("-linux-musl"):
        pages.append("COPYRIGHT.html")
    notices.toolchain([documents / name for name in pages], directory)
