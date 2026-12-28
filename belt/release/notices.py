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

from belt import findings, tracked, tree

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
WRITERS: dict[str, Callable[[Shipment, Path], None]] = {"go": go}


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
