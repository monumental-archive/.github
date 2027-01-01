"""What cargo says of a workspace, drawn: its packages, its graph and its builds.

One generator for every property whose code reads cargo's account of a
workspace (#3688): `WORKSPACES`. A row asks the drawn `Workspace` what is
true of it (`members`, `defaults`, a package's `majors`, `reached`, `built`)
and hands the code its `document()`, which `cargo metadata` prints, or its
`tree()`, which `cargo tree` does, so what a row expects is never read back
out of either.

What is drawn is what cargo can print. A package is a member, or another
party's from a registry. Two may share a name, never a name and a version,
and never both as members: cargo refuses such a workspace.
One member may be at the workspace's root. Each package declares features, a
`rust-version` or none, where it publishes, a licence expression, a licence
file, both or neither, and the cargo-fuzz marker or not. It has targets, and
edges to any packages, cycles among them, of cargo's three kinds, for every
platform or for one. An edge may be off: an optional dependency that a
feature names weakly and nothing turns on, which cargo locks, and so prints
in the graph of its metadata, and does not build (#3974).

Of the other fields cargo prints, one module of the belt reads a target's
`doctest`, and one the keys `[workspace.package]` can give; a row of theirs
adds them. A row that needs a document cargo would not print changes one.

What the generator promises, held here: the belt's one reader of the
document accepts each, unchanged, and no id in it is dangling.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import subprocess
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from unittest import mock

from hypothesis import given
from hypothesis import strategies as st

from belt import cargo_workspace

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROOT = "/ws"
REGISTRY = "/home/me/.cargo/registry/src/index"
NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
VERSION = st.from_regex(
    r"(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)\.[0-9](-rc\.[1-9])?", fullmatch=True
)
# What cargo takes as a `rust-version`: two parts or three.
RUST_VERSION = st.tuples(st.integers(1, 2), st.integers(56, 110)).map(
    "{0[0]}.{0[1]}".format
) | st.tuples(st.integers(1, 2), st.integers(56, 110), st.integers(0, 3)).map(
    "{0[0]}.{0[1]}.{0[2]}".format
)
MAJOR = st.integers(13, 19)
# Features that select no Postgres major, some of them nearly one.
OTHER_FEATURES = ("cshim", "pg", "pg_test", "pgx", "serde")
CRATES_IO = "crates-io"
PUBLISH = st.sampled_from([None, (), (CRATES_IO,), ("ours",), ("ours", CRATES_IO)])
# cargo's kinds of a dependency edge; None is a normal one.
KINDS: st.SearchStrategy[str | None] = st.sampled_from([None, "build", "dev"])
PLATFORMS = st.sampled_from([None, "cfg(windows)", "aarch64-apple-darwin"])
# What `cargo tree` is asked for: a triple, or every one.
TREE_TARGETS = st.sampled_from([
    "all",
    "aarch64-apple-darwin",
    "x86_64-pc-windows-msvc",
    "x86_64-unknown-linux-gnu",
])
# The word `cargo tree -e` takes for each kind, in the order it prints them.
TREE_EDGES: dict[str, str | None] = {"normal": None, "build": "build", "dev": "dev"}
# The kinds of one target, as cargo lists them: a library's may be several.
TARGET_KINDS: st.SearchStrategy[tuple[str, ...]] = st.sampled_from([
    ("bench",),
    ("bin",),
    ("custom-build",),
    ("example",),
    ("dylib",),
    ("lib",),
    ("proc-macro",),
    ("test",),
    ("cdylib", "rlib"),
    ("staticlib",),
])
LICENSES = st.sampled_from([None, "0BSD", "MIT OR Apache-2.0", "Apache-2.0 AND MIT"])
LICENSE_FILES = st.sampled_from([None, "LICENSE", "../LICENSE"])


@dataclass(frozen=True)
class Edge:
    """One package's dependency on another, by the id it resolved to."""

    to: str
    kinds: tuple[str | None, ...]
    # The platform it is for, as its manifest spells it; None for every one.
    target: str | None
    # Locked, and turned on by no feature.
    off: bool

    def followed(self, edges: str, target: str) -> bool:
        """Say whether `cargo tree -e <edges> --target <target>` follows it.

        Returns:
            True where it is on, of one of the kinds and for the target.

        """
        there = self.target in {None, target} or (
            self.target == "cfg(windows)" and "windows" in target
        )
        kinds = {TREE_EDGES[word] for word in edges.split(",")}
        return (
            not self.off
            and (there or target == "all")
            and bool(kinds & set(self.kinds))
        )


