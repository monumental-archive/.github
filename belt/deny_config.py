"""Compose what cargo-deny reads: a tree's lists, and the org's policy (#3861).

The policy is the org's, mise/deny-org.toml, delivered and never copied. A
repository's deny.toml, one beside each workspace's manifest, holds what
describes that tree and nothing else: the entries of LISTS, each a table of
an array under a header of its own, so each has room for its reason. An
empty file is a tree with nothing to list.

cargo-deny reads one file, so each task that starts it hands it what
`composed` makes, written outside the tree:

1. the repository's file, byte for byte. It is first, so the line
   cargo-deny names is that line of the repository's file;
2. the canon's part;
3. the targets the check covers, `targets()`.

`repository` is `lint:deny`'s and `audit:deny`'s config (belt/deny_lint.py,
belt/deny_audit.py): the lists, then the policy. A key that is not a list is
the org's, and is refused by name before cargo-deny starts. So an advisory
`ignore` is refused too (#1926): the decision is the canon's security/vex/,
keyed by advisory, package and version, and an ignore would be a second
copy keyed by the advisory alone. A list written in another form (`skip =
[...]` under `[bans]`) opens a table the policy opens, so the two are no
TOML document, and the file is refused.

`audit:std-replacements` (belt/std_replacements.py) composes no
repository's file: its canon's part is a check of its own.

A crate only a target nobody builds compiles needs no allowance, so the
targets are those the repository tests or ships: the one each platform of
its `shards.toml` compiles for, or of the canon's default where it names
none, and that of each Rust shipment its `.github/canon.toml` declares
(belt/notices_owed.py's `declared`, #3853).

Imported, never run; stdlib only.
"""

from pathlib import Path, PurePosixPath

from belt import decoded, findings, gate_shard, notices_owed, tracked
from belt.tree import MISE

POLICY = MISE / "deny-org.toml"
# What a repository's file may hold, each an array of tables.
LISTS = (
    "bans.skip",
    "bans.skip-tree",
    "bans.build.allow-build-scripts",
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
    """Name a file beside a workspace's manifest.

    Returns:
        Its path, relative to the tree's top.

    """
    return str(PurePosixPath(manifest).with_name(name))


def targets() -> list[str]:
    """Derive the targets the repository tests or ships.

    A `shards.toml` that holds a defect is `gate_shard.read_platforms`'s
    refusal, and a shipment that cannot be read `notices_owed.declared`'s.

    Returns:
        Each target once: the platforms', then the shipments', in the order
        the files name them.

    """
    costs = gate_shard.load()
    named = gate_shard.read_platforms(
        tracked.tracked(gate_shard.FILE), Path(), costs.images
    )
    tested = [HOSTS[platform] for platform in named or costs.platforms]
    shipped = [
        each.shipment.target
        for each in notices_owed.declared()
        if each.language == "rust"
    ]
    return list(dict.fromkeys(tested + shipped))


def foreign(table: dict[str, object], above: str = "") -> list[str]:
    """Find the keys of a repository's file that are not its to hold.

    Returns:
        Each one's dotted name, in the file's order. A list that is not an
        array is refused by `decoded`'s reader, naming it.

    """
    found: list[str] = []
    for key, value in table.items():
        name = f"{above}{key}"
        if name in LISTS:
            decoded.as_array(value, name)
        elif decoded.is_object(value) and any(
            each.startswith(f"{name}.") for each in LISTS
        ):
            found += foreign(value, f"{name}.")
        else:
            found.append(name)
    return found


def composed(built: list[str], *parts: bytes) -> bytes:
    """Join the parts of a config, and after them the targets.

    Returns:
        The document, the first part unchanged at its top.

    """
    graph = "".join(f'\n[[graph.targets]]\ntriple = "{target}"\n' for target in built)
    return b"\n".join([*parts, graph.encode()])


def repository(manifest: str, built: list[str]) -> bytes:
    """Compose one workspace's config, from the file beside its manifest.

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
        own = foreign(decoded.toml_file(Path(config)))
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=config) from bad
    if own:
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
    document = composed(built, Path(config).read_bytes(), POLICY.read_bytes())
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
