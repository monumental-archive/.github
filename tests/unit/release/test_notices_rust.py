"""Tests for belt/release/notices_rust.py: what a Rust artifact compiles in.

The rows plant cargo's answer and the toolchain: a stub `cargo` prints
the row's graph and logs its arguments, and a stub `rustc` names the
planted sysroot. What is carried of each crate, and refused, is
test_notices.py's.

THE LIBRARIES ARE REAL (#3612). tests/testdata/release's
`musl-1.2.5-<arch>-libc.a` are the part that states the version of each
`self-contained/libc.a` rustc 1.100.1 ships: the archive's first 8 bytes,
then its one member `version.lo`, header and all, recorded by run
52392049574 of this repository on ubuntu-26.04. A library that states
something else is one of them with that string edited.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, decoded, findings, tree
from belt.release import notices, notices_rust
from tests.unit.release import texts

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release"
TARGET = "x86_64-unknown-linux-musl"
ARCHES = ["x86_64", "aarch64"]
SHIPMENT = notices.Shipment(["tool"], TARGET)
# The status a stand-in rustc fails with.
TOOL_FAILED = 3
CARGO_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
cat "${STUB_METADATA}"
"""
RUSTC_STUB = """#!/usr/bin/env bash
[[ $* == "--print sysroot" ]] || exit 2
echo "${STUB_SYSROOT}"
"""
NORMAL, BUILD, DEV = None, "build", "dev"


def recorded(arch: str) -> bytes:
    """Read the part recorded of one target's `libc.a`.

    Returns:
        Its bytes.

    """
    return (TESTDATA / f"musl-1.2.5-{arch}-libc.a").read_bytes()


def libc(sysroot: Path, arch: str) -> Path:
    """Name one musl target's `libc.a` in a toolchain.

    Returns:
        Its path.

    """
    installed = sysroot / "lib" / "rustlib" / f"{arch}-unknown-linux-musl" / "lib"
    return installed / "self-contained" / "libc.a"


class Graph:
    """A graph as cargo's metadata lists it, its crates' sources unpacked."""

    def __init__(self, root: Path) -> None:
        """Start with no crate, their sources under `root`."""
        self.root = root
        self.packages: list[dict[str, object]] = []
        self.nodes: list[dict[str, object]] = []
        self.members: list[str] = []

    def add(
        self,
        name: str,
        *files: str,
        licence: str | None = "MIT",
        licence_file: str | None = None,
        member: bool = False,
        deps: dict[str, list[str | None]] | None = None,
    ) -> Graph:
        """Add a crate at 1.0.0, and each dependency by its kinds.

        Returns:
            This graph.

        """
        source = texts.unpacked(self.root / name, "Cargo.toml", *files)
        self.packages.append({
            "id": f"{name}-id",
            "name": name,
            "version": "1.0.0",
            "manifest_path": str(source / "Cargo.toml"),
            "license": licence,
            "license_file": licence_file,
            "source": None if member else notices_rust.CRATES_IO,
        })
        self.nodes.append({
            "id": f"{name}-id",
            "deps": [
                {
                    "pkg": f"{on}-id",
                    "dep_kinds": [{"kind": kind, "target": None} for kind in kinds],
                }
                for on, kinds in (deps or {}).items()
            ],
        })
        if member:
            self.members.append(f"{name}-id")
        return self

    def document(self) -> dict[str, object]:
        """Spell the document cargo prints.

        Returns:
            The metadata.

        """
        return {
            "packages": self.packages,
            "workspace_members": self.members,
            "resolve": {"nodes": self.nodes},
        }


@pytest.fixture
def graph(tmp_path: Path) -> Graph:
    """Give a row a tool of the workspace's, which links one crate in.

    Returns:
        The graph, `tool` on `library` and `library` on nothing.

    """
    return (
        Graph(tmp_path / "sources")
        .add("tool", licence="0BSD", member=True, deps={"library": [NORMAL]})
        .add("library", "LICENSE")
    )


