"""Plan the verification of a repository's declared minimum Rust version.

Org canon — the derivation half of #820. `rust-version` in a Cargo.toml is
a public promise: cargo refuses to resolve the package for a downstream
user on an older toolchain, so raising the real minimum without saying so
breaks builds nobody in this org can see. edtf carried an `msrv:` job as a
required status check before its import, the job vanished on conformance,
and nothing ruled that it should — so the promise went unverified.

WHY A SECOND PINNED TOOLCHAIN AND NOT `cargo msrv verify`. The obvious tool
resolves the declared toolchain through rustup at run time, and the gate's
one hard law is that nothing network-dependent belongs in `ci` (CLAUDE.md).
So the repository pins its MSRV toolchain the way it pins everything else —
a second entry in `rust`, covered by `mise.lock`, checksummed and
attested — and the check compiles at that pin.

WHICH MAKES THE VERSION A FACT IN TWO PLACES, so this compares them rather
than trusting either. `Cargo.toml` stays the source: the promise is read
from cargo's own account of the workspace (`cargo metadata`, which resolves
`rust-version.workspace = true` inheritance), and a declared minimum with
no matching pin is red with a remedy naming both files. The pin is never
the input to the promise — only the thing checked against it. That closes
the failure this exists to prevent, which is not "no check" but "a green
check at the wrong version": bump the pin alone and the promise goes
unverified while the gate stays green.

MATCHING IS PATCH-EXACT, on the zero-padded form. `rust-version = "1.82"`
promises that 1.82.0 builds, so 1.82.0 is what must be pinned and what must
run; verifying at 1.82.1 would be a green answer to a question nobody
asked. Measured while building this: mise publishes rust 1.82.0 and no bare
1.82, so the padding is not a hypothetical — the org's declared form and
the org's pinnable form differ by exactly this.

WHAT IS COMPILED IS WHAT IS PROMISED: every member that publishes, at the
minimum it declares. No switch holds one out (#2676 deleted the one that
did), and a member that does not publish promises nothing (#2953, below).

WHAT THE NUMBER IS, AND NOT ONLY THAT IT IS KEPT (#1850). Every org crate
picked a `rust-version`, none wrote down why, and none had a rule for when
it moves: edtf promised 1.82, a version no supported distribution ships;
release-lab promised 1.97 to crates whose dependencies needed 1.81; and a
dependency raising the real minimum stayed green until a compile happened
to catch it. So the number is derived, never chosen. A publishing
member's `rust-version` is EXACTLY the higher of:

- THE FLOOR, the major.minor of the rustc Debian stable ships, read from
  `mise/rust-floor.toml` in the canon tree. Debian stable because it is one
  number a user can install and it moves on its own schedule, the way
  Postgres majors leave at end of life (#1845); Renovate's deb datasource
  follows the `stable` alias, so the next Debian release arrives as a pull
  request against that file. Ubuntu's LTS ships below what the org's
  dependencies already need, and its versioned `rustc-1.xx` packages make
  "the Ubuntu rustc" ambiguous.
- THE HIGHEST `rust-version` DECLARED by a non-member package the member
  reaches through NORMAL AND BUILD edges of the locked graph — cargo's own
  `resolve`, with the gate's features (CLIPPY_FEATURES) so an optional
  dependency the gate compiles is reached and one it never enables is not.
  Dev edges are not followed, as the compile below follows none: a consumer
  never builds a crate's test harness. Edges are followed by package id,
  so a renamed dependency counts as the package it is, and on every
  target, because a platform-conditional dependency is still part of the
  promise to the users of that platform. A member reached through another
  member contributes that member's dependencies, never its own number.

Exactly, not at most or at least: an inequality is a number someone still
picks, and picking is how the numbers above happened. A crate's own code
never raises it either. Code that needs a newer compiler waits for the
floor or a dependency to move.

EVERY PUBLISHING MEMBER, DECLARING OR NOT (#1909). One that declares no
`rust-version` is a finding naming the number it must declare, since
leaving the field out would otherwise be the one way to publish, make no
promise and pass; inheritance from `[workspace.package]` counts as
declaring, as cargo metadata resolves it.

A MEMBER THAT DOES NOT PUBLISH DECLARES NONE (#2953). A `rust-version` is a
promise to someone who compiles the crate in their own build, on their own
toolchain, and a crate no registry takes has no such person: everyone who
builds it builds a clone, on the toolchain the clone pins. So nothing is
derived for it, it is compiled at no minimum, and declaring one is a
finding. A number there is not harmless. Each distinct one is a toolchain
pinned, locked and installed on every machine and runner, and under
resolver 3 cargo resolves the whole lockfile to the lowest declared.
Measured 2026-12-22 with cargo 1.100.1 on a copy of iiif-server, which
publishes no crate: three members at 1.97 and one at 1.85, and `cargo
update --dry-run` locks to "highest Rust 1.85 compatible versions",
downgrading crc-fast and icu_collections; with none declared it locks to
"highest Rust 1.100.1 compatible versions". Whether a member publishes is
cargo's own `publish` key, read by belt/rust_api.py's `where`. It is no
switch: a crate that sets `publish = false` cannot reach a registry, and
one that publishes cannot set it.

A DEPENDENCY THAT NEEDS MORE THAN IT DECLARES IS NOT TAKEN. The derived
number stays where the declarations put it, and the compile at that number
fails: that red is the rule working, and `compile_failed` says so rather
than letting the remedy read as "raise the promise". The pull request that
brought the dependency stays red until it declares what it needs, the
floor passes it, or another version is chosen. There is no opt-out and no
per-crate override.

MOVING A PROMISE CAN SURFACE NEW CLIPPY FINDINGS. clippy gates some lints
on the declared `rust-version`: raising one past 1.83 turns on
`missing_const_for_fn`, and edtf's conversion to 1.85 (#1883) had to make
five functions `const fn`. Those are fixed in code, never suppressed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import findings, gate_surface, rust_api, rust_task
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    as_str,
    is_strings,
    load_json,
    load_toml,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from belt.gate_surface import Crate

# The floor file's one key, and the shape of a Debian rustc package version
# it holds: an optional epoch, then the upstream major.minor the floor is.
# `1.85.1+dfsg1-1+deb13u1` is Debian 13's; the revision and repack suffix
# say nothing about which compiler it is.
FLOOR_KEY = "debian_stable_rustc"
DEBIAN_RUSTC = re.compile(r"(?:[0-9]+:)?([0-9]+)\.([0-9]+)\.[0-9]+(?:[+~-][^\s]*)?")

# The kinds cargo metadata gives a dependency edge. `null` is a normal
# dependency; a kind outside these is one cargo grew, and following or
# dropping it unseen would change every derived number silently.
FOLLOWED_KINDS = (None, "build")
KNOWN_KINDS = (None, "build", "dev")

# A `rust-version` is a bare partial version — major.minor or
# major.minor.patch — and cargo rejects anything else in the manifest. A
# third shape reaching here means cargo grew one, and a check that guessed
# at it would be verifying a promise it had not read.
VERSION_PARTS = (2, 3)


@dataclass(frozen=True)
class Package:
    """One package, as cargo metadata reports it."""

    name: str
    version: str
    # The declared minimum, "" where the package declares none.
    rust_version: str
    # Cargo's package id, the key of its resolve graph.
    id: str
    # Whether a registry may take it: cargo's `publish` key.
    publishes: bool

    @property
    def spec(self) -> str:
        """The package as cargo's `-p` and every finding name it."""
        return f"{self.name}@{self.version}"

    def order(self) -> tuple[str, str]:
        """Sort key: by name, then version.

        Returns:
            The key.

        """
        return (self.name, self.version)


