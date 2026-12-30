"""Fill a release's stage with the licence texts it owes (#3416, #3446).

Org canon: docs/release.md, "An artifact carries the licences of what is
in it". Every artifact that holds compiled code holds two directories
beside it, the same in every class:

  LICENSES/                    the repository's own tracked `LICENSES/`,
                               whole
  THIRD-PARTY-LICENSES/
    <name>@<version>/          one for each package of another project
                               compiled in: its own licence and notice
                               files, whole and unedited; `@<origin>`
                               after it for one that is not from its
                               language's own registry
    _toolchain/                the notices of the language's standard
                               library, from the toolchain that built it
    _texts/<id>.txt            the full text of each licence those
                               packages declare, by SPDX identifier, from
                               the canon's mise/licence-texts/

Every class calls `fill`, from the top of the repository being released,
with its language's half: belt/release/notices_rust.py's `rust` or
belt/release/notices_go.py's `go`. A half says what is compiled in, by its
toolchain's own listing, and is in two parts, by what decides each
(#3853). `owed` is the packages', which the repository's tracked files
decide: it hands them to `owe`, and `lint:notices` asks it on the pull
request. The rest is the toolchain's, which only the machine that built
holds. A half is a module of its own because a job installs the toolchain
of the modules it reaches (tests/repo/release/test_job_installs.py): one
that builds Go owes no Rust.

A TEXT IS COPIED, NEVER RECOGNISED. A tool that matches licence texts
was measured first (#3416): where it failed to match one it put in a
generic text with no copyright line. So every file with a licence's or
a notice's name is carried, anywhere in a package's source, at its own
path: a package holds other projects' code below its root, with that
code's own notice (libmimalloc-sys has Microsoft's at
`c_src/mimalloc/v2/LICENSE`), and nothing here decides which of its code
is compiled. A file a manifest names outside the package, as a crate of a
workspace names the workspace's, has no path in it: it is carried at the
package's root under its own name, where `cargo package` puts it. That
carries more than is owed, a fixture's licence and a `licenses.rs` among
it, and leaves none out.

A package with no licence file is one the repository being released
tracks the files of, at its root, in
`THIRD-PARTY-LICENSES/<name>@<version>/`. One it tracks none of at that
version refuses the release, by name, as does a tracked text that is gone
from the working tree (#3704). A package's own is one at its
source's root, or the one its manifest names: a notice deeper down is
for the code beside it. Source code is no licence file, so a package
whose only match is a `licenses.rs` has none.

Imported, never run; stdlib only.
"""

import os
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import findings, tracked, tree, workflow_command

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

OWN = "LICENSES"
THIRD_PARTY = "THIRD-PARTY-LICENSES"
# The canon's texts, `<SPDX identifier>.txt` each.
TEXTS = tree.MISE / "licence-texts"
# How the name of a licence or notice file, or of a directory of them,
# begins, in lower case.
BEGINS = (
    "licence",
    "license",
    "copying",
    "notice",
    "copyright",
    "unlicense",
    "patents",
)
# How a file a compiler or an interpreter reads ends, in lower case.
SOURCE = frozenset({
    ".rs",
    ".go",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".py",
    ".js",
    ".ts",
    ".sh",
})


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
    whatever that file is called. `origin` is where the package is from,
    as one path component, where that is not its language's own registry:
    a program can hold two of one name and version, from two places.
    """

    name: str
    version: str
    source: Path
    licence_file: Path | None = None
    origin: str = ""

    @property
    def directory(self) -> str:
        """Name the directory its files are carried in, and tracked in."""
        named = f"{self.name}@{self.version}"
        return f"{named}@{self.origin}" if self.origin else named


def write(text: bytes, path: Path) -> None:
    """Write one licence text, mode 0644 asserted, never the umask's."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text)
    path.chmod(0o644)


def read(path: str) -> bytes:
    """Read a licence text the repository tracks.

    Returns:
        Its bytes.

    Raises:
        findings.RefusedError: it cannot be read: it is gone from the working
            tree, or a submodule (#3704).

    """
    try:
        return Path(path).read_bytes()
    except OSError as err:
        raise findings.RefusedError(
            f"cannot be read: {err.strerror}", subject=path, annotate=True
        ) from err


def own(stage: Path) -> None:
    """Copy the repository's tracked licence texts into the stage.

    Raises:
        findings.RefusedError: it tracks none.
        ExceptionGroup: `read`'s refusal of each that cannot be read.

    """
    texts = tracked.tracked(f"{OWN}/")
    if not texts:
        raise findings.RefusedError(
            f"no tracked {OWN}/ — an artifact carries its repository's licence texts",
            annotate=True,
        )
    refused: list[findings.RefusedError] = []
    for path in texts:
        try:
            write(read(path), stage / path)
        except findings.RefusedError as unread:
            refused.append(unread)
    if refused:
        raise ExceptionGroup("licence texts that cannot be read", refused)


