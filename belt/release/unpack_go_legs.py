"""Unpack the go-binary legs the release SBOM describes.

publish.yml's `sbom` step (#1934 moved it out of the workflow, #2191
into the belt). One directory per archive: two legs both ship the same
command basename, and a flat extraction would silently overwrite one
leg with another.

Run from the job's workspace, with the build artifact's archives in
shipped-archives/. Writes shipped/<leg>/, and `BINARIES_DIR`, the path of
shipped/, to GITHUB_ENV.

Exit status: 0 unpacked, 1 the artifact holds no archive.
"""

import argparse
from pathlib import Path

from belt import archives, findings, inputs, workflow_command

ARCHIVES = Path("shipped-archives")
SHIPPED = Path("shipped")
SUFFIX = ".tar.gz"


def unpack(packed: Path, shipped: Path) -> int:
    """Extract each archive into its own directory under `shipped`.

    Returns:
        How many archives were unpacked.

    """
    legs = sorted(packed.glob(f"*{SUFFIX}"))
    for archive in legs:
        leg = shipped / archive.name.removesuffix(SUFFIX)
        leg.mkdir(parents=True, exist_ok=True)
        archives.extract(archive, leg)
    return len(legs)


def main(argv: list[str]) -> int:
    """Unpack the legs and name their directory.

    Returns:
        0: the legs are unpacked.

    Raises:
        findings.RefusedError: the artifact holds no archive.

    """
    argparse.ArgumentParser(
        prog="belt unpack-go-legs",
        description="Unpack the go-binary legs the release SBOM describes",
    ).parse_args(argv)
    if unpack(ARCHIVES, SHIPPED) == 0:
        raise findings.RefusedError(
            "the go-binary build artifact holds no archives", annotate=True
        )
    workflow_command.assign(
        Path(inputs.required("GITHUB_ENV")), {"BINARIES_DIR": f"{SHIPPED.resolve()}"}
    )
    return 0