@dataclass(frozen=True)
class Floor:
    """Debian stable's rustc, as the floor file records it."""

    version: tuple[int, int, int]
    # The package version verbatim, so a finding can name its source.
    debian: str


@dataclass(frozen=True)
class Derived:
    """The rust-version the rule derives for one member, and why."""

    version: tuple[int, int, int]
    # As it is to be written in Cargo.toml.
    written: str
    reason: str


@dataclass(frozen=True)
class Toolchain:
    """One entry of `mise ls rust --json`, as this check reads it."""

    version: str
    active: bool
    installed: bool


@dataclass(frozen=True)
class Inputs:
    """What one workspace's plan is made from."""

    # cargo's account of the whole locked graph, decoded.
    metadata: dict[str, object]
    # `mise ls rust --json`, the bytes mise printed.
    listing: bytes
    # The canon's mise/rust-floor.toml.
    floor: Path
    # The workspace's manifest, each finding's subject (#2011).
    root: str


@dataclass(frozen=True)
class Check:
    """One compile the plan owes: crates at one pinned toolchain.

    `major` is None where the crates compile with the gate's own
    features; a pgrx extension, whose pgNN features contradict each
    other, compiles alone at its major (#813). `harness` is true where
    the crates are cargo-fuzz harnesses, compiled as cargo-fuzz builds
    them and so apart from the rest (#2093, #2930).
    """

    toolchain: str
    specs: tuple[str, ...]
    major: int | None
    harness: bool = False


