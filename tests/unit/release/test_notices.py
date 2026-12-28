"""Tests for belt/release/notices.py, which fills a release's stage (#3446).

Each row stands in a repository of its own, its files tracked, and calls
the helper in process. The rows about what every class shares stand a
language in, which keeps what it was handed. Rust's rows plant cargo's
answer and the toolchain: a stub `cargo` prints the row's graph and logs
its arguments, and a stub `rustc` names the planted sysroot.
"""

import json
import os
import stat
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, decoded, findings, launcher, tree
from belt.release import notices

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support
    from tests.support import standins

TARGET = "x86_64-unknown-linux-musl"
SHIPMENT = notices.Shipment(["tool"], TARGET)
TEXTS = {
    "LICENSES/0BSD.txt": "zero clause\n",
    "LICENSES/deep/MIT.txt": "mit \r\n",
    "README.md": "not a licence\n",
}
# The status a stand-in tool fails with.
TOOL_FAILED = 3


@pytest.fixture
def repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[dict[str, str]], Path]:
    """Stand each row in a repository of its own, its files tracked.

    Returns:
        A function that writes and tracks the files, steps in and gives
        the root.

    """

    def planted(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        root.mkdir(exist_ok=True)
        track(root)
        monkeypatch.chdir(root)
        return root

    return planted


@pytest.fixture
def handed(monkeypatch: pytest.MonkeyPatch) -> list[notices.Shipment]:
    """Stand a language in, which writes one text and keeps what it is handed.

    Returns:
        Each shipment the half was handed, in order.

    """
    kept: list[notices.Shipment] = []

    def half(shipment: notices.Shipment, directory: Path) -> None:
        kept.append(shipment)
        notices.write(b"theirs\n", directory / "tool.txt")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    return kept


def held(stage: Path) -> dict[str, tuple[bytes, int]]:
    """Read every file of a stage.

    Returns:
        Each path to its bytes and its mode bits.

    """
    return {
        str(p.relative_to(stage)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
        for p in stage.rglob("*")
        if p.is_file()
    }


FILLED = {
    "LICENSES/0BSD.txt": (b"zero clause\n", 0o644),
    "LICENSES/deep/MIT.txt": (b"mit \r\n", 0o644),
    "THIRD-PARTY-LICENSES/tool.txt": (b"theirs\n", 0o644),
}


@pytest.mark.usefixtures("handed")
def test_a_stage_holds_both_directories_beside_the_program(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The tracked texts whole, byte for byte, and nothing untracked."""
    root = repo(TEXTS)
    (root / "LICENSES" / "stray.txt").write_text("untracked\n")
    (root / "LICENSES" / "0BSD.txt").chmod(0o600)
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "tool").write_text("program\n")
    (stage / "tool").chmod(0o755)
    notices.fill("standin", SHIPMENT, stage)
    assert held(stage) == FILLED | {"tool": (b"program\n", 0o755)}


@pytest.mark.usefixtures("handed")
def test_two_fills_of_one_stage_give_identical_bytes(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The rebuild's stage is the build's, and a second fill changes nothing."""
    repo(TEXTS)
    first, second = tmp_path / "first", tmp_path / "second"
    notices.fill("standin", SHIPMENT, first)
    notices.fill("standin", SHIPMENT, second)
    notices.fill("standin", SHIPMENT, second)
    assert held(first) == held(second) == FILLED


def test_a_repository_with_no_licence_text_is_refused(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
) -> None:
    """Before the language's half runs, and nothing is staged."""
    repo({"README.md": "none\n"})
    with pytest.raises(findings.RefusedError) as refused:
        notices.fill("standin", SHIPMENT, tmp_path / "stage")
    assert (str(refused.value), refused.value.annotate) == (
        "no tracked LICENSES/ — an artifact carries its repository's licence texts",
        True,
    )
    assert handed == []
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize(
    ("argv", "shipment"),
    [
        (["tool"], notices.Shipment(["tool"], TARGET)),
        (
            ["--features", "pg18,extra", "tool", "other"],
            notices.Shipment(["tool", "other"], TARGET, "pg18,extra"),
        ),
    ],
)
def test_the_command_hands_the_shipment_on(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
    argv: list[str],
    shipment: notices.Shipment,
) -> None:
    """Every package named, for the target, into the stage named."""
    repo(TEXTS)
    stage = tmp_path / "stage"
    given = ["standin", "--target", TARGET, "--stage", str(stage), *argv]
    assert launcher.ended(lambda: notices.main(given)) == 0
    assert handed == [shipment]
    assert held(stage) == FILLED


@pytest.mark.parametrize("missing", ["--target", "--stage"])
@pytest.mark.usefixtures("handed")
def test_a_target_and_a_stage_are_the_caller_s(
    missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither has a default."""
    flags = {"--target": TARGET, "--stage": "stage"}
    del flags[missing]
    argv = [word for flag in flags.items() for word in flag]
    with pytest.raises(SystemExit):
        notices.main(["standin", *argv, "tool"])
    said = capsys.readouterr().err
    assert said.endswith(f"error: the following arguments are required: {missing}\n")


def test_a_tool_that_fails_ends_the_command_with_its_status(
    repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool has said why on stderr, so no finding is added."""
    repo(TEXTS)

    def half(_shipment: notices.Shipment, _directory: Path) -> None:
        raise subprocess.CalledProcessError(TOOL_FAILED, "a-tool")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    argv = ["standin", "--target", TARGET, "--stage", "stage", "tool"]
    assert launcher.ended(lambda: notices.main(argv)) == TOOL_FAILED


def unpacked(root: Path, *files: str) -> Path:
    """Unpack a package's source, each file holding its own name.

    Returns:
        The source's root.

    """
    root.mkdir(parents=True)
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"{name}\n")
    return root


def names(directory: Path) -> dict[str, str]:
    """Read every file under a directory.

    Returns:
        Each path to its text.

    """
    return {path: text.decode() for path, (text, _) in held(directory).items()}


def refusals(
    group: ExceptionGroup[findings.RefusedError],
) -> list[tuple[str, tuple[str, ...], bool]]:
    """Read what each refusal of a group says.

    Returns:
        Each one's message, detail and annotation, in the order raised.

    """
    said: list[tuple[str, tuple[str, ...], bool]] = []
    for refused in group.exceptions:
        assert isinstance(refused, findings.RefusedError)
        said.append((str(refused), refused.detail, refused.annotate))
    return said


def test_a_package_s_own_files_are_carried_whole(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """By how a name begins, in any case, at any depth, each at its own path.

    Every file under a directory of such a name is one, whatever its own.
    """
    repo({"THIRD-PARTY-LICENSES/a@1.0.0/LICENSE": "not taken\n"})
    own = (
        "COPYING",
        "Copyright.txt",
        "LICENCE",
        "LICENSE-MIT",
        "NOTICE.txt",
        "PATENTS",
        "UNLICENSE",
        "license-apache",
        "c_src/x/LICENSE",
        "c_src/y/LICENSE",
        "Licenses/deep/MIT.txt",
        "tests/fixture/COPYRIGHT",
        "src/licenses.rs",
    )
    others = ("README.md", "MY-LICENSE", "src/lib.rs")
    source = unpacked(tmp_path / "a", *own, *others)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source)], out)
    assert names(out) == {f"a@1.0.0/{name}": f"{name}\n" for name in own}


@pytest.mark.parametrize(
    "suffix",
    [".rs", ".go", ".c", ".h", ".cc", ".cpp", ".py", ".js", ".ts", ".sh", ".RS"],
)
def test_a_package_whose_only_match_is_source_takes_the_tracked_files(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, suffix: str
) -> None:
    """Code is no licence file, and is carried beside them all the same."""
    repo({"THIRD-PARTY-LICENSES/a@1.0.0/LICENSE": "tracked\n"})
    source = unpacked(tmp_path / "a", f"src/licenses{suffix}")
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source)], out)
    assert names(out) == {
        "a@1.0.0/LICENSE": "tracked\n",
        f"a@1.0.0/src/licenses{suffix}": f"src/licenses{suffix}\n",
    }


