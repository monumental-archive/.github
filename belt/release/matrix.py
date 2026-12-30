"""Derive a release job's matrix from its request: one tested derivation (#1385).

Five plan steps each derived a matrix in their own shell. This is the one
derivation, a mode per workflow, and the target tables live here, once:
a new target is one table row with a test. A target names the platform
that builds it, mise's own lock platform name, and its runner is that
platform's image in mise/gate-shards.toml, the image the gate tests on
(#3381).

    belt matrix targets CLASS REQUEST     build-go-binary.yml (go-binary)
                                        build-rust-binary.yml (rust-binary)
    belt matrix pgrx-extension MAPPING REQUEST
                                        build-pgrx-extension.yml
    belt matrix pgrx-images REQUEST       build-pgrx-images.yml
    belt matrix base-images MAPPING       base-attest.yml
    belt matrix oci-image                 build-oci-image.yml

REQUEST is the caller's comma-separated input, verbatim; MAPPING is the
path of `docker/pgrx-base-images.toml` in the canon tree the job holds.

THE STEP'S OUTPUTS, written to $GITHUB_OUTPUT, are `matrix`, `expected`
and (pgrx-extension) `floor`. `expected` is the planned legs as a JSON
array, the contract `stele derive subjects --expected` reads, so its name
and shape do not move. Notices and refusals go to stderr, where the runner
reads workflow commands as it does on stdout. No output is written before
every check has passed, so a refusal never leaves half a set of outputs
behind.

THE REQUEST IS SPLIT AS THE SHELL SPLIT IT (`IFS=',' read -ra` over the
input with its spaces removed): the first line only, a trailing comma
dropped, an inner or leading empty field kept and refused as unknown.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, findings, gate_table, inputs, workflow_command

# The canon's targets, one table per class that builds per target, each
# to the platform that builds it, with the hint the refusal of an unknown
# target carries. The musl targets build on glibc ubuntu, so theirs is
# the plain `linux-*` platform mise resolves there.
TARGETS = {
    "go-binary": (
        {
            "linux-amd64": "linux-x64",
            "linux-arm64": "linux-arm64",
            "darwin-amd64": "macos-x64",
            "darwin-arm64": "macos-arm64",
        },
        "canon targets only (<goos>-<goarch>)",
    ),
    "rust-binary": (
        {
            "x86_64-unknown-linux-musl": "linux-x64",
            "aarch64-unknown-linux-musl": "linux-arm64",
            "x86_64-apple-darwin": "macos-x64",
            "aarch64-apple-darwin": "macos-arm64",
            "x86_64-pc-windows-msvc": "windows-x64",
        },
        "canon targets only",
    ),
}

# Every pgrx extension major builds on both arches, amd64 first.
PGRX_ARCHES = {"amd64": "linux-x64", "arm64": "linux-arm64"}

# The rust-binary target an image of each arch ships its binary for: the
# image is built where that target is.
IMAGE_TARGETS = {
    "amd64": "x86_64-unknown-linux-musl",
    "arm64": "aarch64-unknown-linux-musl",
}

MAPPING_NAME = "docker/pgrx-base-images.toml"


def split(request: str) -> list[str]:
    """Split a request the way `IFS=',' read -ra` split it, spaces removed.

    Returns:
        The requested fields, in order.

    """
    line = request.replace(" ", "").partition("\n")[0]
    if not line:
        return []
    fields = line.split(",")
    if not fields[-1]:
        fields.pop()
    return fields


def compact(value: object) -> str:
    """Render JSON the way `jq -c` did: no spaces, UTF-8 left as is.

    Returns:
        The compact JSON text.

    """
    return json.dumps(
        value,
        separators=(",", ":"),
        ensure_ascii=False,  # pragma: no mutate -- None is as false
    )


def targets(cls: str, request: str) -> tuple[dict[str, str], list[str]]:
    """Plan a per-target build: each requested target on its runner.

    Returns:
        The outputs and the notice lines.

    Raises:
        findings.RefusedError: nothing requested, an unknown target, a duplicate.

    """
    platforms, hint = TARGETS[cls]
    requested = split(request)
    if not requested:
        raise findings.RefusedError(
            "no targets requested — a release that builds nothing is not a release",
            annotate=True,
        )
    images = gate_table.images()
    include: list[dict[str, str]] = []
    for target in requested:
        if target not in platforms:
            raise findings.RefusedError(
                f"unknown target {target}; {hint}", annotate=True
            )
        include.append({"target": target, "runner": images[platforms[target]]})
    planned = [cell["target"] for cell in include]
    if len(planned) != len(set(planned)):
        raise findings.RefusedError("duplicate target requested", annotate=True)
    outputs = {
        "matrix": compact({"include": include}),
        "expected": compact(planned),
    }
    notices = [f"will build {c['target']} on {c['runner']}" for c in include]
    return outputs, notices


@dataclass(frozen=True)
class BaseImages:
    """The base-image mapping: each role's references, and the glibc floor."""

    # Role ("build", "smoke") to major to reference, as the file pins them.
    roles: dict[str, dict[str, str]]
    # `floor.glibc` as the step prints it; None where the file has none.
    floor: str | None