@dataclass(frozen=True)
class Plan:
    """One workspace's plan: what it compiles."""

    checks: tuple[Check, ...]


@dataclass(frozen=True)
class Apart:
    """The crates, by spec, that do not compile with the rest of their group.

    `majors` is each pgrx extension's major: an extension is compiled
    alone at it. `harnesses` compile together, as cargo-fuzz builds
    them.
    """

    majors: Mapping[str, int]
    harnesses: Collection[str]


def package(raw: object, where: str) -> Package:
    """Decode one package of cargo metadata.

    Returns:
        The package; a null or empty `rust_version` reads as none.

    """
    obj = as_object(raw, where)
    promise = obj.get("rust_version")
    return Package(
        name=as_str(obj.get("name"), f"{where}.name"),
        version=as_str(obj.get("version"), f"{where}.version"),
        rust_version=as_str(promise, f"{where}.rust_version") if promise else "",
        id=as_str(obj.get("id"), f"{where}.id"),
        publishes=rust_api.where(obj.get("publish"), where) != "none",
    )


def packages_of(doc: Mapping[str, object]) -> list[Package]:
    """Decode every package cargo metadata reports, member or not.

    Returns:
        The packages, in the order cargo reported them.

    """
    listed = as_array(doc.get("packages") or [], "packages")
    return [package(raw, f"packages[{index}]") for index, raw in enumerate(listed)]


def toolchains(listing: object) -> list[Toolchain]:
    """Decode `mise ls rust --json` into its entries.

    The fields are read as the check always read them: `active` and
    `installed` by truth, `version` as text.

    Returns:
        The entries, in listing order.

    """
    out: list[Toolchain] = []
    for index, item in enumerate(as_array(listing, "the listing")):
        raw = as_object(item, f"listing[{index}]")
        out.append(
            Toolchain(
                version=str(raw.get("version", "")),
                active=bool(raw.get("active")),
                installed=bool(raw.get("installed")),
            )
        )
    return out


def digits(text: str) -> bool:
    """Say whether text is a run of ASCII digits.

    `str.isdecimal` alone also accepts `٣` and the other non-ASCII
    decimal digits, and no version spells one (#1555: `1.2.²` passed
    `isdigit` and `int()` raised ValueError).

    Returns:
        True for one or more of 0-9 and nothing else.

    """
    return text.isascii() and text.isdecimal()


