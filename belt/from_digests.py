"""Every FROM in a tracked Dockerfile is digest-pinned (#117, #2191).

A tag names a stream; the digest names the bytes, and only named bytes
can be verified before use (base-attest.yml). The lab's builder stage
shipped as `rust:1.97-slim`, tag only, found in the #117 research.
Renovate keeps tag AND digest current together, so a pin never goes
stale.

Each tracked Dockerfile outside vendor/ is read by `bases`
(belt/dockerfile_bases.py), the one reader build-oci-image.yml's
`bases` job asks too (#715), so `FROM scratch` and references to named
build stages are exempt by the same rule there and here. Every external
base must carry `@sha256:`.

  no Dockerfile tracked: a skip, exit 0;
  a Dockerfile `bases` refuses (unreadable, or a FROM naming no image):
  its finding, exit 2, never read as a file with no bases;
  a base without a digest: one finding naming each `file(ref)`, exit 1.

Usage:
  belt from-digests

Stdlib only, and git.
"""

from __future__ import annotations

import argparse

from belt import findings, tracked
from belt.dockerfile_bases import EXIT_REFUSED, RefusedError, bases

EXIT_RED = 1
DIGEST = "@sha256:"
DOCKERFILES = (
    ":!vendor/**",
    "Dockerfile",
    "*/Dockerfile",
    "*.Dockerfile",
    "Dockerfile.*",
)


def main(argv: list[str]) -> int:
    """Judge every tracked Dockerfile's bases for a digest pin.

    Returns:
        0 on a skip or a pass, EXIT_RED on an unpinned base,
        EXIT_REFUSED on a refused file; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt from-digests",
        description="Every FROM in a tracked Dockerfile is digest-pinned",
    ).parse_args(argv)
    task = findings.task_name()
    files = tracked.tracked(*DOCKERFILES)
    if not files:
        print(f"{task}: no Dockerfiles tracked, skipped", flush=True)
        return 0
    bad: list[str] = []
    for each in files:
        try:
            refs = bases(each)
        except RefusedError as err:
            findings.finding("", str(err))
            return EXIT_REFUSED
        bad.extend(f"{each}({ref})" for ref in refs if DIGEST not in ref)
    if bad:
        findings.finding(
            "",
            "FROM without a digest pin:" + "".join(f" {one}" for one in bad),
            ["pin as image:tag@sha256:… — Renovate rolls tag and digest together"],
        )
        return EXIT_RED
    print(f"{task}: ok", flush=True)
    return 0
