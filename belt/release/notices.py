"""Fill a release's stage with the licence texts it owes (#3416, #3446).

Org canon: docs/release.md, "An artifact carries the licences of what is
in it". Every artifact that holds compiled code holds two directories
beside it, the same in every class:

  LICENSES/                    the repository's own tracked `LICENSES/`,
                               whole
  THIRD-PARTY-LICENSES/
    <name>@<version>/          one for each package of another project
                               compiled in: its own licence and notice
                               files, whole and unedited
    _toolchain/                the notices of the language's standard
                               library, from the toolchain that built it
    _texts/<id>.txt            the full text of each licence those
                               packages declare, by SPDX identifier, from
                               the canon's mise/licence-texts/

One helper, called by every class: `fill`, in process, or this command,

    belt notices LANGUAGE --target TARGET --stage DIR
            [--features FEATURES] PACKAGE...

from the top of the repository being released. LANGUAGE names the half
(WRITERS) that says what is compiled in, by its toolchain's own listing;
PACKAGE is each package the artifact ships, as that language names one.
What it finds, `carry`, `full_texts` and `toolchain` write, and they
know no language.

A TEXT IS COPIED, NEVER RECOGNISED. A tool that matches licence texts
was measured first (#3416): where it failed to match one it put in a
generic text with no copyright line. A package that ships no licence
file is one the repository being released tracks the files of, at its
root, in `THIRD-PARTY-LICENSES/<name>@<version>/`. One it tracks none of
at that version refuses the release, by name.

Exit status: 0 filled, 1 refused, else the failing tool's.
"""

import argparse
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    licence_texts,
    tracked,
    tree,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

OWN = "LICENSES"
THIRD_PARTY = "THIRD-PARTY-LICENSES"
# The canon's texts, `<SPDX identifier>.txt` each.
TEXTS = tree.MISE / "licence-texts"
# How the name of a package's licence or notice file begins, in lower case.
BEGINS = (
    "licence",
    "license",
    "copying",
    "notice",
    "copyright",
    "unlicense",
    "patents",
)


class Shipment(NamedTuple):
    """What one artifact compiles in: its packages, for one target.

    `features` is what each package was built with in place of its
    default features, as cargo's `--no-default-features --features` takes
    them; empty, the defaults.
    """

    packages: list[str]
    target: str
    features: str = ""


class Package(NamedTuple):
    """A package of another project, and the source the build used.

    `licence_file` is one its manifest names, relative to the source,
    whatever that file is called.
    """

    name: str
    version: str
    source: Path
    licence_file: str = ""


def write(text: bytes, path: Path) -> None:
    """Write one licence text, mode 0644 asserted, never the umask's."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text)
    path.chmod(0o644)


def own(stage: Path) -> None:
    """Copy the repository's tracked licence texts into the stage.

    Raises:
        findings.RefusedError: it tracks none.

    """
    texts = tracked.tracked(f"{OWN}/")
    if not texts:
        raise findings.RefusedError(
            f"no tracked {OWN}/ — an artifact carries its repository's licence texts",
            annotate=True,
        )
    for path in texts:
        write(Path(path).read_bytes(), stage / path)


def shipped(package: Package) -> list[Path]:
    """Name the licence and notice files a package ships.

    Returns:
        Those at its source's root, by name, and the one its manifest
        names, relative to the source.

    """
    found = {
        Path(path.name)
        for path in package.source.iterdir()
        if path.name.lower().startswith(BEGINS)
    }
    if package.licence_file:
        found.add(Path(package.licence_file))
    return sorted(path for path in found if (package.source / path).is_file())


def carry(packages: Iterable[Package], directory: Path) -> None:
    """Copy each package's own licence and notice files, whole.

    A package that ships none takes the files the repository tracks for
    it at the same version.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per package that has
            neither.

    """
    kept = tracked.tracked(f"{THIRD_PARTY}/")
    refused: list[Exception] = []
    for package in packages:
        ours = f"{package.name}@{package.version}"
        tracked_at = f"{THIRD_PARTY}/{ours}/"
        texts = {str(path): package.source / path for path in shipped(package)} or {
            path.removeprefix(tracked_at): Path(path)
            for path in kept
            if path.startswith(tracked_at)
        }
        if not texts:
            refused.append(untracked(package, kept))
        for name, path in texts.items():
            write(path.read_bytes(), directory / ours / name)
    if refused:
        raise ExceptionGroup("packages with no licence text", refused)


def untracked(package: Package, kept: list[str]) -> findings.RefusedError:
    """Refuse a package that ships no licence file and has none tracked.

    Returns:
        The refusal, its detail each other version the repository tracks.

    """
    name = f"{package.name}@{package.version}"
    any_version = f"{THIRD_PARTY}/{package.name}@"
    others = {
        path.removeprefix(any_version).partition("/")[0]
        for path in kept
        if path.startswith(any_version)
    }
    return findings.RefusedError(
        f"{name} ships no licence file, and this repository tracks none for it"
        f" at {THIRD_PARTY}/{name}/",
        [f"tracked at another version: {other}" for other in sorted(others)],
        annotate=True,
    )


def held() -> list[str]:
    """Name every licence the canon holds the text of.

    Returns:
        Each SPDX identifier, in order.

    """
    return sorted(path.stem for path in TEXTS.glob("*.txt"))


def full_texts(identifiers: Iterable[str], directory: Path) -> None:
    """Copy the full text of each licence named.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per identifier the
            canon holds no text for.

    """
    wanted = set(identifiers)
    missing = sorted(wanted.difference(held()))
    if missing:
        raise ExceptionGroup(
            "licences with no text",
            [
                findings.RefusedError(
                    f"the canon holds no text for {name}:"
                    f" mise/licence-texts/{name}.txt",
                    annotate=True,
                )
                for name in missing
            ],
        )
    for name in wanted:
        text = f"{name}.txt"
        write((TEXTS / text).read_bytes(), directory / "_texts" / text)


def toolchain(notices: Iterable[Path], directory: Path) -> None:
    """Copy the standard library's notices from the toolchain that built.

    Raises:
        findings.RefusedError: the toolchain ships no such file.

    """
    for path in notices:
        if not path.is_file():
            raise findings.RefusedError(
                f"the toolchain ships no {path}, its standard library's notices",
                annotate=True,
            )
        write(path.read_bytes(), directory / "_toolchain" / path.name)


class Crate(NamedTuple):
    """A crate of cargo's graph: what is read of its manifest, and where it is."""

    id: str
    name: str
    version: str
    manifest: Path
    licence: str
    licence_file: str