def parse_version(raw: str) -> tuple[int, int, int] | None:
    """Read a bare version into its zero-padded parts.

    Returns:
        The three components, or None when this is not a bare version —
        a rustup channel name (`nightly-2026-07-20`), a range, a suffix.

    """
    parts = raw.strip().split(".")
    if len(parts) not in VERSION_PARTS or not all(digits(p) for p in parts):
        return None
    major, minor, *patch = (int(part) for part in parts)
    return (major, minor, patch[0] if patch else 0)


def show(version: tuple[int, int, int]) -> str:
    """Write a version back out in the form a pin takes.

    Returns:
        The zero-padded three-component string.

    """
    return ".".join(str(part) for part in version)


def members(metadata: object) -> list[Package]:
    """Take cargo's own account of which packages are workspace members.

    Returns:
        The member packages, in the order cargo reported them.

    Raises:
        UndecodableError: the document is not that shape, naming where.

    """
    doc = as_object(metadata, "cargo metadata")
    listed = doc.get("workspace_members") or []
    if not is_strings(listed):
        raise UndecodableError("workspace_members is not a list of strings")
    ids = set(listed)
    return [pkg for pkg in packages_of(doc) if pkg.id in ids]


def read_floor(source: bytes) -> Floor:
    """Read Debian stable's rustc from the floor file.

    Returns:
        The floor: the package's major.minor, zero-padded, and the
        package version as recorded.

    Raises:
        UndecodableError: the file is not TOML, lacks the key, or holds
            a version that is not a Debian rustc package's.

    """
    debian = as_str(load_toml(source).get(FLOOR_KEY), FLOOR_KEY)
    match = DEBIAN_RUSTC.fullmatch(debian)
    if match is None:
        raise UndecodableError(
            f'{FLOOR_KEY} = "{debian}" is not a Debian rustc package version'
        )
    return Floor((int(match.group(1)), int(match.group(2)), 0), debian)


def followed(dep: dict[str, object], where: str) -> bool:
    """Say whether one resolve edge is part of the promise.

    Returns:
        True when any of its kinds is normal or build, on any target.

    Raises:
        UndecodableError: the edge carries no kinds, or one cargo did not
            have when this was written.

    """
    listed = as_array(dep.get("dep_kinds"), f"{where}.dep_kinds")
    if not listed:
        raise UndecodableError(f"{where}.dep_kinds is empty")
    kinds = [
        as_object(raw, f"{where}.dep_kinds[{index}]").get("kind")
        for index, raw in enumerate(listed)
    ]
    for index, kind in enumerate(kinds):
        if kind not in KNOWN_KINDS:
            raise UndecodableError(
                f"{where}.dep_kinds[{index}].kind {kind!r} is not one this reads"
            )
    return any(kind in FOLLOWED_KINDS for kind in kinds)


def graph(metadata: object) -> tuple[dict[str, Package], dict[str, list[str]]]:
    """Read every package and the normal and build edges between them.

    Returns:
        Each package by id, and each package id mapped to the ids its
        normal and build dependencies resolve to.

    Raises:
        UndecodableError: the document is not that shape, naming where —
            including a document with no resolve graph, which is what
            `cargo metadata --no-deps` gives.

    """
    doc = as_object(metadata, "cargo metadata")
    packages = {pkg.id: pkg for pkg in packages_of(doc)}
    resolve = doc.get("resolve")
    if resolve is None:
        raise UndecodableError(
            "no resolve graph: the dependencies were not read (--no-deps?)"
        )
    edges: dict[str, list[str]] = {}
    nodes = as_array(as_object(resolve, "resolve").get("nodes"), "resolve.nodes")
    for index, raw in enumerate(nodes):
        where = f"resolve.nodes[{index}]"
        node = as_object(raw, where)
        out = edges.setdefault(as_str(node.get("id"), f"{where}.id"), [])
        for at, dep_raw in enumerate(as_array(node.get("deps"), f"{where}.deps")):
            dep = as_object(dep_raw, f"{where}.deps[{at}]")
            if followed(dep, f"{where}.deps[{at}]"):
                out.append(as_str(dep.get("pkg"), f"{where}.deps[{at}].pkg"))
    return packages, edges


