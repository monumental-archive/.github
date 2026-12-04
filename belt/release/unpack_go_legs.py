"""Unpack the go-binary legs the release SBOM describes.

publish.yml's `sbom` step (#1934 moved it out of the workflow, #2191
into the belt). One directory per archive: two legs both ship the same
command basename, and a flat extraction would silently overwrite one
leg with another.

Run from the job's workspace, with the build artifact's archives in
shipped-archives/. Writes shipped/<leg>/ and prints
`BINARIES_DIR=<workspace>/shipped`, for GITHUB_ENV.

Exit status: 0 unpacked, 1 the artifact holds no archive.
"""

import argparse
import tarfile
from pathlib import Path

from belt import findings

ARCHIVES = Path("shipped-archives")
SHIPPED = Path("shipped")
SUFFIX = ".tar.gz"


def unpack(archives: Path, shipped: Path) -> int:
    """Extract each archive into its own directory under `shipped`.

    Returns:
        How many archives were unpacked.

    """
    legs = sorted(archives.glob(f"*{SUFFIX}"))
    for archive in legs:
        leg = shipped / archive.name.removesuffix(SUFFIX)
        leg.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(leg, filter="tar")
    return len(legs)


def main(argv: list[str]) -> int:
    """Unpack the legs and name their directory.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt unpack-go-legs",
        description="Unpack the go-binary legs the release SBOM describes",
    ).parse_args(argv)
    if unpack(ARCHIVES, SHIPPED) == 0:
        findings.finding(
            "", "the go-binary build artifact holds no archives", annotate=True
        )
        return 1
    print(f"BINARIES_DIR={SHIPPED.resolve()}")
    return 0
