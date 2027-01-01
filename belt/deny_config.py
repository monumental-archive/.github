"""Compose what cargo-deny reads: a tree's lists, and the org's policy (#3861).

The policy is the org's, mise/deny-org.toml, delivered and never copied. A
repository's deny.toml, one beside each workspace's manifest, holds what
describes that tree and nothing else: the entries of LISTS, each a table of
an array under a header of its own, so each has room for its reason. An
empty file is a tree with nothing to list.

cargo-deny reads one file, so every task that starts it hands it what
`repository` composes, written outside the tree: the repository's file,
byte for byte, then the policy with its two lines filled. The repository's
is first, so the line cargo-deny names is that line of its file.

- `targets` is `targets()`: those the repository tests or ships, since a
  crate only another target compiles needs no allowance. They are the one
  each platform of its `shards.toml` compiles for, or of the canon's
  default where it names none (belt/gate_table.py), and each its
  `.github/canon.toml` declares for a class (belt/release/targets.py).
- `allow-build-scripts` is `[]` where the repository lists none, and left
  out where it lists one, whose header defines the key. With no key at all
  cargo-deny lets every build script run, so no list has to say none.
- `duplicates` of `[bans.workspace-dependencies]` is the policy's own, and
  `"allow"` where the workspace tracks cargo-hakari's config (#3949). The
  crate that tool generates names each outside package the members use with a
  version and features of its own, and the tool has no form that takes them
  from the workspace's table, which the rule asks of a manifest a person
  writes. Every other rule judges that crate, and each package it names.

There the rule has a config of its own, `workspace_rule`'s, which holds it as
the policy does and leaves the generated crate out of the graph, and
`lint:deny` makes a second call on it. No repository names a crate to leave
out: `generated` finds it, and gives the id cargo gives it, since its name is
also that of any registry's crate called so. It goes with the tool, when a
stable cargo unifies features itself (rust-lang/cargo#14774).

A key that is not a list is the org's, and is refused by name before
cargo-deny starts. So an advisory `ignore` is refused too (#1926): the
decision is the canon's security/vex/, keyed by advisory, package and
version, and an ignore would be a second copy keyed by the advisory alone.
A list written in another form (`skip = [...]` under `[bans]`) opens a table
the policy opens, so the two are no TOML document, and the file is refused.

The readers here start no tool but git, yq and cargo.

Imported, never run; stdlib only.
"""

import json
from pathlib import Path, PurePosixPath

from belt import (
    cargo_workspace,
    decoded,
    deny_skips,
    findings,
    gate_surface,
    gate_table,
    tracked,
)
from belt.release import targets as release_targets
from belt.tree import MISE

POLICY = MISE / "deny-org.toml"
# The policy's two lines to fill.
TARGETS = 'targets = "<targets>"\n'
SCRIPTS = 'allow-build-scripts = "<none>"\n'
# The rule a generated manifest cannot meet, and its line in the policy.
RULE = "workspace-dependencies"
DUPLICATES = 'duplicates = "deny"\n'
# cargo-hakari's config, and the line its section of a manifest opens with.
HAKARI = ".config/hakari.toml"
SECTION = "### BEGIN HAKARI SECTION"
# What a repository's file may hold, each an array of tables.
ALLOWED = "bans.build.allow-build-scripts"
LISTS = (
    "bans.skip",
    "bans.skip-tree",
    ALLOWED,
    "bans.build.bypass",
    "licenses.exceptions",
)
NO_LISTS = (
    "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon"
)
REMEDY = (
    "delete it: a setting is changed in the canon's mise/deny-org.toml, and an"
    " advisory is decided in its security/vex/"
)
FORM = "write each entry as a table under a header of its own, as [[bans.skip]]"
# The target each platform the gate has compiles for: its own.
HOSTS = {
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "macos-x64": "x86_64-apple-darwin",
    "macos-arm64": "aarch64-apple-darwin",
    "windows-x64": "x86_64-pc-windows-msvc",
}


def beside(manifest: str, name: str) -> str:
    """Name a file of a workspace, by its path from the workspace's manifest.

    Returns:
        Its path, relative to the tree's top.

    """
    return str(PurePosixPath(manifest).parent / name)


def targets() -> list[str]:
    """Derive the targets the repository tests or ships.

    A `shards.toml` that holds a defect is `gate_table.read_platforms`'s
    refusal, and a declaration that cannot be read
    `release_targets.declared`'s.

    Returns:
        Each target once: the platforms', then the classes', in the order
        the files name them.

    """
    platforms = gate_table.read_platforms(
        tracked.tracked(gate_table.FILE), Path(), gate_table.images()
    )
    tested = [HOSTS[platform] for platform in platforms or gate_table.platforms()]
    shipped = release_targets.declared("rust")
    return tested + [target for target in shipped if target not in tested]


