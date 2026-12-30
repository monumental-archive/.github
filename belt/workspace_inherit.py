"""Prove every [workspace.package] key reaches at least one member.

Org canon — #863. `[workspace.package]` inheritance is opt-in per member
AND per key: a key declared at the workspace root is inert until a member
writes `<key>.workspace = true`, and an inert key is policy with no
reader. Found by running #820's `lint:msrv` against release-lab, which
reported "no crate declares rust-version, skipped" against a root
manifest whose line 26 says `rust-version = "1.97"`. Both halves of the
comment written beside that line were false: no consumer read an MSRV
from any lab crate, and clippy's `incompatible_msrv` had no version to
compare against, so that lint had been silently inert on every gate run
since it was written.

The failure is the #687/#813 shape — not a check that went red, a check
that could not fire. It is invisible to every lint that reads the
manifest TEXT, which is why this one reads cargo's account of the
RESOLVED packages instead: the same source #820's msrv_plan.py reads, and
what every consumer of the manifest actually sees.

The rule is minimal and fail-closed: a key NO member takes is red. Not
"every member takes every key" — a workspace legitimately declares a key
only some members want, and release-lab keeps `description` per crate on
purpose. A key nobody takes is dead in a way a partly-taken key is not.

Usage:
  belt workspace-inherit

The command is lint:workspace-inherit's whole body (#2706): no tracked
Cargo.toml is its skip, and cargo not pinned is red by name, before any
root is derived.

Runs once per workspace in the tree (#2004): the roots are
belt/rust_workspaces.py's `resolved()`, and for each root `R` this runs
`cargo fetch --locked --manifest-path R`, then reads cargo's account of
`R` (belt/cargo_workspace.py's `workspace`, #2455), then the declared
keys from the root manifest cargo names for `R`. Every root is judged
even when an earlier one is red, and each line names its root: the root
workspace alone left a second one's `[workspace.package]` unread.
"""

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    findings,
    pinned,
    rust_workspaces,
    selections,
    workflow_command,
)
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    as_path,
    as_str,
    is_strings,
    lines,
    shown_text,
    toml_file,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from pathlib import Path

TASK = "lint:workspace-inherit"

# The [workspace.package] keys cargo reports per package, and the field
# each is reported under.
REPORTED = {
    "authors": "authors",
    "categories": "categories",
    "description": "description",
    "documentation": "documentation",
    "edition": "edition",
    "homepage": "homepage",
    "keywords": "keywords",
    "license": "license",
    "license-file": "license_file",
    "readme": "readme",
    "repository": "repository",
    "rust-version": "rust_version",
    "version": "version",
}

# Keys whose value is a PATH. Cargo REBASES one on inheritance, so the
# member reports a different string for the same file and comparing the
# two as values is wrong. Both spellings are handled the same way rather
# than only the one measured, because the comparison below tries value
# equality first: a key cargo does not rebase still matches verbatim, so
# covering both costs nothing and guessing which is which costs a red.
PATH_KEYS = ("readme", "license-file")

# Keys a verdict cannot be reached on, and the reason is cargo's account
# rather than this script's reach. Named rather than omitted, because a
# key that silently passes is the failure class this exists to close.
#
#   exclude, include — cargo reports neither per package.
#   publish — the declared value appears NOWHERE in the account: a
#     declared false comes back `[]` and a declared true comes back
#     `None`, and a member declaring its own false reports
#     exactly what an inheriting one reports. Undecidable in BOTH
#     directions, so it is reported unjudged rather than given a verdict
#     that would be right by luck.
UNRESOLVABLE = {
    "exclude": "cargo reports no per-package value",
    "include": "cargo reports no per-package value",
    "publish": "an inherited and an own `publish` are the same in cargo's account",
}

# HOW A DECLARED VALUE COMES BACK, measured 2026-08-24 against a real
# two-member workspace built for this — one member inheriting every key,
# one inheriting none:
#
#   version, edition, rust-version, license, repository, authors,
#   keywords, categories, homepage, documentation, description
#       verbatim. A member taking none reports its own value, `None`, or
#       `[]` for the list-valued ones — so "every member reports null"
#       is NOT the test; equality against the declaration is.
#   a readme naming a path
#       rebased per member: `../../README.md` from `crates/taker/`.
#       Value equality would call release-lab's readme taken by
#       nobody, a false RED on a key all four of its members do take.
#   a readme declared true
#       the discovered path; the declared bool appears nowhere.
#   a readme declared false
#       `None` — which is what a member taking nothing reports too.
#
# So "inherited" is not one equality. It is: cargo reports, for this
# member, whatever the workspace's declaration RESOLVES to for that
# member.
#
# The one limit worth stating: a member that declares the same value
# LITERALLY is indistinguishable from one that inherits it, because
# cargo's account carries no provenance. That direction is safe — the
# declared value does reach that package, and the remedy would be a
# no-op — and the alternative is reading the member's manifest text,
# which is what made this class invisible in the first place.