@pytest.fixture
def cargo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    store: standins.Store,
) -> Callable[[Graph], Path]:
    """Put a cargo and a toolchain on PATH, in a repository with its texts.

    Returns:
        A function that has cargo answer with a graph, and gives the
        toolchain's root.

    """

    def answers(graph: Graph) -> Path:
        repo = texts.unpacked(tmp_path / "repo", "LICENSES/0BSD.txt")
        track(repo)
        monkeypatch.chdir(repo)
        store.toolchain(tmp_path / "bin" / "cargo", CARGO_STUB)
        store.toolchain(tmp_path / "bin" / "rustc", RUSTC_STUB)
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps(graph.document()))
        sysroot = texts.unpacked(
            tmp_path / "toolchain",
            "share/doc/rust/COPYRIGHT-library.html",
            "share/doc/rust/COPYRIGHT.html",
        )
        for arch in ARCHES:
            library = libc(sysroot, arch)
            library.parent.mkdir(parents=True)
            library.write_bytes(recorded(arch))
        path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
        monkeypatch.setenv("PATH", path)
        monkeypatch.setenv("STUB_LOG", str(tmp_path / "log"))
        monkeypatch.setenv("STUB_METADATA", str(metadata))
        monkeypatch.setenv("STUB_SYSROOT", str(sysroot))
        return sysroot

    return answers


def test_a_rust_artifact_carries_what_is_compiled_into_it(
    cargo: Callable[[Graph], Path],
    tmp_path: Path,
) -> None:
    """Every crate reached by normal dependencies, once, and no other.

    A crate a build script or a test alone needs is not in the binary,
    nor is a crate of the workspace that is not shipped. The
    repository's own crates are under `LICENSES/`; the full texts are
    every crate's.
    """
    graph = (
        Graph(tmp_path / "sources")
        .add(
            "tool",
            licence="0BSD",
            member=True,
            deps={
                "core": [NORMAL],
                "left": [NORMAL],
                "right": [DEV, NORMAL],
                "script": [BUILD],
                "harness": [DEV],
            },
        )
        .add("core", licence=None, member=True, deps={"plain": [NORMAL]})
        .add("plain", "LICENSE", licence="ISC")
        .add("other", member=True, deps={"unshipped": [NORMAL]})
        .add("left", "LICENSE-MIT", "license-apache", licence="MIT/Apache-2.0")
        .add("right", "NOTICE.txt", licence="(Zlib)", deps={"deep": [NORMAL]})
        .add(
            "deep",
            "terms.txt",
            licence="Apache-2.0 WITH LLVM-exception",
            licence_file="terms.txt",
            deps={"left": [NORMAL]},
        )
        .add("script")
        .add("harness")
        .add("unshipped")
    )
    cargo(graph)
    stage = tmp_path / "stage"
    notices.fill(
        notices_rust.rust, SHIPMENT._replace(target="aarch64-apple-darwin"), stage
    )
    carried = texts.names(stage / "THIRD-PARTY-LICENSES")
    full = {name for name in carried if name.startswith("_texts/")}
    assert full == {
        f"_texts/{name}.txt"
        for name in ("0BSD", "MIT", "Apache-2.0", "Zlib", "LLVM-exception", "ISC")
    }
    assert {name: text for name, text in carried.items() if name not in full} == {
        "plain@1.0.0/LICENSE": "LICENSE\n",
        "left@1.0.0/LICENSE-MIT": "LICENSE-MIT\n",
        "left@1.0.0/license-apache": "license-apache\n",
        "right@1.0.0/NOTICE.txt": "NOTICE.txt\n",
        "deep@1.0.0/terms.txt": "terms.txt\n",
        "_toolchain/COPYRIGHT-library.html": "share/doc/rust/COPYRIGHT-library.html\n",
    }


def test_two_crates_of_one_name_and_version_each_keep_their_directory(
    cargo: Callable[[Graph], Path], tmp_path: Path
) -> None:
    """Cargo 1.97.1 builds both into one program, from crates.io and from git."""
    graph = Graph(tmp_path / "sources")
    graph.add("tool", member=True, deps={"twin": [None], "other": [None]})
    graph.add("twin", "LICENSE").add("other", "NOTICE", "COPYING")
    graph.packages[-1] |= {"name": "twin", "source": "git+https://example.com/t#0a"}
    cargo(graph)
    out = tmp_path / "out"
    notices_rust.rust(notices.Shipment(["tool"], "x86_64-unknown-linux-gnu"), out)
    carried = {path for path in texts.held(out) if path.startswith("twin@")}
    git = "twin@1.0.0@git%2Bhttps%3A%2F%2Fexample.com%2Ft%230a"
    assert carried == {"twin@1.0.0/LICENSE", f"{git}/COPYING", f"{git}/NOTICE"}