def named(table: dict[str, object], above: str = "") -> list[str]:
    """Name what a repository's file holds: each list, and each other key.

    Returns:
        The dotted names, in the file's order. A list that is not an array
        is refused by `decoded`'s reader, naming it.

    """
    found: list[str] = []
    for key, value in table.items():
        name = f"{above}{key}"
        if decoded.is_object(value) and any(
            each.startswith(f"{name}.") for each in LISTS
        ):
            found += named(value, f"{name}.")
            continue
        if name in LISTS:
            decoded.as_array(value, name)
        found.append(name)
    return found


def generated(manifest: str) -> str:
    """Name the crate cargo-hakari generates, in a workspace with its config.

    A cargo that cannot name the members is `cargo_workspace.workspace`'s
    refusal, and a member's manifest that cannot be read `decoded`'s.

    Returns:
        The id cargo gives the crate.

    Raises:
        findings.RefusedError: the config does not read, or the crate it
            names is no member or is not generated; on the config.

    """
    config = beside(manifest, HAKARI)
    try:
        held = decoded.toml_file(Path(config))
        name = decoded.as_str(held.get("hakari-package"), "hakari-package")
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=config) from bad
    workspace = gate_surface.metadata(
        cargo_workspace.workspace(("--manifest-path", manifest))
    )
    crates = {crate.name: crate for crate in gate_surface.members(workspace)}
    crate = crates.get(name)
    if crate is None:
        raise findings.RefusedError(
            f"hakari-package names {name}, which is no member of the workspace",
            subject=config,
        )
    source = decoded.text_file(Path(crate.manifest_path))
    if SECTION not in decoded.lines(source):
        raise findings.RefusedError(
            f"hakari-package names {name}, which cargo-hakari does not generate:"
            f" its manifest has no line `{SECTION}`",
            subject=config,
        )
    return crate.id


def policy(built: list[str], *, scripts: bool, hakari: bool = False) -> str:
    """Fill the policy's two lines, and lift its one rule for a generated crate.

    `scripts` says that the repository's file lists a build script, and
    `hakari` that the workspace has cargo-hakari's config.

    Returns:
        The policy, whole.

    """
    return (
        POLICY
        .read_text()
        .replace(TARGETS, f"targets = {json.dumps(built)}\n")
        .replace(SCRIPTS, "" if scripts else "allow-build-scripts = []\n")
        .replace(DUPLICATES, 'duplicates = "allow"\n' if hakari else DUPLICATES)
    )


def workspace_rule(manifest: str, built: list[str]) -> bytes | None:
    """Compose the config of the rule `repository`'s lifts, for a call of its own.

    The policy's graph without the generated crate, its table of workspace
    dependencies, and every other ban allowed. It holds none of the
    repository's lists: one the smaller graph does not use would be red. A
    config of the tool's that names no generated crate is `generated`'s
    refusal.

    Returns:
        The document; None where the workspace has no config of
        cargo-hakari's, and `repository`'s holds the rule.

    """
    if not tracked.has(beside(manifest, HAKARI)):
        return None
    whole = decoded.toml_file(POLICY)
    graph = decoded.as_object(
        whole["graph"],
        "graph",  # pragma: no mutate -- the delivered policy's is always a table
    )
    bans = decoded.as_object(
        whole["bans"],
        "bans",  # pragma: no mutate -- the delivered policy's is always a table
    )
    return deny_skips.written({
        "graph": graph | {"targets": built, "exclude": [generated(manifest)]},
        "bans": {
            "multiple-versions": "allow",
            "wildcards": "allow",
            RULE: bans[RULE],
        },
    }).encode()


def repository(manifest: str, built: list[str]) -> bytes:
    """Compose one workspace's config, from the file beside its manifest.

    Where the workspace has cargo-hakari's config, the rule it lifts is
    `workspace_rule`'s to hold.

    Returns:
        The document.

    Raises:
        findings.RefusedError: the file is not tracked, on the workspace's
            directory; or it does not read, or is not lists alone in the
            form LISTS names, on the file.
        ExceptionGroup: it holds keys that are the org's, a refusal for
            each.

    """
    config = beside(manifest, "deny.toml")
    if not tracked.has(config):
        raise findings.RefusedError(NO_LISTS, subject=manifest.rpartition("/")[0])
    try:
        held = named(decoded.toml_file(Path(config)))
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=config) from bad
    if own := [name for name in held if name not in LISTS]:
        raise ExceptionGroup(
            f"{config} holds the org's policy",
            [
                findings.RefusedError(
                    f"{name} is the org's policy — a repository's deny.toml holds"
                    " its lists",
                    [REMEDY],
                    subject=config,
                )
                for name in own
            ],
        )
    hakari = tracked.has(beside(manifest, HAKARI))
    rest = policy(built, scripts=ALLOWED in held, hakari=hakari)
    document = Path(config).read_bytes() + f"\n{rest}".encode()
    try:
        decoded.load_toml(document)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            f"it is no config with the org's policy after it: {bad}",
            [FORM],
            subject=config,
        ) from bad
    return document


def write(document: bytes, path: Path) -> Path:
    """Write a config where cargo-deny is to read it.

    Returns:
        The path.

    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(document)
    return path
