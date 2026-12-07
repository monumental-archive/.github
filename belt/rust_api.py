"""The crates whose public API the belt can judge, from cargo (#1906).

Imported by the two commands that judge a Rust API: `audit:semver`
(belt/semver_audit.py, against the registry) and `break:check`
(belt/break_check.py, a pull request against its base). One
derivation, so the two can never judge different populations.

`population(document)` takes cargo's `metadata --no-deps --format-version
1` document and gives one `Member` per workspace member, in cargo's
order:

- `where`: where it may be published, as cargo resolved it: `any`
  (`null`, or a list naming crates.io as `crates-io`), `none` (`[]`,
  which is `publish = false`), or the registries it names,
  comma-joined;
- `library`: a target is of a kind cargo-semver-checks itself checks
  (v0.51.0, `is_lib_like_checkable_target`): lib, rlib, dylib, cdylib
  or staticlib. A bin-only crate is not one, and neither is a
  proc-macro crate;
- `majors`: the Postgres majors a pgrx crate declares, from
  belt/gate_surface.py, the belt's one derivation of which crates are
  pgrx; none for an ordinary crate.

The members are gate_surface.py's: a workspace member with a name and
a version. A field of the wrong shape is refused by name through
`decoded`'s readers, never read as a workspace with no crates.

Imported, never run; stdlib only.
"""

from __future__ import annotations

from dataclasses import dataclass

from belt import decoded, gate_surface

# What cargo-semver-checks counts as a library target.
LIBRARY = frozenset({"lib", "rlib", "dylib", "cdylib", "staticlib"})
CRATES_IO = "crates-io"


@dataclass(frozen=True)
class Member:
    """One workspace member, as the judges read it."""

    name: str
    where: str
    library: bool
    majors: tuple[int, ...]


def where(value: object, at: str) -> str:
    """Read where a member may be published, from cargo's `publish`.

    Returns:
        `any`, `none`, or the registries it names, comma-joined.

    """
    if value is None:
        return "any"
    registries = [
        decoded.as_str(item, f"{at}.publish[{index}]")
        for index, item in enumerate(decoded.as_array(value, f"{at}.publish"))
    ]
    if not registries:
        return "none"
    if CRATES_IO in registries:
        return "any"
    return ",".join(registries)


def library(value: object, at: str) -> bool:
    """Say whether a member has a target cargo-semver-checks checks.

    Returns:
        True when any target's kind is a library kind.

    """
    for index, target in enumerate(decoded.as_array(value, f"{at}.targets")):
        here = f"{at}.targets[{index}]"
        kinds = decoded.as_object(target, here).get("kind")
        named = (
            decoded.as_str(kind, f"{here}.kind[{n}]")
            for n, kind in enumerate(decoded.as_array(kinds, f"{here}.kind"))
        )
        if any(kind in LIBRARY for kind in named):
            return True
    return False


def population(document: object) -> list[Member]:
    """Derive every workspace member the judges read.

    A field that is not the shape cargo prints raises `decoded`'s
    UndecodableError, naming it.

    Returns:
        One member per workspace member, in cargo's order.

    """
    raw = decoded.as_object(document, "the metadata")
    meta = gate_surface.metadata(raw)
    kept = {pkg.id for pkg in gate_surface.members(meta)}
    members: list[Member] = []
    for index, value in enumerate(decoded.as_array(raw.get("packages"), "packages")):
        at = f"packages[{index}]"
        package = gate_surface.package(value)
        if package.id not in kept:
            continue
        fields = gate_surface.mapped(value)
        members.append(
            Member(
                name=package.name,
                where=where(fields.get("publish"), at),
                library=library(fields.get("targets", []), at),
                majors=tuple(gate_surface.majors(package)),
            )
        )
    return members