def role_table(doc: dict[str, object], role: str) -> dict[str, str]:
    """Read one role's table of majors.

    Returns:
        Each major's reference; none where the file has no such table.

    Raises:
        findings.RefusedError: the role is not a table, or a reference is not a string.

    """
    table = doc.get(role, {})
    if not decoded.is_object(table):
        raise findings.RefusedError(
            f"[{role}] in {MAPPING_NAME} is not a table of majors", annotate=True
        )
    refs: dict[str, str] = {}
    for pg, ref in table.items():
        if not isinstance(ref, str):
            raise findings.RefusedError(
                f"{role}.{pg} in {MAPPING_NAME} is not a reference", annotate=True
            )
        refs[pg] = ref
    return refs


def load(mapping: Path) -> BaseImages:
    """Read the base-image mapping.

    Returns:
        Its roles and floor.

    Raises:
        UnreadableError: the file cannot be read.
        findings.RefusedError: it is not TOML, or not the mapping's shape.

    """
    try:
        doc = decoded.toml_file(mapping)
    except decoded.UnreadableError:
        raise
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject, annotate=True
        ) from err
    floor = doc.get("floor", {})
    if not decoded.is_object(floor):
        raise findings.RefusedError(
            f"[floor] in {MAPPING_NAME} is not a table", annotate=True
        )
    glibc = floor.get("glibc")
    return BaseImages(
        roles={role: role_table(doc, role) for role in ("build", "smoke")},
        floor=None if glibc is None else f"{glibc}",
    )


def pinned(table: dict[str, str], major: str) -> str | None:
    """Return the image a role pins for a major, or None where it pins none.

    Returns:
        The digest-pinned reference, or None.

    """
    ref = table.get(major)
    return ref or None


def requested_majors(request: str) -> list[str]:
    """Split a pgrx request into its majors: every rule about the request itself.

    Both pgrx planners call this first and keep only what is theirs
    (#1531): one rule, one place.

    Returns:
        The requested majors, in order.

    Raises:
        findings.RefusedError: nothing requested, a major that is not a number, a
            duplicate.

    """
    majors = split(request)
    if not majors:
        raise findings.RefusedError(
            "no PG majors requested — a release that builds nothing is not a release",
            annotate=True,
        )
    for pg in majors:
        if not (pg.isascii() and pg.isdecimal()):
            raise findings.RefusedError(f"{pg} is not a PG major", annotate=True)
    if len(majors) != len(set(majors)):
        raise findings.RefusedError("duplicate PG major requested", annotate=True)
    return majors


def pgrx_extension(mapping: Path, request: str) -> tuple[dict[str, str], list[str]]:
    """Plan a pgrx extension build: each major on both arches, both images.

    Returns:
        The outputs and the notice lines.

    Raises:
        findings.RefusedError: a major the mapping does not pin a build and a smoke
            image for, checked after `requested_majors`'s own rules.

    """
    t = load(mapping)
    majors = requested_majors(request)
    images = gate_table.images()
    include: list[dict[str, str]] = []
    for pg in majors:
        build, smoke = pinned(t.roles["build"], pg), pinned(t.roles["smoke"], pg)
        if build is None or smoke is None:
            raise findings.RefusedError(
                f"pg{pg} has no digest-pinned base image in {MAPPING_NAME}",
                annotate=True,
            )
        include += [
            {
                "pg": pg,
                "arch": arch,
                "runner": images[platform],
                "build": build,
                "smoke": smoke,
            }
            for arch, platform in PGRX_ARCHES.items()
        ]
    planned = [f"{cell['pg']}-{cell['arch']}" for cell in include]
    floor = t.floor
    outputs = {
        "matrix": compact({"include": include}),
        "expected": compact(planned),
        "floor": "null" if floor is None else floor,
    }
    notices = [f"will build pg{c['pg']} on {c['runner']}" for c in include]
    return outputs, notices


