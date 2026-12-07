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

Exit status: 0 inventoried and judged, 1 a partial image or an export
with no name refused, else the failing tool's own status.
"""

import argparse
import os
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings

if TYPE_CHECKING:
    from collections.abc import Mapping

ARCHES = ("amd64", "arm64")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def digest(arch: str) -> str | None:
    """Read one build leg's digest.

    Returns:
        The digest, or None when the leg left none that is one.

    """
    try:
        text = decoded.load_text((Path("digests") / arch).read_bytes())
    except OSError:
        return None
    # `$(cat …)` dropped the trailing newlines; the match is whole.
    text = text.rstrip("\n")
    return text if DIGEST.fullmatch(text) else None


def subject(document: str) -> str | None:
    """Read the reference trivy stamped as an export's name.

    Returns:
        The name, or None when the export is not JSON or names no
        reference (the refusal is already printed).

    """
    try:
        loaded = decoded.load_json(Path(document).read_bytes())
    except decoded.UndecodableError as e:
        findings.finding("", f"{document} is not JSON: {e}", annotate=True)
        return None
    try:
        spdx = decoded.as_object(loaded, document)
        return decoded.as_str(spdx.get("name"), f"{document} .name")
    except decoded.UndecodableError as e:
        findings.finding("", str(e), annotate=True)
        return None


def inventory(env: Mapping[str, str]) -> str | None:
    """Inventory both arches and judge them.

    Returns:
        The `subjects` value, or None when an arch has no digest or an
        export names no reference (the refusal is already printed).

    """
    image = f"ghcr.io/{env['GITHUB_REPOSITORY'].lower()}"
    subprocess.run(
        ["docker", "login", "ghcr.io", "-u", env["GITHUB_ACTOR"], "--password-stdin"],
        input=env["GH_TOKEN"],
        text=True,
        check=True,
    )
    Path("dist").mkdir(exist_ok=True)
    subjects = []
    for arch in ARCHES:
        pushed = digest(arch)
        if pushed is None:
            findings.finding(
                "",
                f"no {arch} digest to inventory; refusing to decide about a"
                " partial image",
                annotate=True,
            )
            return None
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
                f"{image}@{pushed}",
            ],
            check=True,
        )
        name = subject(document)
        if name is None:
            return None
        subjects.append(f"{name}={document}")
    subprocess.run(
        [
            "stele",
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
        subjects = inventory(os.environ)
    except subprocess.CalledProcessError as e:
        return e.returncode
    if subjects is None:
        return 1
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as out:
        out.write(f"subjects={subjects}\n")
    return 0