@pytest.mark.parametrize("arch", ARCHES)
def test_a_musl_target_carries_musls_own_notice(
    cargo: Callable[[Graph], Path], tmp_path: Path, arch: str
) -> None:
    """The canon's file for the version linked, and MIT's text with it.

    The toolchain's `COPYRIGHT.html` names musl and does not hold its
    notice, so it is not carried.
    """
    cargo(Graph(tmp_path / "sources").add("tool", licence="0BSD", member=True))
    out = tmp_path / "out"
    notices_rust.rust(notices.Shipment(["tool"], f"{arch}-unknown-linux-musl"), out)
    own = tree.MISE / "toolchain-notices" / "musl" / "1.2.5" / "COPYRIGHT"
    page = "COPYRIGHT-library.html"
    assert {path: text for path, (text, _) in texts.held(out).items()} == {
        "musl@1.2.5/COPYRIGHT": own.read_bytes(),
        f"_toolchain/{page}": f"share/doc/rust/{page}\n".encode(),
        "_texts/0BSD.txt": (notices.TEXTS / "0BSD.txt").read_bytes(),
        "_texts/MIT.txt": (notices.TEXTS / "MIT.txt").read_bytes(),
    }


@pytest.mark.parametrize(
    "target",
    [
        "x86_64-apple-darwin",
        "x86_64-unknown-linux-gnu",
        "x86_64-pc-windows-msvc",
        "wasm32-unknown-unknown",
    ],
)
def test_a_target_that_links_no_musl_carries_none(
    cargo: Callable[[Graph], Path], tmp_path: Path, target: str
) -> None:
    """Neither its notice nor its licence."""
    cargo(Graph(tmp_path / "sources").add("tool", licence="0BSD", member=True))
    out = tmp_path / "out"
    notices_rust.rust(notices.Shipment(["tool"], target), out)
    assert sorted(texts.held(out)) == [
        "_texts/0BSD.txt",
        "_toolchain/COPYRIGHT-library.html",
    ]


@pytest.mark.parametrize("arch", ARCHES)
def test_the_version_is_the_one_the_library_states(arch: str) -> None:
    """Never the compiler's, which each names in a longer string."""
    library = recorded(arch)
    assert b"GCC: (GNU) 9.4.0\0" in library
    assert notices_rust.stated(library) == ["1.2.5"]
    assert notices_rust.stated(library * 2) == ["1.2.5"]


@pytest.mark.parametrize("arch", ARCHES)
@pytest.mark.parametrize(
    ("states", "said"),
    [
        ([], "no version"),
        (["1.2.5-git-3-g5ed5d1a"], "no version"),
        (["1.2.6", "1.2.5"], "1.2.5 and 1.2.6"),
    ],
)
def test_a_library_that_does_not_state_one_version_is_refused(
    tmp_path: Path, arch: str, states: list[str], said: str
) -> None:
    """By its path and what it states, never by a guess at which."""
    strings = b"".join(f"{version}\0".encode() for version in states)
    library = tmp_path / "libc.a"
    library.write_bytes(recorded(arch).replace(b"1.2.5\0", strings))
    with pytest.raises(findings.RefusedError) as refused:
        notices_rust.musl(library)
    assert (str(refused.value), refused.value.annotate) == (
        f"{library} states {said}, where musl states its one version",
        True,
    )


def test_a_musl_the_canon_holds_no_notice_for_refuses_the_release(
    cargo: Callable[[Graph], Path], graph: Graph, tmp_path: Path
) -> None:
    """By musl, the version and the file to add."""
    library = libc(cargo(graph), "x86_64")
    library.write_bytes(library.read_bytes().replace(b"1.2.5\0", b"9.9.9\0"))
    add = "mise/toolchain-notices/musl/9.9.9/COPYRIGHT"
    with pytest.raises(findings.RefusedError) as refused:
        notices_rust.rust(SHIPMENT, tmp_path / "out")
    assert (str(refused.value), refused.value.annotate) == (
        f"the canon holds no notice for musl 9.9.9: {add}",
        True,
    )