class Compiled(NamedTuple):
    """The crates compiled into an artifact: the repository's own, and the rest."""

    ours: list[Crate]
    others: list[Crate]


def crate(value: object, where: str) -> Crate:
    """Read one package of cargo's metadata, `where` naming it.

    Returns:
        The crate; "" for a licence, or a licence file, it does not name.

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
        text("license_file") if package.get("license_file") is not None else "",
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


def rust(shipment: Shipment, directory: Path) -> None:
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
    carry(
        [
            Package(c.name, c.version, c.manifest.parent, c.licence_file)
            for c in compiled.others
        ],
        directory,
    )
    full_texts(
        {
            name
            for c in (*compiled.ours, *compiled.others)
            for name in licence_texts.identifiers(c.licence.replace("/", " OR "))
        },
        directory,
    )
    said = subprocess.run(
        ["rustc", "--print", "sysroot"], check=True, stdout=subprocess.PIPE, text=True
    ).stdout
    documents = Path(said.removesuffix("\n")) / "share" / "doc" / "rust"
    notices = ["COPYRIGHT-library.html"]
    if shipment.target.endswith("-linux-musl"):
        notices.append("COPYRIGHT.html")
    toolchain([documents / name for name in notices], directory)


# One line per package `go list` names: its module's, or an empty one for
# a package of the standard library, which has none.
GO_MODULE = (
    '{{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}{{"\\t"}}{{.Version}}'
    '{{"\\t"}}{{.Dir}}{{end}}'
)


def go_answer(*arguments: str, **settings: str) -> str:
    """Ask the caller's own go, under these settings of its environment.

    One that fails raises, having said why on stderr.

    Returns:
        What it printed.

    """
    return subprocess.run(
        ["go", *arguments],
        check=True,
        env=os.environ | settings,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout


def go_modules(shipment: Shipment) -> list[Package]:
    """List the modules compiled into the commands shipped.

    The target is named as the class names one, `<goos>-<goarch>`. The
    main module is the repository's own code, under its own `LICENSES/`,
    and is left out.

    Returns:
        Each module once, in name order, at the version go.mod resolves.

    """
    goos, _, goarch = shipment.target.partition("-")
    query = ["list", "-deps", "-f", GO_MODULE, *shipment.packages]
    found: set[Package] = set()
    for line in go_answer(*query, GOOS=goos, GOARCH=goarch).splitlines():
        if line:
            main_module, name, version, source = line.split("\t")
            if main_module == "false":
                found.add(Package(name, version, Path(source)))
    return sorted(found)


def go(shipment: Shipment, directory: Path) -> None:
    """Write what a Go artifact owes.

    A module declares no licence, so the artifact carries every text the
    canon holds.
    """
    carry(go_modules(shipment), directory)
    full_texts(held(), directory)
    root = Path(go_answer("env", "GOROOT").strip())
    toolchain([root / "LICENSE", root / "PATENTS"], directory)


# The half that writes a language's THIRD-PARTY-LICENSES/: what is shipped,
# and the directory it fills.
WRITERS: dict[str, Callable[[Shipment, Path], None]] = {"rust": rust, "go": go}


def fill(language: str, shipment: Shipment, stage: Path) -> None:
    """Fill a stage with both directories, the artifact's own files beside them.

    A repository with no licence text, a package with none to give, a
    licence the canon holds no text of and a toolchain with no notices
    are each a refusal.
    """
    own(stage)
    WRITERS[language](shipment, stage / THIRD_PARTY)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    language: str
    target: str
    stage: Path
    features: str
    packages: list[str]


def main(argv: list[str]) -> int:
    """Fill one stage.

    Returns:
        The exit status: 0 filled, else the failing tool's.

    """
    parser = argparse.ArgumentParser(
        prog="belt notices",
        description="Fill a release's stage with the licence texts it owes",
    )
    languages: list[str] = list(WRITERS)
    parser.add_argument("language", choices=languages)
    parser.add_argument("--target", required=True)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument(
        "--features", default="", help="built with these in place of the defaults"
    )
    parser.add_argument("packages", nargs="+", metavar="PACKAGE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    try:
        fill(
            args.language,
            Shipment(args.packages, args.target, args.features),
            args.stage,
        )
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    return 0