@dataclass(frozen=True)
class Package:
    """One package, a workspace member or another party's."""

    name: str
    version: str
    # The workspace's own; else a registry's.
    member: bool
    # The crate's directory, from the workspace's root or the registry's.
    directory: str
    rust_version: str | None
    # cargo's `publish`: None where the manifest has no such key, which is
    # any registry; empty for none.
    publish: tuple[str, ...] | None
    features: tuple[str, ...]
    # The features its `default` names; None where it has no `default`.
    default: tuple[str, ...] | None
    # Whether it depends on pgrx, which no package here is.
    pgrx: bool
    # `[package.metadata] cargo-fuzz = true`.
    harness: bool
    # The two keys that say a licence, None where one is not declared.
    license: str | None
    license_file: str | None
    # Each target's name and kinds.
    targets: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def spec(self) -> str:
        """The package as cargo's `-p` names it."""
        return f"{self.name}@{self.version}"

    @property
    def id(self) -> str:
        """Cargo's package id."""
        if self.member:
            return f"path+file://{self.manifest_directory}#{self.spec}"
        return f"registry+https://github.com/rust-lang/crates.io-index#{self.spec}"

    @property
    def manifest_directory(self) -> str:
        """Where its Cargo.toml is."""
        above = ROOT if self.member else REGISTRY
        return above if self.directory == "." else f"{above}/{self.directory}"

    @property
    def line(self) -> str:
        """The package as `cargo tree` prints it: a registry's with no source."""
        macro = any("proc-macro" in kinds for _, kinds in self.targets)
        source = f" ({self.manifest_directory})" if self.member else ""
        return f"{self.name} v{self.version}{' (proc-macro)' * macro}{source}"

    @property
    def majors(self) -> list[int]:
        """The Postgres majors a pgrx extension declares, ascending."""
        named = [f.removeprefix("pg") for f in self.features if f[:2] == "pg"]
        return sorted(int(n) for n in named if n.isdecimal()) if self.pgrx else []

    def document(self, dependencies: list[str]) -> dict[str, object]:
        """Write the package as cargo prints it.

        Returns:
            One entry of `packages`.

        """
        features: dict[str, object] = {name: [] for name in self.features}
        if self.default is not None:
            features["default"] = list(self.default)
        names = [*dependencies, *(["pgrx"] if self.pgrx else [])]
        return {
            "name": self.name,
            "version": self.version,
            "id": self.id,
            "manifest_path": f"{self.manifest_directory}/Cargo.toml",
            "rust_version": self.rust_version,
            "publish": None if self.publish is None else list(self.publish),
            "features": features,
            "dependencies": [{"name": name} for name in names],
            "metadata": {"cargo-fuzz": True} if self.harness else None,
            "license": self.license,
            "license_file": self.license_file,
            "targets": [
                {"name": name, "kind": list(kinds)} for name, kinds in self.targets
            ],
        }


@dataclass(frozen=True)
class Workspace:
    """A workspace: its packages in cargo's order, and the edges out of each."""

    packages: tuple[Package, ...]
    # By the package's id.
    edges: dict[str, tuple[Edge, ...]]
    # The members a command that names none builds, in cargo's order.
    defaults: tuple[Package, ...]

    @property
    def members(self) -> list[Package]:
        """The workspace's own packages, in cargo's order."""
        return [package for package in self.packages if package.member]

    def grown(self, start: set[str], follows: Callable[[Edge], bool]) -> set[str]:
        """Grow a set of packages by the edges followed until it stops.

        Returns:
            The ids, those of the start among them.

        """
        found = {*start}
        for _ in self.packages:
            found |= {
                edge.to
                for package in found
                for edge in self.edges[package]
                if follows(edge)
            }
        return found

    def reached(self, start: Package, *kinds: str | None) -> set[str]:
        """Name what a package reaches in the locked graph by edges of these kinds.

        Returns:
            The ids, the package's own left out.

        """
        found = self.grown({start.id}, lambda edge: bool({*kinds} & {*edge.kinds}))
        return found - {start.id}

    def built(self, starts: Sequence[Package], edges: str, target: str) -> set[str]:
        """Name what cargo builds for these packages, asked as `tree` is.

        Returns:
            The ids, the packages' own among them.

        """
        ids = {package.id for package in starts}
        return self.grown(ids, lambda edge: edge.followed(edges, target))

    def tree(self, starts: Sequence[Package], edges: str, target: str) -> str:
        """Write what `cargo tree --prefix none --format {p}` prints for packages.

        `edges` and `target` are its `-e` and `--target`. Each package's tree
        is printed depth first, a blank line between two, and a crate whose
        dependencies are printed above is marked and printed without them
        (cargo 1.100.1).

        Returns:
            The text.

        """
        held = {package.id: package for package in self.packages}
        above: set[str] = set()

        def under(package: Package) -> list[str]:
            on = [
                held[edge.to]
                for word in TREE_EDGES
                if word in edges.split(",")
                for edge in self.edges[package.id]
                if edge.followed(word, target)
            ]
            if package.id in above:
                return [f"{package.line}{' (*)' if on else ''}"]
            above.add(package.id)
            return [package.line, *(line for each in on for line in under(each))]

        trees = ["".join(f"{line}\n" for line in under(each)) for each in starts]
        return "\n".join(trees)

    def document(self) -> dict[str, object]:
        """Write the workspace as `cargo metadata` prints it, its graph resolved.

        Returns:
            The document.

        """
        names = {package.id: package.name for package in self.packages}
        return {
            "packages": [
                package.document([names[e.to] for e in self.edges[package.id]])
                for package in self.packages
            ],
            "workspace_members": [package.id for package in self.members],
            "workspace_default_members": [package.id for package in self.defaults],
            "workspace_root": ROOT,
            "target_directory": f"{ROOT}/target",
            "resolve": {
                "nodes": [
                    {
                        "id": package.id,
                        "deps": [
                            {
                                "name": names[edge.to],
                                "pkg": edge.to,
                                "dep_kinds": [
                                    {"kind": kind, "target": edge.target}
                                    for kind in edge.kinds
                                ],
                            }
                            for edge in self.edges[package.id]
                        ],
                    }
                    for package in self.packages
                ]
            },
        }


