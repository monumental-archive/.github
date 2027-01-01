"""Say which crates the gate compiles, how, and whether that is enough.

Org canon — the derivation half of #813. edtf's v1.3.0 publish failed all
ten pgrx jobs on a parse error the gate had never seen, because the gate
had never compiled that crate. A task existed (`pg:lint`) and could not
matter: named outside the `lint:*` wildcard so `ci` never collected it,
and broken on its own terms. The same class as #687 — not a test that was
skipped, a test that could not fail.

ONE DERIVATION, FOUR CONSUMERS. `lint:rust`, `lint:msrv`, `lint:pg-clippy`
and `test:pgrx` all need the same answer — which members are pgrx
extensions and which Postgres majors each declares — and four copies of
that answer would drift. So it is
computed once, here (`surface`), from cargo's own account of the
workspace (belt/cargo_workspace.py's one read of it), and handed to them
as typed crates in the same process: no record between them (#2455).

A PGRX EXTENSION IS DERIVED, NEVER DECLARED. The old shape was a repo
naming the crate in an exclusion switch and every belt task believing it,
which is how a published crate stayed uncompiled for forty releases. A
member is a pgrx extension when it depends on `pgrx` AND carries features
named `pgNN` — both, because either alone is a guess. Its majors are those
features, read from the manifest and never assumed to be 14..18: a repo
that drops a major must not have the gate keep testing it, and one that
adds a major must not have the gate quietly skip it. `pg_test` is not a
major and does not match.

ONE FACT MORE HAS A READER OF ITS OWN. `crate_dir` names the crate a class
of the stub builds, and belt/biome_config.py asks it for the `wasm-npm`
one, whose smoke file runs in Node (#3976).

WHY THE MAJORS ARE NOT A LIST SOMEONE MAINTAINS. The publish stub already
carries `pg-majors`, and the crate already carries its features; the two
can disagree, and when they do the crate's features are the truth — they
are what cargo compiles. The stub is checked against them rather than
trusted (`lint:gate-surface`), which is the same shape as #820's MSRV
agreement check and prevents the same failure: a green run that quietly
covered less than it claimed.

EVERY MEMBER IS ON THE SURFACE. No switch holds a member out of the
gate (#2676 deleted the one that did), so every crate the publish path
builds is one the gate compiles, and release-lab's blind spot has no
shape left to take.

THE INVARIANT (`invariant`). A crate the publish path builds as a pgrx
extension is built at the majors the stub states, and the canon serves
each of them (#1845). Those crates are read from the `with:` of the
job that calls publish.yml: `pgrx-extension` takes `extension-crate-dir`
and `wasm-npm` takes `crate-dir`, an absent key read as publish.yml's
default for it.
`rust-crate` and `rust-binary` name no crate and never build a pgrx
extension (belt/release/exclude_flags.py), so nothing is asked of them.

A REMOVED INPUT IS A FINDING. publish.yml took an `exclude` until #2966,
and GitHub refuses a caller that passes an input the workflow does not
declare only when the workflow starts, which for a publish stub is the
next release tag. So a stub that still states it is red here. This is a
guard, for a repository that takes the pin and keeps the line.

The stub's calls of publish.yml are handed in, as belt/publish_stub.py
reads them (#3432): release jobs import this module for its derivation,
and carry no YAML parser. Each call is judged on its own, and strictly:
an input this takes that is not one line of text is a finding, never a
shrug, because a stub this cannot read is a publish surface nobody
checked. A stub with no such call publishes nothing.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import decoded, findings, pg_major, typed_std
from belt.release import matrix, targets
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

# The workflow a repository publishes from: npm and crates.io hold its name.
STUB = ".github/workflows/publish.yml"

# A Postgres major feature, and nothing else. `pg_test` is pgrx's own
# harness switch and names no major; `pgrx` is the dependency, not a
# feature. Anchored both ends so neither can pass.
MAJOR = re.compile(r"^pg([0-9]+)$")

# The classes that build one named crate, the key that names its
# directory, and publish.yml's default for that key: `crate-dir` is the
# workspace root, and an empty `extension-crate-dir` builds nothing (the
# extension's build refuses to guess). A class absent from here builds
# no pgrx extension (the Rust classes leave each one out), so it
# constrains nothing.
CRATE_CLASSES = {
    "pgrx-extension": ("extension-crate-dir", ""),
    "wasm-npm": ("crate-dir", "."),
}

# The inputs this check reads. The stub carries others, which say nothing
# about the crates it builds.
READ = ("classes", "pg-majors", *(key for key, _ in CRATE_CLASSES.values()))

# The canon's support matrix, in the canon tree this file travels in: the
# belt is that tree's mise/, so its parent holds the mapping the release
# plans against at the same pin.
MAPPING = ROOT / matrix.MAPPING_NAME


def listed(value: object) -> list[object]:
    """Take a cargo metadata field as a list, or as empty when it is not one.

    Returns:
        The list, or an empty one.

    """
    return value if decoded.is_array(value) else []


def mapped(value: object) -> dict[str, object]:
    """Take a cargo metadata field as an object, or as empty when it is not one.

    Returns:
        The object, or an empty one.

    """
    return value if decoded.is_object(value) else {}


def string(value: object) -> str:
    """Take a cargo metadata field as a string, or as empty when it is not one.

    Returns:
        The string, or an empty one.

    """
    return value if isinstance(value, str) else ""


@dataclass(frozen=True)
class Package:
    """One package of cargo metadata, as this check reads it.

    A field of the wrong type reads as absent (#1555): cargo prints these
    shapes, and a document that does not is a package this check cannot
    name, never a crash further down.
    """

    id: str
    name: str
    version: str
    features: tuple[str, ...]  # the feature names
    dependencies: tuple[str, ...]  # the dependency names
    manifest_path: str
    # `[package.metadata] cargo-fuzz = true`: the marker `cargo fuzz
    # init` writes and cargo-fuzz requires (#2093).
    harness: bool


def package(value: object) -> Package:
    """Decode one package of cargo metadata.

    Returns:
        The package, its wrong-typed fields empty.

    """
    pkg = mapped(value)
    return Package(
        id=string(pkg.get("id")),
        name=string(pkg.get("name")),
        version=string(pkg.get("version")),
        features=tuple(mapped(pkg.get("features"))),
        dependencies=tuple(
            string(mapped(dep).get("name")) for dep in listed(pkg.get("dependencies"))
        ),
        manifest_path=string(pkg.get("manifest_path")),
        harness=mapped(pkg.get("metadata")).get("cargo-fuzz") is True,
    )


@dataclass(frozen=True)
class Metadata:
    """Cargo's account of a workspace: its root, members and packages."""

    root: str
    member_ids: frozenset[str]
    packages: tuple[Package, ...]


def metadata(value: dict[str, object]) -> Metadata:
    """Decode cargo metadata's top-level object.

    Returns:
        The workspace; a package that is not an object is no package.

    """
    return Metadata(
        root=string(value.get("workspace_root")),
        member_ids=frozenset(
            i for i in listed(value.get("workspace_members")) if isinstance(i, str)
        ),
        packages=tuple(
            package(pkg)
            for pkg in listed(value.get("packages"))
            if decoded.is_object(pkg)
        ),
    )


@dataclass(frozen=True)
class Crate:
    """One crate of the gate's compile surface.

    `dir` is relative to the workspace root, empty when cargo reported
    no manifest path. `harness` marks a cargo-fuzz crate, which every
    task builds as cargo-fuzz does (belt/rust_workspaces.py's
    `rustflags`).
    """

    name: str
    spec: str
    majors: tuple[int, ...]
    dir: str
    harness: bool = False

    @property
    def kind(self) -> str:
        """Name the crate's kind: `pgrx` when it declares majors."""
        return "pgrx" if self.majors else "plain"


def members(meta: Metadata) -> list[Package]:
    """Take cargo's own account of which packages are workspace members.

    Returns:
        The member packages, in the order cargo reported them.

    """
    return [
        pkg
        for pkg in meta.packages
        if pkg.id and pkg.id in meta.member_ids and pkg.name and pkg.version
    ]


def majors(pkg: Package) -> list[int]:
    """Read the Postgres majors a member declares, from its features.

    Returns:
        The majors, ascending, or an empty list when this is not a pgrx
        extension — which takes BOTH the dependency and the features,
        because either alone is a guess. A `pgNN` whose number no major
        can be is belt/pg_major.py's refusal.

    """
    if "pgrx" not in pkg.dependencies:
        return []
    found = [
        pg_major.major(typed_std.required(hit, 1), feature)
        for feature in pkg.features
        if (hit := MAJOR.match(feature))
    ]
    return sorted(found)


def directory(pkg: Package, root: str) -> str:
    """Locate a member relative to the workspace root.

    Returns:
        The crate's directory as the publish stub would write it, or the
        empty string when cargo reported no manifest path under the root.

    """
    if not pkg.manifest_path or not root:
        return ""
    crate = decoded.as_path(pkg.manifest_path, "a package's manifest_path").parent
    return str(crate.relative_to(root)) if crate.is_relative_to(root) else ""


def one_line(value: object) -> str:
    """Take an input as the one line of text the build receives.

    A whole number is its text: `pg-majors: 18` is a number to YAML, and
    GitHub hands publish.yml "18". `>` and `|` leave a line break at the
    end of a value, which is not one inside it.

    Returns:
        The line, or the empty string when the value is not one.

    """
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    line = string(value).removesuffix("\n")
    return "" if "\n" in line else line


def stated(call: dict[str, object]) -> tuple[dict[str, str], list[str]]:
    """Read the inputs this check takes from one call of publish.yml.

    Returns:
        Their values, and one line per value that is not one line of
        text and for the removed input.

    """
    found = {key: one_line(call[key]) for key in READ if key in call}
    refused = [
        f"{key}: is empty or not one line of text — write its value as one"
        " string, plain, quoted or folded"
        for key, value in found.items()
        if not value
    ]
    if "exclude" in call:
        refused.append(
            "`exclude` left the release (#2966): the release derives "
            "what it leaves out; delete the line",
        )
    return found, refused


def items(inputs: dict[str, str], key: str) -> set[str]:
    """Read a comma-separated input of the stub as the build splits it.

    Returns:
        Each item; none when the stub does not state the key.

    """
    return set(targets.split(inputs[key])) if key in inputs else set()


def crate_dir(inputs: dict[str, str], klass: str) -> str:
    """Name the directory of the crate a class builds.

    `klass` is a key of CRATE_CLASSES.

    Returns:
        The directory, from the repository's root; empty when the stub
        does not request the class, or names no crate for it.

    """
    if klass not in items(inputs, "classes"):
        return ""
    key, default = CRATE_CLASSES[klass]
    return inputs.get(key, default).strip("/")


def published(inputs: dict[str, str], surface: list[Crate]) -> set[str]:
    """Work out which crates the stub's classes name by directory.

    Returns:
        Their names. Empty when the stub requests no class that builds
        one named crate.

    """
    named = {crate_dir(inputs, klass) for klass in CRATE_CLASSES}
    return {crate.name for crate in surface if crate.dir and crate.dir in named}


def surface(document: dict[str, object]) -> list[Crate]:
    """Derive the gate's compile surface from cargo's account of the workspace.

    The one derivation (#813, #2455): every task that asks which crates
    the gate compiles, and what kind each one is, reads these.

    Returns:
        One crate per workspace member, in cargo's order.

    """
    meta = metadata(document)
    # The directory is carried because `cargo pgrx test` runs in the
    # crate's own directory rather than taking a `-p`, and a task that
    # re-derived it from the name would be the second derivation this
    # file exists to prevent.
    return [
        Crate(
            name=pkg.name,
            spec=f"{pkg.name}@{pkg.version}",
            majors=tuple(majors(pkg)),
            dir=directory(pkg, meta.root),
            harness=pkg.harness,
        )
        for pkg in members(meta)
    ]


def invariant(
    stub: Path,
    calls: list[dict[str, object]],
    surface: list[Crate],
    mapping: Path = MAPPING,
) -> list[str]:
    """Check the publish stub's pgrx extensions against their crates.

    For the pgrx-extension class, the stub states the majors it builds
    and the canon serves each of them (#1845): one source per
    question — the crate's features say which majors it builds, the
    mapping which the canon serves — held to each other here, before a
    tag, rather than by the release's plan job after one.

    Returns:
        One line per finding, already worded as a remedy.

    """
    return [line for call in calls for line in judged(stub, call, surface, mapping)]


def judged(
    stub: Path, call: dict[str, object], surface: list[Crate], mapping: Path
) -> list[str]:
    """Check one call of publish.yml against the crates it builds.

    Returns:
        One line per finding; those on its inputs alone, where it has any.

    """
    inputs, refused = stated(call)
    if refused:
        return [f"{stub}: {line}" for line in refused]
    built = published(inputs, surface)
    findings: list[str] = []
    listed_majors = inputs.get("pg-majors")
    extension = "pgrx-extension" in items(inputs, "classes")
    if extension and not listed_majors:
        findings.append(
            f"{stub} requests pgrx-extension and states no pg-majors — "
            "the input has no default; state the majors the crate's "
            "pgNN features declare",
        )
    for crate in surface:
        if not crate.majors or crate.name not in built:
            continue
        want = ",".join(str(m) for m in crate.majors)
        if listed_majors and listed_majors.replace(" ", "") != want:
            findings.append(
                f"{crate.spec} declares features for {want} and the stub "
                f"publishes pg-majors: {listed_majors} — the features are what "
                "cargo compiles, so the stub is the one that is wrong",
            )
        if extension:
            findings += served(crate, want, mapping)
    return findings


def served(crate: Crate, want: str, mapping: Path) -> list[str]:
    """Check the canon pins a base image for every major a crate declares.

    The release's own plan, run here: `matrix.py` loads the mapping and
    applies `requested_majors`, so the gate and the release cannot
    disagree about what the canon serves.

    Returns:
        One finding, or none.

    """
    try:
        matrix.pgrx_extension(mapping, want)
    except decoded.UnreadableError as bad:
        return [f"{mapping}: cannot be read ({bad})"]
    except findings.RefusedError as refusal:
        # A mapping that does not decode carries its file as the subject.
        said = f"{refusal.subject}: {refusal}" if refusal.subject else str(refusal)
        refused = (
            f"{crate.spec} declares features for {want}, and the release "
            f"would refuse it: {said} — drop the feature, or pin the "
            "canon at a release that still serves that major"
        )
        return [refused]
    return []