@dataclass(frozen=True)
class Member:
    """One workspace member, as cargo metadata reports it."""

    name: str
    manifest_path: Path
    # Each REPORTED field cargo gives for this package, None where absent:
    # opaque values, only ever compared with a declaration.
    reported: dict[str, object]


def read_member(raw: dict[str, object], where: str) -> Member:
    """Decode one package of cargo metadata into a member.

    Returns:
        The member. A package whose name is not a string, or whose
        manifest_path no path, is refused by `decoded`'s readers,
        naming where.

    """
    return Member(
        name=as_str(raw.get("name"), f"{where}.name"),
        manifest_path=as_path(raw.get("manifest_path"), f"{where}.manifest_path"),
        reported={field: raw.get(field) for field in REPORTED.values()},
    )


class Finding(NamedTuple):
    """A declared key that reaches no member of the workspace."""

    key: str
    declared: object
    takers: list[str]


def workspace_package(root: Path) -> dict[str, object]:
    """Read the [workspace.package] table of a workspace root manifest.

    Returns:
        The declared table, empty when the manifest declares none.

    Raises:
        findings.RefusedError: the manifest is unreadable.

    """
    manifest = root / "Cargo.toml"
    try:
        doc = toml_file(manifest)
        workspace = as_object(doc.get("workspace", {}), "workspace")
        return as_object(workspace.get("package", {}), "workspace.package")
    except UndecodableError as exc:
        raise findings.RefusedError(
            f"unreadable ({exc})", subject=str(manifest)
        ) from exc


def same_file(declared: str, reported: str, root: Path, manifest: Path) -> bool:
    """Test whether a rebased path still names the file the workspace did.

    Normalised rather than resolved: this answers a question about two
    declarations, not about what is on the disk, and a check that reads
    the filesystem would give a different verdict for a path that has not
    been created yet.

    Returns:
        True when both spellings name one path.

    """
    at_root = os.path.normpath(root / declared)
    at_member = os.path.normpath(manifest.parent / reported)
    return at_root == at_member


def inherits(key: str, declared: object, package: Member, root: Path) -> bool | None:
    """Test whether one package takes the workspace's declaration of a key.

    Returns:
        True when cargo reports for this package what the declaration
        resolves to, False when it reports something else, and None when
        the two are indistinguishable in cargo's account.

    """
    reported = package.reported[REPORTED[key]]
    if reported == declared:
        return True
    if key == "readme" and declared is False:
        return None
    if key == "readme" and declared is True:
        return reported is not None
    if key in PATH_KEYS and isinstance(declared, str) and isinstance(reported, str):
        return same_file(declared, reported, root, package.manifest_path)
    return False


def judge(
    table: dict[str, object],
    members: list[Member],
    root: Path,
    report: list[str],
) -> list[Finding]:
    """Measure every declared key against what the members actually take.

    Returns:
        One finding per key no member takes, in declared order.

    """
    found: list[Finding] = []
    for key, declared in table.items():
        if key in UNRESOLVABLE:
            report.append(f"{key}: {UNRESOLVABLE[key]}")
            continue
        if key not in REPORTED:
            report.append(f"{key}: not a key cargo reports per package")
            continue
        verdicts = [inherits(key, declared, m, root) for m in members]
        if any(v is True for v in verdicts):
            continue
        if any(v is None for v in verdicts):
            report.append(f"{key}: its declared value is not decidable per member")
            continue
        found.append(Finding(key, declared, [m.name for m in members]))
    return found