def pgrx_images(request: str) -> tuple[dict[str, str], list[str]]:
    """Plan the extension images: one cell per requested major.

    The request's own rules are `requested_majors`'s; the images planner
    adds none.

    Returns:
        The outputs and (none) notice lines.

    """
    majors = requested_majors(request)
    outputs = {
        "matrix": compact({"include": [{"pg": pg} for pg in majors]}),
        "expected": compact(majors),
    }
    return outputs, []


def base_images(mapping: Path) -> tuple[dict[str, str], list[str]]:
    """Plan the approval set: every pinned base image, build then smoke.

    Returns:
        The outputs and the notice lines.

    Raises:
        findings.RefusedError: a reference with no digest, in the
            wording base-attest has always printed, bare; a mapping that
            pins nothing.

    """
    t = load(mapping)
    cells: list[dict[str, str]] = []
    for role in ("build", "smoke"):
        for pg, ref in sorted(t.roles[role].items()):
            name, _, digest = ref.partition("@")
            if not digest.startswith("sha256:"):
                raise findings.RefusedError(f"{role}.{pg}: no digest in {ref!r}")
            repo = name.partition(":")[0]
            if "/" not in repo:
                repo = f"docker.io/library/{repo}"
            cells.append({
                "role": role,
                "pg": pg,
                "ref": ref,
                "name": repo,
                "digest": digest,
            })
    if not cells:
        raise findings.RefusedError(
            "no pinned base images found — an empty approval set approves nothing",
            annotate=True,
        )
    notices = [f"will attest {c['role']} pg{c['pg']}: {c['ref']}" for c in cells]
    return {"matrix": compact({"include": cells})}, notices


def oci_image() -> tuple[dict[str, str], list[str]]:
    """Plan an image build: each arch on its own hardware, with its target.

    Returns:
        The outputs and the notice lines.

    """
    platforms, _ = TARGETS["rust-binary"]
    images = gate_table.images()
    include = [
        {"arch": arch, "runner": images[platforms[target]], "target": target}
        for arch, target in IMAGE_TARGETS.items()
    ]
    notices = [f"will build {c['arch']} on {c['runner']}" for c in include]
    return {"matrix": compact({"include": include})}, notices


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str
    cls: str = ""
    mapping: str = ""
    request: str = ""


def parser() -> argparse.ArgumentParser:
    """Name the modes and their arguments.

    Returns:
        The parser.

    """
    named = argparse.ArgumentParser(
        prog="belt matrix", description="Plan a release class's build matrix"
    )
    modes = named.add_subparsers(dest="mode", required=True)
    classes: list[str] = sorted(TARGETS)
    targets_ = modes.add_parser("targets", help="a binary class's targets")
    targets_.add_argument("cls", choices=classes, metavar="CLASS")
    targets_.add_argument("request", metavar="REQUEST")
    extension = modes.add_parser("pgrx-extension", help="a pgrx extension's cells")
    extension.add_argument("mapping", metavar="MAPPING")
    extension.add_argument("request", metavar="REQUEST")
    modes.add_parser("pgrx-images", help="the pgrx images").add_argument(
        "request", metavar="REQUEST"
    )
    modes.add_parser("base-images", help="the base images").add_argument(
        "mapping", metavar="MAPPING"
    )
    modes.add_parser("oci-image", help="an image's arches")
    return named


def plan(args: Args) -> tuple[dict[str, str], list[str]]:
    """Dispatch one mode.

    Returns:
        The outputs and the notice lines.

    """
    if args.mode == "targets":
        return targets(args.cls, args.request)
    if args.mode == "pgrx-extension":
        return pgrx_extension(Path(args.mapping), args.request)
    if args.mode == "pgrx-images":
        return pgrx_images(args.request)
    if args.mode == "base-images":
        return base_images(Path(args.mapping))
    return oci_image()


def main(argv: list[str]) -> int:
    """Write a mode's outputs, and print its notices to stderr.

    A refused request is the launcher's to write.

    Returns:
        0 when planned; 2 on a malformed command line.

    """
    args = parser().parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    file = Path(inputs.required("GITHUB_OUTPUT"))
    outputs, notices = plan(args)
    for line in notices:
        workflow_command.notice(line, stream=sys.stderr)
    workflow_command.assign(file, outputs)
    return 0