def placed(licence_file: Path) -> Path:
    """Say where in its package the file a manifest names is carried.

    Returns:
        Its own path; its name alone, at the root, where that path leaves
        the package.

    """
    path = Path(os.path.normpath(licence_file))
    return Path(path.name) if path.is_absolute() or ".." in path.parts else path


def same(own: Path, outside: Path) -> bool:
    """Say whether what a package has is the text of a file outside it.

    Returns:
        True for a file of the same bytes, itself among them.

    """
    return own.is_file() and own.read_bytes() == outside.read_bytes()


def shipped(package: Package) -> dict[Path, Path]:
    """Find every licence and notice file of a package.

    Returns:
        Each file with such a name or under a directory of one, and the
        one its manifest names, by the path it is carried at. What the
        source has where one from outside would go stands, with a warning
        where that is not the same text, as `cargo package` has it.

    """
    inside = {
        path.relative_to(package.source): path for path in package.source.rglob("*")
    }
    named = {
        path: file
        for path, file in inside.items()
        if any(part.lower().startswith(BEGINS) for part in path.parts)
    }
    if package.licence_file:
        path = placed(package.licence_file)
        outside = Path(os.path.normpath(package.source / package.licence_file))
        own = inside.get(path)
        named[path] = own or outside
        if own and outside.is_file() and not same(own, outside):
            workflow_command.warning(
                f"{package.directory} names {package.licence_file} as"
                f" its licence file, and has a {path} of its own: that is carried"
            )
    return {path: file for path, file in named.items() if file.is_file()}


def own_text(package: Package, path: Path) -> bool:
    """Say whether a file a package ships is a licence text of its own.

    Returns:
        True at the source's root, or under a directory of such a name
        there, and for the file its manifest names; never for code.

    """
    at_root = path.parts[0].lower().startswith(BEGINS)
    named = package.licence_file is not None and path == placed(package.licence_file)
    return (at_root or named) and path.suffix.lower() not in SOURCE


def carry(packages: Iterable[Package], directory: Path) -> None:
    """Copy each package's own licence and notice files, whole.

    A package that ships no licence text of its own takes, beside what it
    does ship, the files the repository tracks for it at the same version.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per package that has
            neither, and `read`'s of each tracked file that cannot be read.

    """
    kept = tracked.tracked(f"{THIRD_PARTY}/")
    refused: list[Exception] = []
    for package in packages:
        ours = package.directory
        found = shipped(package)
        texts = {str(path): file.read_bytes() for path, file in found.items()}
        if not any(own_text(package, path) for path in found):
            tracked_at = f"{THIRD_PARTY}/{ours}/"
            mine = [path for path in kept if path.startswith(tracked_at)]
            if not mine:
                refused.append(untracked(package, kept))
            for path in mine:
                try:
                    texts[path.removeprefix(tracked_at)] = read(path)
                except findings.RefusedError as unread:
                    refused.append(unread)
        for name, text in texts.items():
            write(text, directory / ours / name)
    if refused:
        raise ExceptionGroup("packages with no licence text", refused)


def untracked(package: Package, kept: list[str]) -> findings.RefusedError:
    """Refuse a package that ships no licence file and has none tracked.

    Returns:
        The refusal, its detail each other version the repository tracks.

    """
    name = package.directory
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


def owe(packages: list[Package], licences: set[str], directory: Path) -> None:
    """Carry what is owed for the packages compiled in: all of it, or why not.

    Raises:
        ExceptionGroup: `carry`'s refusals, then `full_texts`'s.

    """
    refused: list[ExceptionGroup[Exception]] = []
    for part in (
        partial(carry, packages, directory),
        partial(full_texts, licences, directory),
    ):
        try:
            part()
        except ExceptionGroup as group:
            refused.append(group)
    if refused:
        raise ExceptionGroup("licence texts owed for packages", refused)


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


def fill(
    half: Callable[[Shipment, Path], None], shipment: Shipment, stage: Path
) -> None:
    """Fill a stage with both directories, the artifact's own files beside them.

    `half` is the language's: it is handed the shipment, and the
    directory it fills with what is compiled in. A repository with no
    licence text, a package with none to give, a licence the canon holds
    no text of and a toolchain with no notices are each a refusal.
    """
    own(stage)
    half(shipment, stage / THIRD_PARTY)