@pytest.mark.parametrize("beside", [(), ("NOTICE",)])
def test_the_file_a_manifest_names_is_carried(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, beside: tuple[str, ...]
) -> None:
    """Whatever it is called and wherever it is, beside the others."""
    repo({})
    source = unpacked(tmp_path / "a", "docs/terms.txt", *beside)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source, "docs/terms.txt")], out)
    assert names(out) == {
        f"a@1.0.0/{name}": f"{name}\n" for name in ("docs/terms.txt", *beside)
    }


def test_a_package_with_no_file_takes_the_tracked_ones(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """At its own version, the files under it whole; a name may hold a slash."""
    repo({
        "THIRD-PARTY-LICENSES/host/a@1.0.0/LICENSE": "tracked\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.0/more/NOTICE": "notice\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.1/LICENSE": "another version\n",
    })
    source = unpacked(tmp_path / "a", "README.md")
    out = tmp_path / "out"
    notices.carry([notices.Package("host/a", "1.0.0", source)], out)
    assert names(out) == {
        "host/a@1.0.0/LICENSE": "tracked\n",
        "host/a@1.0.0/more/NOTICE": "notice\n",
    }


def test_each_package_with_neither_is_refused(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """Every one by name and version, with what is tracked at another."""
    root = repo({
        "THIRD-PARTY-LICENSES/a@1.0.1/LICENSE": "x\n",
        "THIRD-PARTY-LICENSES/a@0.9.0/LICENSE": "x\n",
        "THIRD-PARTY-LICENSES/a@0.9.0/NOTICE": "x\n",
        "THIRD-PARTY-LICENSES/ab@1.0.0/LICENSE": "x\n",
    })
    stray = root / "THIRD-PARTY-LICENSES" / "b@2.0.0" / "LICENSE"
    stray.parent.mkdir()
    stray.write_text("untracked\n")
    bare = unpacked(tmp_path / "bare", "README.md")
    packages = [
        notices.Package("a", "1.0.0", bare),
        notices.Package("fine", "1.0.0", unpacked(tmp_path / "fine", "LICENSE")),
        # A manifest that names a file the package does not hold.
        notices.Package("b", "2.0.0", bare, "gone.txt"),
        # Its only match is code.
        notices.Package("c", "3.0.0", unpacked(tmp_path / "c", "src/licenses.rs")),
    ]
    each = [findings.RefusedError] * 3
    with pytest.RaisesGroup(*each, match=r"^packages with no licence text$") as every:
        notices.carry(packages, tmp_path / "out")
    said = (
        "{0} ships no licence file, and this repository tracks none for it"
        " at THIRD-PARTY-LICENSES/{0}/"
    )
    assert refusals(every.value) == [
        (
            said.format("a@1.0.0"),
            ("tracked at another version: 0.9.0", "tracked at another version: 1.0.1"),
            True,
        ),
        (said.format("b@2.0.0"), (), True),
        (said.format("c@3.0.0"), (), True),
    ]


@pytest.fixture
def _texts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand the canon's texts in: MIT, and a GPL whose name holds a dot."""
    folder = tmp_path / "licence-texts"
    unpacked(folder, "MIT.txt", "GPL-2.0-only.txt", "README.md")
    monkeypatch.setattr(notices, "TEXTS", folder)


@pytest.mark.usefixtures("_texts")
def test_the_full_text_of_each_licence_is_carried(tmp_path: Path) -> None:
    """Those named, once each; every one the canon holds, for a caller of `held`."""
    notices.full_texts(["MIT", "MIT"], tmp_path / "out")
    assert names(tmp_path / "out") == {"_texts/MIT.txt": "MIT.txt\n"}
    assert notices.held() == ["GPL-2.0-only", "MIT"]


@pytest.mark.usefixtures("_texts")
def test_each_licence_with_no_text_is_refused(tmp_path: Path) -> None:
    """By its identifier, and nothing is written."""
    two = (findings.RefusedError, findings.RefusedError)
    with pytest.RaisesGroup(*two, match=r"^licences with no text$") as every:
        notices.full_texts(["Zlib", "MIT", "ISC"], tmp_path / "out")
    said = "the canon holds no text for {0}: mise/licence-texts/{0}.txt"
    assert refusals(every.value) == [
        (said.format("ISC"), (), True),
        (said.format("Zlib"), (), True),
    ]
    assert not (tmp_path / "out").exists()


def test_the_canon_s_own_texts_are_read() -> None:
    """From the belt's directory, where every class finds them."""
    assert notices.TEXTS == tree.MISE / "licence-texts"


def test_the_toolchain_s_notices_are_carried(tmp_path: Path) -> None:
    """Under one name in every class, whatever the toolchain's own layout."""
    root = unpacked(tmp_path / "toolchain", "share/A.html", "PATENTS")
    notices.toolchain([root / "share/A.html", root / "PATENTS"], tmp_path / "out")
    assert names(tmp_path / "out") == {
        "_toolchain/A.html": "share/A.html\n",
        "_toolchain/PATENTS": "PATENTS\n",
    }


def test_a_toolchain_with_no_notices_is_refused(tmp_path: Path) -> None:
    """By the file it lacks."""
    gone = tmp_path / "A.html"
    with pytest.raises(findings.RefusedError) as refused:
        notices.toolchain([gone], tmp_path / "out")
    assert (str(refused.value), refused.value.annotate) == (
        f"the toolchain ships no {gone}, its standard library's notices",
        True,
    )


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
        source = unpacked(self.root / name, "Cargo.toml", *files)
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
    repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> Callable[[Graph], Path]:
    """Put a cargo and a toolchain on PATH, in a repository with its texts.

    Returns:
        A function that has cargo answer with a graph, and gives the
        toolchain's root.

    """

    def answers(graph: Graph) -> Path:
        repo(TEXTS)
        store.plant(tmp_path / "bin" / "cargo", CARGO_STUB)
        store.plant(tmp_path / "bin" / "rustc", RUSTC_STUB)
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps(graph.document()))
        sysroot = unpacked(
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
        .add("core", licence=None, member=True, deps={"left": [NORMAL]})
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
    notices.fill("rust", SHIPMENT._replace(target="aarch64-apple-darwin"), stage)
    carried = names(stage / "THIRD-PARTY-LICENSES")
    texts = {name for name in carried if name.startswith("_texts/")}
    assert texts == {
        f"_texts/{name}.txt"
        for name in ("0BSD", "MIT", "Apache-2.0", "Zlib", "LLVM-exception")
    }
    assert {name: text for name, text in carried.items() if name not in texts} == {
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
    notices.rust(notices.Shipment(["tool"], target), out)
    assert sorted(names(out / "_toolchain")) == carried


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
    notices.rust(notices.Shipment(["tool"], TARGET, features), tmp_path / "out")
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
        notices.rust(SHIPMENT, tmp_path / "out")


@pytest.mark.parametrize("name", ["gone", "library"])
def test_a_package_the_workspace_lacks_is_refused(graph: Graph, name: str) -> None:
    """A name cargo was not asked about ships nothing silently, or a stranger's."""
    with pytest.raises(findings.RefusedError) as refused:
        notices.compiled_in(graph.document(), ["tool", name])
    assert (str(refused.value), refused.value.annotate) == (
        f"the workspace has no package {name}",
        True,
    )


PACKAGE = {"id": "a", "name": "a", "version": "1", "manifest_path": "/a/Cargo.toml"}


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
        notices.rust(SHIPMENT, Path("unused"))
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
        notices.linked(node, "n")
    assert str(refused.value) == where
