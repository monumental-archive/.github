"""Tests for belt/release/notices_rust.py: what a Rust artifact compiles in.

The rows plant cargo's answer and the toolchain: a stub `cargo` prints
the row's graph and logs its arguments, and a stub `rustc` names the
planted sysroot. What is carried of each crate, and refused, is
test_notices.py's.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, decoded, findings
from belt.release import notices, notices_rust
from tests.unit.release import texts

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

TARGET = "x86_64-unknown-linux-musl"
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


@pytest.mark.parametrize(
    ("target", "carried"),
    [
        (TARGET, ["COPYRIGHT-library.html", "COPYRIGHT.html"]),
        ("aarch64-unknown-linux-musl", ["COPYRIGHT-library.html", "COPYRIGHT.html"]),
        ("x86_64-unknown-linux-gnu", ["COPYRIGHT-library.html"]),
        ("x86_64-pc-windows-msvc", ["COPYRIGHT-library.html"]),
        ("wasm32-unknown-unknown", ["COPYRIGHT-library.html"]),
    ],
)
def test_a_musl_target_carries_the_toolchain_s_whole_notices(
    cargo: Callable[[Graph], Path],
    graph: Graph,
    tmp_path: Path,
    target: str,
    carried: list[str],
) -> None:
    """They alone name musl, which such a binary links in."""
    cargo(graph)
    out = tmp_path / "out"
    notices_rust.rust(notices.Shipment(["tool"], target), out)
    assert sorted(texts.names(out / "_toolchain")) == carried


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
    gone = cargo(graph) / "share" / "doc" / "rust" / "COPYRIGHT.html"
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


PACKAGE = {"id": "a", "name": "a", "version": "1", "manifest_path": "/a/Cargo.toml"}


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
        "a", "a", "1", manifest, licence, licence_file
    )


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