def reached(start: str, edges: dict[str, list[str]]) -> set[str]:
    """Walk the normal and build edges out of one package.

    Returns:
        Every package id reachable from start, start itself excluded.

    """
    seen: set[str] = set()
    todo = [start]
    while todo:
        for dep in edges.get(todo.pop(), []):
            if dep not in seen and dep != start:
                seen.add(dep)
                todo.append(dep)
    return seen


def derive(
    start: str,
    packages: dict[str, Package],
    edges: dict[str, list[str]],
    floor: Floor,
) -> Derived:
    """Derive one member's rust-version from the floor and its graph.

    `packages` holds the non-member packages only: a member reached
    through another contributes its dependencies, never its own number.

    Returns:
        The higher of the floor and the highest rust-version a non-member
        package reached through normal and build edges declares; the
        floor where they tie, since it holds the number regardless.

    Raises:
        UndecodableError: a reached package declares a rust-version that
            is not a bare version, which cargo would not have accepted.

    """
    best: Package | None = None
    best_version = floor.version
    # Walked in name order so that, of two dependencies declaring the same
    # highest number, the one named is the same on every run.
    for pkg in sorted(
        (packages[dep] for dep in reached(start, edges) if dep in packages),
        key=Package.order,
    ):
        if not pkg.rust_version:
            continue
        version = parse_version(pkg.rust_version)
        if version is None:
            raise UndecodableError(
                f"{pkg.name} {pkg.version} declares rust-version "
                f'"{pkg.rust_version}", which is not a bare version'
            )
        # Strictly above: where a dependency ties the floor, the floor
        # holds the number regardless of it.
        if version > best_version:
            best, best_version = pkg, version
    if best is None:
        return Derived(
            floor.version,
            f"{floor.version[0]}.{floor.version[1]}",
            f"the floor: Debian stable's rustc is {floor.debian}",
        )
    return Derived(
        best_version, best.rust_version, f"`{best.name} {best.version}` requires it"
    )


def derivations(
    metadata: object,
    workspace: list[Package],
    floor: Floor,
) -> list[str]:
    """Hold every workspace member to what the rule has it declare.

    A member that publishes declares the derived number, and leaving the
    field out is not a way to make no promise (#1909). A member that does
    not publish has nobody to promise one to and declares none (#2953).

    Returns:
        One line per publishing member whose rust-version differs from
        the one the rule derives, or that declares none, naming the
        derived number and why; and one per member that declares a
        rust-version and does not publish. An UndecodableError from the
        graph or a reached declaration passes through.

    """
    packages, edges = graph(metadata)
    ours = {pkg.id for pkg in workspace}
    outside = {i: p for i, p in packages.items() if i not in ours}
    found: list[str] = []
    for pkg in workspace:
        if not pkg.publishes:
            if pkg.rust_version:
                found.append(
                    f"{pkg.spec} declares rust-version {pkg.rust_version} and does "
                    "not publish: it promises a minimum to nobody; remove the line",
                )
            continue
        want = derive(pkg.id, outside, edges, floor)
        if parse_version(pkg.rust_version) != want.version:
            said = (
                f"declares rust-version {pkg.rust_version}"
                if pkg.rust_version
                else "declares no rust-version"
            )
            found.append(
                f"{pkg.spec} {said}; the rule derives {want.written}: {want.reason}",
            )
    return found