def draw_package(draw: st.DrawFn) -> Package:
    """Draw one package.

    Returns:
        The package.

    """
    majors = draw(st.lists(MAJOR.map("pg{}".format), unique=True, max_size=3))
    others = draw(st.lists(st.sampled_from(OTHER_FEATURES), unique=True, max_size=2))
    features = draw(st.permutations([*majors, *others]))
    named = (
        st.lists(st.sampled_from(features), unique=True) if features else st.just([])
    )
    name, version = draw(NAME), draw(VERSION)
    return Package(
        name=name,
        version=version,
        member=draw(st.booleans()),
        directory=f"{name}-{version}",
        rust_version=draw(st.none() | RUST_VERSION),
        publish=draw(PUBLISH),
        features=tuple(features),
        default=draw(st.none() | named.map(tuple)),
        pgrx=draw(st.booleans()),
        harness=draw(st.booleans()),
        license=draw(LICENSES),
        license_file=draw(LICENSE_FILES),
        targets=tuple(draw(st.lists(st.tuples(NAME, TARGET_KINDS), max_size=2))),
    )


def draw_workspace(draw: st.DrawFn) -> Workspace:
    """Draw packages, and the edges between them.

    Returns:
        The workspace; with no package, and with no member, among them.

    """
    drawn = st.lists(
        st.composite(draw_package)(), max_size=5, unique_by=lambda package: package.spec
    )
    packages = draw(drawn)
    ours: set[str] = set()
    for at, package in enumerate(packages):
        packages[at] = replace(
            package, member=package.name not in ours and package.member
        )
        if packages[at].member:
            ours.add(package.name)
    members = [at for at, package in enumerate(packages) if package.member]
    if draw(st.booleans()) and members:
        at = draw(st.sampled_from(members))
        packages[at] = replace(packages[at], directory=".")
    edges: dict[str, tuple[Edge, ...]] = {}
    for package in packages:
        on = draw(st.lists(st.sampled_from(packages), unique=True, max_size=3))
        kinds = st.lists(KINDS, min_size=1, max_size=3, unique=True).map(tuple)
        edges[package.id] = tuple(
            Edge(to.id, draw(kinds), draw(PLATFORMS), draw(st.booleans())) for to in on
        )
    defaults = tuple(p for p in packages if p.member and draw(st.booleans()))
    return Workspace(tuple(packages), edges, defaults)


WORKSPACES = st.composite(draw_workspace)()


@given(WORKSPACES)
def test_the_reader_accepts_every_document(workspace: Workspace) -> None:
    """Cargo printing it is a workspace read, the document as it was drawn."""
    printed = json.dumps(workspace.document()).encode()

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, 0, printed)

    with mock.patch.object(subprocess, "run", run):
        read = cargo_workspace.workspace(cargo="cargo")
    assert read == workspace.document()


@given(WORKSPACES)
def test_a_document_names_only_what_it_holds(workspace: Workspace) -> None:
    """Every member and every edge is a package drawn, and no two share an id."""
    ids = [package.id for package in workspace.packages]
    held = set(ids)
    assert len(ids) == len(held)
    members = {package.id for package in workspace.members}
    assert members <= held
    assert len({package.name for package in workspace.members}) == len(members)
    assert {package.id for package in workspace.defaults} <= members
    assert set(workspace.edges) == held
    assert {edge.to for edges in workspace.edges.values() for edge in edges} <= held
