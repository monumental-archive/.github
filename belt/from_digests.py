"""Every FROM in a tracked Dockerfile is digest-pinned (#117, #2191).

A tag names a stream; the digest names the bytes, and only named bytes
can be verified before use (base-attest.yml). The lab's builder stage
shipped as `rust:1.97-slim`, tag only, found in the #117 research.
Renovate keeps tag AND digest current together, so a pin never goes
stale.

Each tracked Dockerfile outside vendor/, as belt/selections.py's
`dockerfiles` names them for lint:hadolint too (#2295), is read by `bases`
(belt/dockerfile_bases.py), the one reader build-oci-image.yml's
`bases` job asks too (#715), so `FROM scratch` and references to named
build stages are exempt by the same rule there and here. Every external
base must carry `@sha256:`.

  no Dockerfile tracked: a skip, exit 0;
  a Dockerfile `bases` refuses (unreadable, or a FROM naming no image):
  its refusal, exit 2, never read as a file with no bases;
  a base without a digest: one refusal naming each `file(ref)`, exit 1.

Each refusal is written by the launcher (#2706).

Usage:
  belt from-digests

Stdlib only, and git.
"""

from __future__ import annotations

import argparse

from belt import findings, selections
from belt.dockerfile_bases import bases
from belt.skipped import skipped

EXIT_RED = 1
DIGEST = "@sha256:"


def main(argv: list[str]) -> int:
    """Judge every tracked Dockerfile's bases for a digest pin.

    Returns:
        0 on a skip or a pass; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a file `bases` refuses, with its
            EXIT_REFUSED; an unpinned base, with EXIT_RED.

    """
    argparse.ArgumentParser(
        prog="belt from-digests",
        description="Every FROM in a tracked Dockerfile is digest-pinned",
    ).parse_args(argv)
    files = selections.selected("dockerfiles")
    if not files:
        return skipped("no Dockerfiles tracked")
    bad = [
        f"{each}({ref})" for each in files for ref in bases(each) if DIGEST not in ref
    ]
    if bad:
        raise findings.RefusedError(
            "FROM without a digest pin:" + "".join(f" {one}" for one in bad),
            ["pin as image:tag@sha256:… — Renovate rolls tag and digest together"],
            status=EXIT_RED,
        )
    print(f"{findings.task_name()}: ok", flush=True)
    return 0