def explain(found: list[Finding], root: Path) -> list[str]:
    """Name the inert keys and the one line that fixes each.

    Returns:
        The finding's detail lines.

    """
    lines = [""]
    for key, declared, takers in found:
        lines += [
            f"{key} = {declared!r} is declared and inherited by no member",
            f"      could take it: {', '.join(takers)}",
            f"      add `{key}.workspace = true`",
        ]
    return [
        *lines,
        "",
        f"Declared in {root}/Cargo.toml under [workspace.package].",
        "Inheritance is opt-in per member AND per key, so a key nobody takes",
        "reaches no consumer and no tool — release-lab's `rust-version` left",
        "clippy's incompatible_msrv with nothing to check against (#863).",
        "A key only SOME members want is fine and is not reported here; this",
        "is the one nobody wants.",
    ]


def metadata(document: object) -> tuple[Path, list[Member]]:
    """Decode the cargo metadata document this check reads.

    Returns:
        The workspace root, and every package that is a workspace member.

    Raises:
        UndecodableError: the document is not that shape, naming where.

    """
    data = as_object(document, "the document")
    root = as_path(data.get("workspace_root"), "workspace_root")
    listed = data.get("workspace_members", [])
    if not is_strings(listed):
        raise UndecodableError("workspace_members is not a list of strings")
    ids = set(listed)
    members: list[Member] = []
    packages = as_array(data.get("packages", []), "packages")
    for index, package in enumerate(packages):
        where = f"packages[{index}]"
        raw = as_object(package, where)
        package_id = raw.get("id")
        if isinstance(package_id, str) and package_id in ids:
            members.append(read_member(raw, where))
    return root, members


def check(document: object, where: str) -> None:
    """Run the check over one workspace's cargo metadata document.

    `where` is the root manifest the document is cargo's account of,
    as the task named it; every line this prints names it.

    Raises:
        findings.RefusedError: the document or the root manifest does not
            read, a declared table has no member to inherit it, or a key
            reaches no member.

    """
    try:
        root, members = metadata(document)
    except UndecodableError as exc:
        raise findings.RefusedError(
            f"cargo metadata is unreadable ({exc})", subject=where
        ) from exc

    table = workspace_package(root)
    if not table:
        skipped("no [workspace.package] table", subject=where)
        return

    if not members:
        raise findings.RefusedError(
            "[workspace.package] is declared and cargo "
            "metadata names no workspace member to inherit it",
            subject=where,
        )

    report: list[str] = []
    found = judge(table, members, root, report)
    for line in report:
        workflow_command.say(f"{TASK}: {where}: unjudged — {line}", stream=sys.stderr)

    counted = len(table)
    noun = "key" if counted == 1 else "keys"
    if found:
        raise findings.RefusedError(
            f"{len(found)} of {counted} [workspace.package] {noun} reach no member",
            explain(found, root),
            subject=where,
        )
    workflow_command.say(
        f"{TASK}: {where}: {counted} [workspace.package] {noun}, "
        f"every one inherited by a member of {len(members)}"
    )


def account(manifest: str) -> object:
    """Fetch one workspace's dependencies and read cargo's account of it.

    A refused read is cargo's own stderr, as cargo wrote it, then the
    refusal (#2455, #2690): the read is belt/cargo_workspace.py's,
    which knows no root, so its refusal is raised again on this one.

    Returns:
        The decoded document.

    Raises:
        findings.RefusedError: the fetch failed, carrying cargo's text,
            or cargo_workspace's read refused.

    """
    path = ["--manifest-path", manifest]
    done = subprocess.run(
        [pinned.toolchain("cargo"), "fetch", "--locked", *path],
        capture_output=True,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            "cargo fetch failed",
            lines(shown_text(done.stderr).strip()),
            subject=manifest,
        )
    try:
        return cargo_workspace.workspace(path)
    except findings.RefusedError as refused:
        raise findings.RefusedError(
            str(refused), refused.detail, subject=manifest, status=refused.status
        ) from refused


def main(argv: list[str]) -> int:
    """Run the check once per workspace root, past a red one.

    A red root's refusal is written here and the next root still runs;
    the launcher reds a task that wrote a finding (#2280). Roots that
    cannot be derived end the command there too, with
    belt/rust_workspaces.py's refusals.

    Returns:
        0: a red root is its finding.

    """
    argparse.ArgumentParser(
        prog="belt workspace-inherit",
        description="Run the check once per workspace root, past a red one",
    ).parse_args(argv)
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    for manifest in rust_workspaces.resolved():
        try:
            check(account(manifest), manifest)
        except findings.RefusedError as refused:
            refused.write()
    return 0
