"""Build a release's source archive twice and prove it deterministic.

The source-archive class's build step (#1384 moved it here from the
workflow's shell, refusals unchanged). Run from the checked-out tag
with VERSION and GITHUB_REPOSITORY; writes dist/<name>-<VERSION>.tar.gz,
`git archive` of the tag `v<VERSION>` under that same prefix.

The name is the repository's, after the owner, with a leading dot
stripped: the .github repository would otherwise get a hidden-file
basename, so its asset is visible and predictable.

Three refusals of the archive. The second build must equal the first byte
for byte, or the archive is not reproducible and nothing downstream can
check it. It must read whole as a gzipped tar. And it must list more
than half as many entries as the tree tracks: a smoke test that it holds
the tagged tree, not an empty or truncated stream.

Exit status: 0 built, 1 refused, git's own refusal among them.
"""

import argparse
import gzip
import hashlib
import tarfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from belt import findings, inputs, tracked, workflow_command


def archive(base: str, version: str, out: Path) -> str:
    """Archive the tag once.

    Returns:
        The archive's sha256.

    """
    tag = f"v{version}"
    command = ["archive", "--format=tar.gz", f"--prefix={base}/", "-o", str(out), tag]
    tracked.answer(f"archive {tag}", command)
    return hashlib.sha256(out.read_bytes()).hexdigest()


def entries(shipped: Path) -> int:
    """Count what an archive lists, reading it to its end.

    Its end is past the tar's own, where gzip checks its length and
    checksum, so one cut short anywhere is refused.

    Returns:
        How many entries it has, directories among them.

    Raises:
        findings.RefusedError: it does not read whole as a gzipped tar.

    """
    try:
        with (
            gzip.open(shipped) as stream,
            tarfile.open(fileobj=stream, mode="r:") as tar,
        ):
            count = len(tar.getmembers())
            while stream.read1():
                pass
            return count
    except (tarfile.TarError, EOFError, gzip.BadGzipFile, zlib.error) as error:
        raise findings.RefusedError(
            f"the archive does not read: {error}", annotate=True
        ) from error


def build() -> str:
    """Build, rebuild, compare and count.

    An input not set, or a repository that is not `owner/name`, is the
    reader's refusal.

    Returns:
        The notice line for the step's log.

    Raises:
        findings.RefusedError: the builds differ, or the archive is too
            short; one that does not read is `entries`'s.

    """
    version = inputs.required("VERSION")
    repository = inputs.repository(inputs.required("GITHUB_REPOSITORY")).name
    base = f"{repository.removeprefix('.')}-{version}"
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    shipped = dist / f"{base}.tar.gz"
    a = archive(base, version, shipped)
    with TemporaryDirectory() as tmp:
        b = archive(base, version, Path(tmp) / f"{base}.check.tar.gz")
    if a != b:
        raise findings.RefusedError(
            f"source archive is not deterministic ({a} vs {b})", annotate=True
        )
    count = entries(shipped)
    files = len(tracked.tracked())
    if 2 * count <= files:
        raise findings.RefusedError(
            f"archive lists {count} entries for {files} tracked files", annotate=True
        )
    return f"{base}.tar.gz: {count} entries, digest {a}"


def main(argv: list[str]) -> int:
    """Run the step.

    Returns:
        The exit status: 0 built, 1 refused.

    """
    argparse.ArgumentParser(
        prog="belt source-archive", description="Run the step"
    ).parse_args(argv)
    workflow_command.notice(build())
    return 0
