"""Build a release's source archive twice and prove it deterministic.

The source-archive class's build step (#1384 moved it here from the
workflow's shell, refusals unchanged). Run from the checked-out tag
with VERSION and GITHUB_REPOSITORY; writes dist/<name>-<VERSION>.tar.gz,
`git archive` of the tag `v<VERSION>` under that same prefix.

The name is the repository's, after the owner, with a leading dot
stripped: the .github repository would otherwise get a hidden-file
basename, so its asset is visible and predictable.

Two refusals. The second build must equal the first byte for byte, or
the archive is not reproducible and nothing downstream can check it.
And the archive must list more than half as many entries as the tree
tracks: a smoke test that it holds the tagged tree, not an empty or
truncated stream.

Exit status: 0 built, 1 refused, else git's own failing status.
"""

import argparse
import hashlib
import os
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


from belt import findings, workflow_command


class RefusedError(Exception):
    """The archive is refused; the message says why."""


def git(*args: str) -> bytes:
    """Run git in the checkout; a failing git ends the step with its status.

    Returns:
        Its standard output.

    """
    return subprocess.run(["git", *args], stdout=subprocess.PIPE, check=True).stdout


def archive(base: str, version: str, out: Path) -> str:
    """Archive the tag once.

    Returns:
        The archive's sha256.

    """
    git(
        "archive", "--format=tar.gz", f"--prefix={base}/", "-o", str(out), f"v{version}"
    )
    return hashlib.sha256(out.read_bytes()).hexdigest()


def build(env: Mapping[str, str]) -> str:
    """Build, rebuild, compare and count.

    Returns:
        The notice line for the step's log.

    Raises:
        RefusedError: the builds differ, or the archive is too short.

    """
    version = env["VERSION"]
    _, repository = env["GITHUB_REPOSITORY"].split("/")
    base = f"{repository.removeprefix('.')}-{version}"
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    shipped = dist / f"{base}.tar.gz"
    a = archive(base, version, shipped)
    with TemporaryDirectory() as tmp:
        b = archive(base, version, Path(tmp) / f"{base}.check.tar.gz")
    if a != b:
        msg = f"source archive is not deterministic ({a} vs {b})"
        raise RefusedError(msg)
    with tarfile.open(shipped) as tar:
        count = len(tar.getmembers())
    tracked = len(git("ls-files").splitlines())
    if 2 * count <= tracked:
        msg = f"archive lists {count} entries for {tracked} tracked files"
        raise RefusedError(msg)
    return f"{base}.tar.gz: {count} entries, digest {a}"


def main(argv: list[str]) -> int:
    """Run the step.

    Returns:
        The exit status: 0 built, 1 refused, else git's.

    """
    argparse.ArgumentParser(
        prog="belt source-archive", description="Run the step"
    ).parse_args(argv)
    try:
        workflow_command.notice(build(os.environ))
    except RefusedError as e:
        findings.finding("", str(e), annotate=True)
        return 1
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
