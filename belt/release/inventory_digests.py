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

from belt import decoded, findings, typed_std

if TYPE_CHECKING:
    from collections.abc import Mapping

ARCHES = ("amd64", "arm64")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


class ToolFailedError(Exception):
    """A tool failed; its own output already said why."""

    def __init__(self, status: int) -> None:
        """Keep the tool's exit status, which the step exits with."""
        super().__init__(status)
        self.status = status


def run(argv: list[str], *, stdin: str | None = None) -> None:
    """Run a tool, its output the step's own.

    Raises:
        ToolFailedError: it exited non-zero.

    """
    done = subprocess.run(argv, input=stdin, text=True, check=False)
    if done.returncode != 0:
        raise ToolFailedError(done.returncode)


def digest(arch: str) -> str | None:
    """Read one build leg's digest.

    Returns:
        The digest, or None when the leg left none that is one.

    """
    try:
        text = (Path("digests") / arch).read_text("utf-8")
    except OSError:
        return None
    # `$(cat …)` dropped the trailing newlines; the match is whole.
    text = text.rstrip("\n")
    return text if DIGEST.fullmatch(text) else None


def inventory(env: Mapping[str, str]) -> str | None:
    """Inventory both arches and judge them.

    Returns:
        The `subjects` value, or None when an arch has no digest (the
        refusal is already printed).

    Raises:
        UndecodableError: an export is not JSON, or names no reference.

    """
    image = f"ghcr.io/{env['GITHUB_REPOSITORY'].lower()}"
    run(
        [
            typed_std.on_path("docker"),
            "login",
            "ghcr.io",
            "-u",
            env["GITHUB_ACTOR"],
            "--password-stdin",
        ],
        stdin=env["GH_TOKEN"],
    )
    Path("dist").mkdir(parents=True, exist_ok=True)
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
        trivy = typed_std.on_path("trivy")
        run([
            trivy,
            "image",
            "--config",
            os.devnull,
            "--format",
            "spdx-json",
            "--output",
            document,
            f"{image}@{pushed}",
        ])
        try:
            loaded = decoded.load_json(Path(document).read_bytes())
        except decoded.UndecodableError as e:
            msg = f"{document} is not JSON: {e}"
            raise decoded.UndecodableError(msg) from e
        spdx = decoded.as_object(loaded, document)
        name = decoded.as_str(spdx.get("name"), f"{document} .name")
        subjects.append(f"{name}={document}")
    run([
        typed_std.on_path("stele"),
        "assert",
        "inventory",
        *(f"dist/{arch}.spdx.json" for arch in ARCHES),
    ])
    return ",".join(subjects)


def main(argv: list[str], *, env: Mapping[str, str] | None = None) -> int:
    """Run the inventory step.

    Returns:
        The exit status: 0 judged, 1 refused, else the tool's.

    """
    argparse.ArgumentParser(
        prog="belt inventory-digests",
        description="Inventory each pushed digest from the registry",
    ).parse_args(argv)
    env = os.environ if env is None else env
    try:
        subjects = inventory(env)
    except ToolFailedError as e:
        return e.status
    except decoded.UndecodableError as e:
        findings.finding("", str(e), annotate=True)
        return 1
    if subjects is None:
        return 1
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        out.write(f"subjects={subjects}\n")
    return 0