def test_what_the_crates_owe_asks_nothing_of_the_toolchain(
    cargo: Callable[[Graph], Path], graph: Graph, tmp_path: Path, store: standins.Store
) -> None:
    """The stage less the toolchain's part, for a target it holds nothing of."""
    cargo(graph)
    store.toolchain(tmp_path / "bin" / "rustc", "#!/usr/bin/env bash\nexit 3\n")
    notices_rust.owed(SHIPMENT, tmp_path / "out")
    assert texts.names(tmp_path / "out") == {
        "library@1.0.0/LICENSE": "LICENSE\n",
        "_texts/0BSD.txt": (notices.TEXTS / "0BSD.txt").read_text(),
        "_texts/MIT.txt": (notices.TEXTS / "MIT.txt").read_text(),
    }


def test_a_toolchain_that_lacks_its_musl_refuses_the_release(
    cargo: Callable[[Graph], Path], graph: Graph, tmp_path: Path
) -> None:
    """By the path of the library the target links in."""
    gone = libc(cargo(graph), "x86_64")
    gone.unlink()
    with pytest.raises(findings.RefusedError) as refused:
        notices_rust.rust(SHIPMENT, tmp_path / "out")
    assert (str(refused.value), refused.value.annotate) == (
        f"the toolchain ships no {gone}, the musl its target links in",
        True,
    )


@pytest.mark.parametrize(
    ("features", "asked"),
    [("", ""), ("pg18", " --no-default-features --features pg18")],
)
def test_cargo_is_asked_for_the_graph_that_was_built(
    cargo: Callable[[Graph], Path],
    graph: Graph,
    tmp_path: Path,
    features: str,
    asked: str,
) -> None:
    """From the lock as it is, for the target, with the build's features."""
    cargo(graph)
    notices_rust.rust(notices.Shipment(["tool"], TARGET, features), tmp_path / "out")
    assert (tmp_path / "log").read_text() == (
        f"metadata --format-version 1 --locked --filter-platform {TARGET}{asked}\n"
    )


def test_a_toolchain_that_lacks_its_notices_refuses_the_release(
    cargo: Callable[[Graph], Path],
    graph: Graph,
    tmp_path: Path,
) -> None:
    """By the path of the file, whatever profile installed the toolchain."""
    gone = cargo(graph) / "share" / "doc" / "rust" / "COPYRIGHT-library.html"
    gone.unlink()
    with pytest.raises(findings.RefusedError, match=f"ships no {gone}, "):
        notices_rust.rust(SHIPMENT, tmp_path / "out")


def test_a_toolchain_that_cannot_say_where_it_is_ends_it(
    cargo: Callable[[Graph], Path],
    graph: Graph,
    tmp_path: Path,
    store: standins.Store,
) -> None:
    """The tool has said why, and its status is the caller's to end with."""
    cargo(graph)
    store.toolchain(tmp_path / "bin" / "rustc", "#!/usr/bin/env bash\nexit 3\n")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        notices_rust.rust(SHIPMENT, tmp_path / "out")
    assert failed.value.returncode == TOOL_FAILED


@pytest.mark.parametrize("name", ["gone", "library"])
def test_a_package_the_workspace_lacks_is_refused(graph: Graph, name: str) -> None:
    """A name cargo was not asked about ships nothing silently, or a stranger's."""
    with pytest.raises(findings.RefusedError) as refused:
        notices_rust.compiled_in(graph.document(), ["tool", name])
    assert (str(refused.value), refused.value.annotate) == (
        f"the workspace has no package {name}",
        True,
    )


PACKAGE = {
    "id": "a",
    "name": "a",
    "version": "1",
    "manifest_path": "/a/Cargo.toml",
    "source": notices_rust.CRATES_IO,
}


