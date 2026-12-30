"""Refuse an image that lacks the licence texts it owes (#3449).

    belt image-notices <image>

build-oci-image.yml runs it on the image it has just built, before
anything is smoked or pushed. What an image owes is under
/usr/share/licenses/<repository>/ (#3416):

    LICENSES/               the repository's own texts: every image
    THIRD-PARTY-LICENSES/   the notices of what is compiled into the
                            binary: an image whose caller declares
                            `binary-crate`

The Dockerfile is the caller's, so the class holds the result and not
the means: how the two got there is not asked. A directory is there when
a regular file is under it, since an empty one, or a link, gives a
recipient no text. Texts under another name are another artifact's,
copied with its files, and are not read: the class cannot know what a
Dockerfile copies.

Each directory is read as a container would see it: `docker container
cp` copies it out of a container that is created and never started, so
an image with no shell is read like any other, and nothing else in the
image is read. Exporting the whole image to list it took three minutes
where this takes under a second (a 1 GB image, 2026-12-28). A copy
docker refuses is a directory the image lacks, in docker's words. The
image is the daemon's own and is never pulled.

`shipments` says what an image's binary compiles in, which `belt
rust-build` fills the notices for beside it, before the image is built.

Inputs from the step's environment: `GITHUB_REPOSITORY`, whose name
after the owner is the directory's, and `UNTRUSTED_BINARY_CRATE`, the
caller's declaration, blank where it makes none.
"""

import argparse
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import cargo_workspace, decoded, fetch_images, findings, inputs
from belt.release import notices, rust_build, targets, wasm_inventory_plan

if TYPE_CHECKING:
    import subprocess


def owed(repository: str, binary_crate: str) -> list[str]:
    """Name the directories an image owes.

    `repository` is `<owner>/<name>`, and any other shape is the reader's
    refusal; `binary_crate` is blank where the caller declares none, and
    then nothing is compiled into the image.

    Returns:
        Each directory's path in the image.

    """
    name = inputs.repository(repository, annotate=True).name
    texts = [notices.OWN, notices.THIRD_PARTY] if binary_crate else [notices.OWN]
    return [f"/usr/share/licenses/{name}/{directory}" for directory in texts]


def shipments(binary_crate: str) -> list[notices.Shipment]:
    """Say what the binary of an image compiles in, on each arch.

    `binary_crate` is the crate's directory, as the caller declares it.

    Returns:
        A shipment for each arch's target; none where it is blank, since
        nothing is compiled into the image.

    Raises:
        findings.RefusedError: the directory is not exactly one package.

    """
    if not binary_crate:
        return []
    names = wasm_inventory_plan.packages(binary_crate)
    if len(names) != 1:
        raise findings.RefusedError(f"binary-crate resolves to {len(names)} packages")
    return rust_build.shipments(
        cargo_workspace.workspace(), names[0], targets.IMAGE_TARGETS.values()
    )


def words(done: subprocess.CompletedProcess[bytes]) -> str:
    """Say why a docker that failed did.

    Returns:
        Its own words, or its status where it had none.

    """
    return decoded.shown_text(done.stderr).strip() or f"docker exited {done.returncode}"


def docker(*args: str) -> str:
    """Run docker for what it prints.

    Returns:
        Its stdout, without the final newline.

    Raises:
        findings.RefusedError: docker exited non-zero, as `words` says.

    """
    done = fetch_images.docker(*args, env=None)
    if done.returncode != 0:
        raise findings.RefusedError(words(done), annotate=True)
    return decoded.load_text(done.stdout).strip()


def holds_a_file(tree: Path) -> bool:
    """Say whether a regular file is anywhere under a directory.

    A symbolic link is neither one nor a way to one.

    Returns:
        True when there is one.

    """
    return any(
        path.is_file(
            follow_symlinks=False,  # pragma: no mutate -- pathlib reads it only for its truth, and None is false
        )
        for path in tree.rglob("*")
    )


def lacks(container: str, directory: str) -> str | None:
    """Say why a container's directory gives a recipient no text.

    Returns:
        The reason, docker's own where it could not copy the directory;
        None when the directory holds a file.

    """
    with tempfile.TemporaryDirectory() as scratch:
        copy = fetch_images.docker(
            "container", "cp", f"{container}:{directory}", scratch, env=None
        )
        if copy.returncode != 0:
            return words(copy)
        return None if holds_a_file(Path(scratch)) else "it holds no file"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    image: str


def main(argv: list[str]) -> int:
    """Judge one image the daemon holds.

    Returns:
        0: the image holds every directory it owes.

    Raises:
        findings.RefusedError: it lacks one or more, each named.

    """
    parser = argparse.ArgumentParser(
        prog="belt image-notices",
        description="Refuse an image that lacks the licence texts it owes",
    )
    parser.add_argument("image", metavar="IMAGE", help="an image the daemon holds")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    directories = owed(
        inputs.required("GITHUB_REPOSITORY", annotate=True),
        inputs.stated("UNTRUSTED_BINARY_CRATE", annotate=True),
    )
    # The container never runs, but docker creates none without a
    # command, and an image may name none.
    container = docker(
        "container", "create", "--pull", "never", args.image, "unstarted"
    )
    reasons = {directory: lacks(container, directory) for directory in directories}
    docker("container", "rm", "--volumes", container)
    lacking = [f"{directory}/: {why}" for directory, why in reasons.items() if why]
    if lacking:
        raise findings.RefusedError(
            "the image lacks licence texts it owes; its Dockerfile copies them in"
            " (docs/release.md)",
            lacking,
            subject=args.image,
            annotate=True,
        )
    return 0
