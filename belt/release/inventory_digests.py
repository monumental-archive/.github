"""Inventory each pushed digest from the registry: continuous.yml's step.

Moved out of the workflow when routing its refusal through the canon's
writer grew the block past its ceiling (#1660, #1352), and from shell
into the belt (#2191).

trivy exports each per-arch inventory; stele judges both by the one
admissibility rule (stele#396, #1371). trivy stamps the document name
with the reference it was given, so the product id IS the digest a
consumer pulls: derived, never composed.

Run from the job's workspace, with GITHUB_REPOSITORY, GITHUB_ACTOR,
GH_TOKEN, GITHUB_OUTPUT, and digests/<arch> from the build legs.
Writes dist/<arch>.spdx.json and the `subjects` output.

Exit status: 0 inventoried and judged, 1 an input not set, a partial
image or an export with no name refused, else the failing tool's own
status.
"""

import argparse
import os
import subprocess
from pathlib import Path

from belt import decoded, findings, inputs, pinned, workflow_command
from belt.release import registry

ARCHES = ("amd64", "arm64")


def digest(arch: str) -> str:
    """Read one build leg's digest.

    Returns:
        The digest.

    Raises:
        findings.RefusedError: the leg left none that is one.

    """
    recorded = registry.read_digest(Path("digests") / arch)
    if recorded is None:
        raise findings.RefusedError(
            f"no {arch} digest to inventory; refusing to decide about a partial image",
            annotate=True,
        )
    return recorded


def subject(document: str) -> str:
    """Read the reference trivy stamped as an export's name.

    Returns:
        The name.

    Raises:
        findings.RefusedError: the export is not JSON, or names no
            reference.

    """
    try:
        loaded = decoded.json_file(Path(document))
    except decoded.UndecodableError as e:
        raise findings.RefusedError(str(e), subject=e.subject, annotate=True) from e
    try:
        spdx = decoded.as_object(loaded, document)
        return decoded.as_str(spdx.get("name"), f"{document} .name")
    except decoded.UndecodableError as e:
        # The reader's words, said as the step's annotation.
        raise findings.RefusedError(str(e), annotate=True) from e


def inventory() -> str:
    """Inventory both arches and judge them.

    An input not set is the reader's refusal.

    Returns:
        The `subjects` value.

    Raises:
        findings.RefusedError: an export names another reference than the
            one trivy was asked for.

    """
    image = f"ghcr.io/{inputs.required('GITHUB_REPOSITORY').lower()}"
    actor = inputs.required("GITHUB_ACTOR")
    subprocess.run(
        ["docker", "login", "ghcr.io", "-u", actor, "--password-stdin"],
        input=inputs.required("GH_TOKEN"),
        text=True,
        check=True,
    )
    Path("dist").mkdir(exist_ok=True)
    subjects = []
    for arch in ARCHES:
        pushed = digest(arch)
        reference = f"{image}@{pushed}"
        document = f"dist/{arch}.spdx.json"
        subprocess.run(
            [
                "trivy",
                "image",
                "--config",
                os.devnull,
                "--format",
                "spdx-json",
                "--output",
                document,
                reference,
            ],
            check=True,
        )
        named = subject(document)
        if named != reference:
            raise findings.RefusedError(
                f"{document} names {named!r}, not {reference}, which trivy was asked"
                " to inventory",
                annotate=True,
            )
        subjects.append(f"{named}={document}")
    subprocess.run(
        [
            pinned.tool("stele"),
            "assert",
            "inventory",
            *(f"dist/{arch}.spdx.json" for arch in ARCHES),
        ],
        check=True,
    )
    return ",".join(subjects)


def main(argv: list[str]) -> int:
    """Run the inventory step.

    Returns:
        The exit status: 0 judged, 1 refused, else the tool's.

    """
    argparse.ArgumentParser(
        prog="belt inventory-digests",
        description="Inventory each pushed digest from the registry",
    ).parse_args(argv)
    try:
        subjects = inventory()
    except subprocess.CalledProcessError as e:
        return e.returncode
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")), {"subjects": subjects}
    )
    return 0