@pytest.mark.parametrize(
    ("named", "licence", "licence_file"),
    [
        ({}, "", None),
        ({"license": None, "license_file": None}, "", None),
        (
            {"license": "MIT", "license_file": "docs/terms.txt"},
            "MIT",
            Path("docs/terms.txt"),
        ),
    ],
)
def test_a_crate_is_read_with_what_its_manifest_names(
    named: dict[str, object], licence: str, licence_file: Path | None
) -> None:
    """With no licence file, and no licence, where it names none."""
    manifest = Path("/a/Cargo.toml")
    assert notices_rust.crate(PACKAGE | named, "p") == notices_rust.Crate(
        "a", "a", "1", manifest, licence, licence_file, ""
    )


@pytest.mark.parametrize(
    ("source", "origin"),
    [
        (notices_rust.CRATES_IO, ""),
        (None, "path"),
        (
            "git+https://example.com/o/r?branch=x#0a1b",
            "git%2Bhttps%3A%2F%2Fexample.com%2Fo%2Fr%3Fbranch%3Dx%230a1b",
        ),
        ("registry+https://example.com/x", "registry%2Bhttps%3A%2F%2Fexample.com%2Fx"),
    ],
)
def test_a_crate_s_origin_is_one_name(source: str | None, origin: str) -> None:
    """None for crates.io, and one every platform can hold for another."""
    assert notices_rust.crate(PACKAGE | {"source": source}, "p").origin == origin


@pytest.mark.parametrize(
    ("document", "where"),
    [
        ({}, "packages is not a list"),
        ({"packages": ["a"]}, "packages[0] is not an object"),
        ({"packages": [{}]}, "packages[0].id is not a string"),
        ({"packages": [{"id": "a"}]}, "packages[0].name is not a string"),
        (
            {"packages": [PACKAGE | {"version": 1}]},
            "packages[0].version is not a string",
        ),
        (
            {"packages": [PACKAGE | {"manifest_path": None}]},
            "packages[0].manifest_path is not a string",
        ),
        (
            {"packages": [PACKAGE | {"license": 1}]},
            "packages[0].license is not a string",
        ),
        (
            {"packages": [PACKAGE, PACKAGE | {"license_file": 1}]},
            "packages[1].license_file is not a string",
        ),
        (
            {"packages": [PACKAGE | {"source": 1}]},
            "packages[0].source is not a string",
        ),
        (
            {"packages": [PACKAGE | {"manifest_path": "\0"}]},
            "packages[0].manifest_path is not a path",
        ),
        (
            {"packages": [PACKAGE | {"license_file": "\0"}]},
            "packages[0].license_file is not a path",
        ),
        ({"packages": []}, "workspace_members is not a list"),
        ({"packages": [], "workspace_members": []}, "resolve is not an object"),
        (
            {"packages": [], "workspace_members": [], "resolve": {}},
            "resolve.nodes is not a list",
        ),
        (
            {
                "packages": [],
                "workspace_members": [],
                "resolve": {"nodes": [{"id": "a", "deps": []}, {}]},
            },
            "resolve.nodes[1].deps is not a list",
        ),
    ],
)
def test_metadata_that_is_not_cargo_s_shape_is_refused(
    document: dict[str, object], where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the field, annotated, never walked from a guess."""

    def answers(_asked: list[str]) -> dict[str, object]:
        return document

    monkeypatch.setattr(cargo_workspace, "metadata", answers)
    with pytest.raises(findings.RefusedError) as refused:
        notices_rust.rust(SHIPMENT, Path("unused"))
    assert (str(refused.value), refused.value.annotate) == (
        f"cargo metadata: {where}",
        True,
    )


@pytest.mark.parametrize(
    ("node", "where"),
    [
        ("a", "n is not an object"),
        ({}, "n.deps is not a list"),
        ({"deps": []}, "n.id is not a string"),
        ({"deps": ["b"]}, "n.deps[0] is not an object"),
        ({"deps": [{}]}, "n.deps[0].dep_kinds is not a list"),
        ({"deps": [{"dep_kinds": ["x"]}]}, "n.deps[0].dep_kinds[0] is not an object"),
        ({"deps": [{"dep_kinds": [{"kind": None}]}]}, "n.deps[0].pkg is not a string"),
    ],
)
def test_a_node_that_is_not_cargo_s_shape_is_refused(node: object, where: str) -> None:
    """By the field it lacks."""
    with pytest.raises(decoded.UndecodableError) as refused:
        notices_rust.linked(node, "n")
    assert str(refused.value) == where
