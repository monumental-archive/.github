"""The rust-crate class's one answer to "which crates does this release ship".

#1310: the workspace members whose Cargo `publish` key names crates.io,
as (name, version) in cargo metadata's order. Org canon: see the
rust-crate section of docs/release.md.

Two steps ask the question. The Package step
(belt/release/package_crates.py) keeps exactly these crates as release
subjects (hashed, planned, uploaded and later fetched back from
static.crates.io by the verifier), and the Publish step
(belt/release/publish_crates.py) uploads exactly these. They once
carried two answers: `cargo package --workspace` writes a crate for a
`publish = false` member too, so that member was a subject the verifier
would fetch from a registry that never received it. Both steps now call
this module, so there is no second copy to agree with.

The key, as cargo metadata reports it (measured, cargo 1.97.1):
  unset                 null           any registry, crates.io included
  publish = false       []             none
  publish = ["x", ...]  ["x", ...]     those registries only

The caller runs `cargo metadata` (METADATA, from the workspace root)
and hands its output here; the Publish step reads the same document for
its target directory, so one run answers both.
"""

from belt import decoded

# `cargo metadata`'s arguments: the members only, the lockfile as is.
METADATA = ("metadata", "--format-version", "1", "--no-deps", "--locked")

REGISTRY = "crates-io"


def members(metadata: str) -> list[tuple[str, str]]:
    """Name the workspace members whose `publish` key names crates.io.

    Output that is not cargo metadata's shape is decoded's refusal,
    naming the field: never an empty set.

    Args:
        metadata: `cargo metadata` output, as METADATA asks for it.

    Returns:
        Each such member's name and version, in cargo metadata's order.

    """
    doc = decoded.as_object(decoded.load_json(metadata), "cargo metadata")
    workspace = decoded.as_array(
        doc.get("workspace_members"), "cargo metadata's workspace_members"
    )
    shipped: list[tuple[str, str]] = []
    for item in decoded.as_array(doc.get("packages"), "cargo metadata's packages"):
        package = decoded.as_object(item, "a cargo metadata package")
        if package.get("id") not in workspace:
            continue
        publish = package.get("publish")
        if publish is not None and REGISTRY not in decoded.as_array(
            publish, "a cargo metadata package's publish"
        ):
            continue
        shipped.append((
            decoded.as_str(package.get("name"), "a cargo metadata package's name"),
            decoded.as_str(
                package.get("version"), "a cargo metadata package's version"
            ),
        ))
    return shipped
