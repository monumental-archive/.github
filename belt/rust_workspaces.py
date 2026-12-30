"""Derive the tree's Rust workspaces, one root per workspace (#2004).

The belt decides a repository has Rust from its tracked `Cargo.toml`
files, and took the crates to check from the root workspace alone, so a
tracked crate that is its own workspace was never
formatted or linted. This is the one answer to "which workspaces are in
this tree", and every task that runs cargo loops over it.

- `resolved()`: each tracked manifest outside `vendor/`
  (belt/selections.py's `cargo-manifests`, #1986, #2295), resolved
  with `cargo locate-project --workspace`, as the distinct workspace
  roots relative to `git rev-parse --show-toplevel`, for each helper
  that loops over the roots (lint:msrv, #2011; lint:deny, audit:deny,
  audit:std-replacements and lint:workspace-inherit). Both sides
  are resolved physically, so `/tmp` and `/private/tmp` agree. The
  root `Cargo.toml` comes first when there is one, the rest sorted.
- `rustflags(environ, harness=...)`: what one crate's cargo call adds to
  its environment (#2093). A cargo-fuzz harness (gate_surface.py's
  `Crate.harness`) is built as cargo-fuzz builds it, with `--cfg
  fuzzing`; every other crate is unchanged.

Two refusals, both red, one for every manifest that has it, raised
together as one `ExceptionGroup` once every manifest is asked (#2706):

- `cargo locate-project` fails for a manifest: cargo's own text;
- a manifest resolves to a root that is not one of the tracked manifests
  (a crate with no `[workspace]` table, inside a tree nested in
  another's workspace, #1290): `<manifest> belongs to a workspace
  outside this tree: <root>`, with the remedy.

A git that cannot name the tree or list its manifests raises
`tracked.GitUnanswerableError`, which belt/launcher.py reports as one
finding in git's own words (#2453).

stdlib only.
"""

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, pinned, selections, tracked

if TYPE_CHECKING:
    from collections.abc import Mapping

TOP_MANIFEST = "Cargo.toml"

REMEDY = "give it its own [workspace] table, or make it a member of a tracked workspace"

# What cargo-fuzz adds to every build of the crate it runs (#2093), and
# the two variables cargo reads rustc's flags from: the encoded one,
# whose arguments are split by SEPARATOR, wins whenever it is set.
FUZZ_CFG = ("--cfg", "fuzzing")
PLAIN = "RUSTFLAGS"
ENCODED = "CARGO_ENCODED_RUSTFLAGS"
SEPARATOR = "\x1f"


def toplevel() -> Path:
    """Name the working tree's top, resolved physically.

    Returns:
        The top directory.

    """
    named = tracked.answer("name the tree", ["rev-parse", "--show-toplevel"])
    return Path(os.fsdecode(named).strip()).resolve()


def locate(manifest: str) -> Path:
    """Ask cargo for the workspace root manifest of one manifest.

    Returns:
        The root manifest, resolved physically.

    Raises:
        findings.RefusedError: cargo refused, carrying cargo's text, or
            printed what names no path.

    """
    done = subprocess.run(
        [
            pinned.toolchain("cargo"),
            "locate-project",
            "--workspace",
            "--manifest-path",
            manifest,
            "--message-format",
            "plain",
        ],
        capture_output=True,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"cargo locate-project failed for {manifest}",
            decoded.lines(decoded.shown_text(done.stderr + done.stdout).strip()),
        )
    try:
        root = decoded.as_path(decoded.load_text(done.stdout).strip(), "its answer")
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            f"cargo locate-project names no root for {manifest}", [str(bad)]
        ) from bad
    return root.resolve()


def ordered(found: set[str]) -> list[str]:
    """Put the top manifest first and the rest sorted.

    Returns:
        The roots in the order every caller runs them.

    """
    rest = sorted(found - {TOP_MANIFEST})
    return [TOP_MANIFEST, *rest] if TOP_MANIFEST in found else rest


def placed(manifest: str, known: set[Path], top: Path) -> str:
    """Name one manifest's workspace root, one of the tree's.

    Returns:
        The root, relative to `top`.

    Raises:
        findings.RefusedError: cargo refused, or the root is outside the
            tree.

    """
    root = locate(manifest)
    if root not in known or not root.is_relative_to(top):
        raise findings.RefusedError(
            f"{manifest} belongs to a workspace outside this tree: {root}", [REMEDY]
        )
    return root.relative_to(top).as_posix()


def resolved() -> list[str]:
    """Derive the distinct workspace roots of the tracked manifests.

    Every manifest is asked, so each one that cannot be placed has its
    refusal. Cargo itself is asked for first: in a repository that pins
    none, belt/pinned.py's one refusal, and never a skip or one for each
    manifest.

    Returns:
        The roots, relative to the tree's top, in `ordered`'s order.

    Raises:
        ExceptionGroup: a manifest could not be placed; one
            `findings.RefusedError` per such manifest, in their order.

    """
    pinned.toolchain("cargo")
    top = toplevel()
    manifests = selections.selected("cargo-manifests")
    known = {Path(m).resolve() for m in manifests}
    roots: set[str] = set()
    refused: list[findings.RefusedError] = []
    for manifest in manifests:
        try:
            roots.add(placed(manifest, known, top))
        except findings.RefusedError as refusal:
            refused.append(refusal)
    if refused:
        raise ExceptionGroup("a manifest's workspace is not in the tree", refused)
    return ordered(roots)


def rustflags(environ: Mapping[str, str], *, harness: bool) -> dict[str, str]:
    """Name the flags one crate's cargo call adds, as cargo-fuzz adds them.

    cargo-fuzz builds its crate with `--cfg fuzzing` appended to the
    flags the call already has, so a target that calls fuzzing-only
    code is linted as the build that runs it (#2093). Appended to
    whichever of the two variables cargo will read: the encoded one
    when it is set at all, else RUSTFLAGS. The flags are one call's,
    never the workspace's: every other member is built without them
    (#2930).

    Returns:
        The variable to set and its value; nothing for a crate that is
        not a cargo-fuzz harness.

    """
    if not harness:
        return {}
    name, separator = (ENCODED, SEPARATOR) if ENCODED in environ else (PLAIN, " ")
    had = environ.get(name)
    return {name: separator.join([*([had] if had else []), *FUZZ_CFG])}