def promises(
    packages: list[Package],
) -> tuple[dict[tuple[int, int, int], list[str]], list[str]]:
    """Group the members that publish by the minimum each promises.

    A member that does not publish promises none (#2953): what it
    declares is `derivations`' finding, and is never compiled at.

    Returns:
        The members to check per declared minimum, and one line per
        member whose declaration this cannot compare.

    """
    groups: dict[tuple[int, int, int], list[str]] = {}
    unreadable: list[str] = []
    for pkg in packages:
        promise = pkg.rust_version
        if not (pkg.publishes and promise):
            continue
        version = parse_version(promise)
        if version is None:
            unreadable.append(
                f'{pkg.spec} declares rust-version = "{promise}", which is not a '
                "bare version this check can pin a toolchain to",
            )
            continue
        groups.setdefault(version, []).append(pkg.spec)
    return groups, unreadable


def pins(
    listing: list[Toolchain],
) -> tuple[dict[tuple[int, int, int], str], list[str]]:
    """Read the rust toolchains this repository's config actually pins.

    Only ACTIVE entries count. `mise ls` reports every version installed on
    the machine, and a toolchain somebody installed by hand is not a pin:
    it would pass locally and be absent in CI, which is the divergence the
    belt exists to prevent.

    Returns:
        Each pinned bare version mapped to the string that names it, and
        the pinned versions that are declared but not installed.

    """
    pinned: dict[tuple[int, int, int], str] = {}
    absent: list[str] = []
    for entry in listing:
        if not entry.active:
            continue
        raw = entry.version
        version = parse_version(raw)
        if version is None:
            continue
        if entry.installed:
            pinned[version] = raw
        else:
            absent.append(raw)
    return pinned, absent


def remedy(
    version: tuple[int, int, int],
    specs: list[str],
    pinned: list[str],
) -> list[str]:
    """Say what disagrees and name both files it lives in.

    Returns:
        The lines of the finding, already indented for the caller.

    """
    have = ", ".join(sorted(pinned)) if pinned else "no bare version at all"
    want = show(version)
    return [
        f"Cargo.toml promises rust-version {want}: {', '.join(specs)}",
        f"mise.toml pins rust: {have}",
        "  add the MSRV toolchain beside the stable pin:",
        f"    {rust_task.toolchain_pin(want)}",
        "  or change Cargo.toml's rust-version to the version this repo pins —",
        "  whichever is edited, the two must name the same toolchain",
    ]


def rule_remedy() -> list[str]:
    """Say how a promise that differs from the rule is mended.

    Returns:
        The lines after the findings.

    """
    return [
        "declare each rust-version in Cargo.toml as exactly the number",
        "derived, a crate declaring none included, and the MSRV pin in",
        "mise.toml to match it",
        "declare none for a crate that does not publish (publish = false)",
        "the number is derived, never chosen: the higher of Debian stable's",
        "rustc (mise/rust-floor.toml in the canon) and the highest",
        "rust-version the crate's normal and build dependencies declare;",
        "a crate's own code never raises it",
        "raising it past 1.83 turns on clippy's MSRV-gated lints",
        "(missing_const_for_fn): fix what they find in code, never suppress",
    ]


def compile_failed(root: str, toolchain: str, specs: Sequence[str]) -> None:
    """Say what a red compile at the derived number means.

    The check above has already held each promise to the derived number,
    so the toolchain that failed IS that number. Raising the promise is
    the remedy a reader reaches for, and the one the rule refuses.
    `root` is the workspace's manifest, the finding's subject (#2011).
    """
    findings.finding(
        root,
        f"{' '.join(specs)} failed to compile at {toolchain},",
        [
            "the rust-version the rule derives",
            "the crate may not raise it: the number is the higher of Debian",
            "stable's rustc and the highest rust-version its normal and build",
            "dependencies declare, and its own code never moves it",
            "a dependency that fails to compile here declares less than it",
            "needs, and is held back: keep the version it replaced, or choose",
            "another, until it declares what it needs or the floor passes it",
        ],
    )


def read_inputs(inputs: Inputs) -> tuple[list[Package], list[Toolchain]]:
    """Decode the workspace's members and `mise ls rust`'s listing.

    Returns:
        The workspace's members and the toolchain entries.

    Raises:
        findings.RefusedError: a document was refused, saying which and
            why.

    """
    try:
        listing = load_json(inputs.listing)
    except UndecodableError as bad:
        raise findings.RefusedError(
            "`mise ls rust` did not give JSON", [str(bad)]
        ) from bad
    try:
        workspace = members(inputs.metadata)
    except UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject="cargo metadata") from bad
    try:
        return workspace, toolchains(listing)
    except UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject="`mise ls rust`") from bad


def rule(
    metadata: object,
    workspace: list[Package],
    floor_file: Path,
    root: str,
) -> None:
    """Hold every workspace member to what the rule has it declare.

    `root` is the workspace's manifest, the finding's subject (#2011).

    Raises:
        findings.RefusedError: a publishing member declares no number or
            another one, or a member that does not publish declares one,
            every such member named, or an input could not be read.

    """
    try:
        floor = read_floor(floor_file.read_bytes())
    except (OSError, UndecodableError) as bad:
        subject = f"the floor file {floor_file}"
        raise findings.RefusedError(str(bad), subject=subject) from bad
    try:
        found = derivations(metadata, workspace, floor)
    except UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject="cargo metadata") from bad
    if found:
        raise findings.RefusedError(
            "a minimum is undeclared or differs from the one the rule derives",
            [*found, *rule_remedy()],
            subject=root,
        )


def checks(inputs: Inputs, extensions: Sequence[tuple[Crate, int]]) -> Plan:
    """Plan one workspace's checks (#2444).

    `extensions` is each pgrx extension at the major it is built at
    (belt/pgrx_env.py).

    Returns:
        The plan.

    Raises:
        findings.RefusedError: a declared minimum this check cannot
            compare, named; a document, the rule or the pins refuse
            through their own.

    """
    workspace, pinned_toolchains = read_inputs(inputs)
    groups, unreadable = promises(workspace)
    if unreadable:
        raise findings.RefusedError(
            "a declared minimum this check cannot compare",
            unreadable,
            subject=inputs.root,
        )
    rule(inputs.metadata, workspace, inputs.floor, inputs.root)
    majors = {crate.spec: major for crate, major in extensions}
    harnesses = {
        crate.spec for crate in gate_surface.surface(inputs.metadata) if crate.harness
    }
    return plan(groups, pinned_toolchains, Apart(majors, harnesses), inputs.root)


def plan(
    groups: dict[tuple[int, int, int], list[str]],
    pinned_toolchains: list[Toolchain],
    apart: Apart,
    root: str,
) -> Plan:
    """Plan one check per declared minimum, or name the pins that disagree.

    What `apart` does not name is compiled in one check per minimum, with
    the gate's own features.

    Returns:
        The plan: the checks, by minimum.

    Raises:
        findings.RefusedError: a minimum's toolchain is not pinned, with
            the remedy.

    """
    pinned, absent = pins(pinned_toolchains)
    planned: list[Check] = []
    found: list[str] = []
    for version, specs in sorted(groups.items()):
        toolchain = pinned.get(version)
        if toolchain is None:
            found.extend(remedy(version, specs, [*pinned.values(), *absent]))
            continue
        together = [spec for spec in specs if spec not in apart.majors]
        plain = tuple(spec for spec in together if spec not in apart.harnesses)
        if plain:
            planned.append(Check(toolchain, plain, None))
        harnesses = tuple(spec for spec in together if spec in apart.harnesses)
        if harnesses:
            planned.append(Check(toolchain, harnesses, None, harness=True))
        planned.extend(
            Check(toolchain, (spec,), apart.majors[spec])
            for spec in specs
            if spec in apart.majors
        )
    if found:
        if absent:
            found.append(f"({', '.join(absent)} is pinned but not installed)")
        raise findings.RefusedError(
            "the declared minimum and the pinned toolchain disagree",
            found,
            subject=root,
        )
    return Plan(tuple(planned))
