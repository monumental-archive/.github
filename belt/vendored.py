"""Every tracked file under vendor/ is pinned to what its upstream published.

The belt's linters skip vendor/ on purpose: vendored text is someone
else's, and linting it would mean editing it. Skipping it left nothing
asking what is there, so a tracked file under vendor/ was checked by
nothing at all. This is that missing half (#1160). A manifest,
PINNED.toml, names an upstream commit or archive, and the files taken
from it:

    repo = "https://github.com/<owner>/<repo>"
    commit = "<40 hex characters>"
    upstream_path = "<path in that repository>"

    [files]
    "<path relative to the manifest>" = "<sha256>"

    [omitted]
    "<path>" = "<why it was not taken>"

Work published as an archive, with no repository and commit to name,
states the archive in place of `repo` and `commit` (#3917):

    archive = "<the http or https address it is published at>"
    sha256 = "<the archive's own sha256>"
    upstream_path = "<path in that archive>"

The rules, each red with its own message:

  1. A tracked file under vendor/ is covered by the PINNED.toml in its
     own directory, or else the nearest one in an ancestor that is
     still under that vendor/ directory. No covering manifest is red.
  2. A manifest states upstream_path and one source: repo and commit,
     or archive and sha256. A key missing is red, and so are keys of
     both sources. commit is a full 40-character SHA: a branch, a tag
     or a short SHA moves. archive is an http or https address: it is
     never opened, and the hashes hold the bytes. sha256 is 64
     lowercase hex characters.
  3. Every tracked file a manifest covers, other than the manifest, is
     listed under [files] with its sha256. Unlisted is red, listed and
     untracked is red, listed and different is red, and a [files]
     value that is not a sha256 is red.

[omitted] is a record of files deliberately not taken. It is parsed
past and never checked: whether upstream still has them is a question
about upstream. The manifest is read by `decoded.toml_file`, the
belt's one TOML reader: a manifest it refuses (a line that is not
TOML, a path listed twice) is red with tomllib's line and fault, and
nothing it covers is verified.

OFFLINE BY CONSTRUCTION. Nothing here fetches upstream, so nothing here
proves the pinned commit or archive really holds these bytes, nor that
the archive at that address has that sha256: that is review's job, when
the manifest is written. What the gate proves is that the tree has not
moved since. Tracked files only, hashed as they stand in the working
tree.

  nothing tracked under a vendor/ directory: a skip, exit 0;
  every file verified: a count, exit 0;
  any rule broken: one finding per break, then a summary, exit 1.

Usage:
  belt vendored

Stdlib only, and git.
"""

from __future__ import annotations

import argparse
import hashlib
import posixpath
import re
from pathlib import Path, PurePosixPath

from belt import decoded, findings, tracked, workflow_command
from belt.skipped import skipped

EXIT_RED = 1
MANIFEST = "PINNED.toml"
VENDORED = ":(glob)**/vendor/**"
SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)
COMMIT = re.compile(r"[0-9a-f]{40}", re.ASCII)
ADDRESS = re.compile(r"https?://[^/\s]\S*")


def vendor_root(path: str) -> str:
    """Name the outermost vendor/ directory a path sits under.

    Returns:
        The path up to and including its first `vendor` component.

    """
    parts = PurePosixPath(path).parts
    return "/".join(parts[: parts.index("vendor") + 1])


def text(table: dict[str, object], key: str) -> str | None:
    """Read one string key of a manifest's head.

    Returns:
        Its value, or None when it is absent or not a string.

    """
    value = table.get(key)
    return value if isinstance(value, str) else None


class Lint:
    """One run's findings and counts."""

    def __init__(self) -> None:
        """Start with nothing found."""
        self.problems = 0
        self.verified = 0

    def red(self, message: str) -> None:
        """Report one broken rule."""
        findings.finding("", message)
        self.problems += 1

    def covering(self, path: str, manifests: set[str]) -> str | None:
        """Find the manifest that covers a vendored file.

        The manifests are the tracked ones under a vendor/ directory, so
        none is above the file's vendor root.

        Returns:
            The directory of the nearest PINNED.toml at or above the
            file's own; None, reported, when there is none.

        """
        for directory in map(str, PurePosixPath(path).parents):
            if f"{directory}/{MANIFEST}" in manifests:
                return directory
        self.red(
            f"{path} has no PINNED.toml in its directory or any ancestor under "
            f"{vendor_root(path)}/ — vendored text must be pinned to an upstream"
            " commit or archive"
        )
        return None

    def check(self, manifest: str, covered: list[str]) -> None:
        """Hold one manifest's keys and [files] to the tree it covers."""
        mdir = posixpath.dirname(manifest)
        try:
            head = decoded.toml_file(Path(manifest))
            files = decoded.as_object(head.get("files", {}), "[files]")
        except decoded.UndecodableError as err:
            self.red(f"{manifest} cannot be read: {err}")
            return
        self.keys(manifest, head)
        entries = self.entries(manifest, files)
        for path, want in entries.items():
            if path in covered:
                self.verify(manifest, f"{mdir}/{path}", want)
            else:
                self.red(
                    f"{mdir}/{path} is listed in {manifest} but not tracked under it"
                )
        for rel in covered:
            if rel not in files:
                self.red(f"{mdir}/{rel} is tracked but not listed in {manifest}")

    def entries(self, manifest: str, files: dict[str, object]) -> dict[str, str]:
        """Read [files], reporting each value that is not a sha256.

        Returns:
            Each well-formed entry, path to sha256.

        """
        good: dict[str, str] = {}
        for path, want in files.items():
            if isinstance(want, str) and SHA256.fullmatch(want):
                good[path] = want
            else:
                self.red(
                    f'{manifest} lists "{path}", which is not a "<path>" = '
                    '"<sha256>" entry (64 lowercase hex characters)'
                )
        return good

    def keys(self, manifest: str, head: dict[str, object]) -> None:
        """Hold a manifest to one whole source, a commit or an archive.

        A manifest with a key of neither is held to a commit's.
        """
        repository = [key for key in ("repo", "commit") if key in head]
        archive = [key for key in ("archive", "sha256") if key in head]
        for key in ("upstream_path",) if archive else ("repo", "upstream_path"):
            if not text(head, key):
                self.red(f"{manifest} is missing required key '{key}'")
        if repository and archive:
            self.red(
                f"{manifest} states both '{repository[0]}' and '{archive[0]}' — "
                "its source is an upstream commit or an archive, never both"
            )
        elif archive:
            self.pin(
                manifest,
                head,
                "archive",
                ADDRESS,
                "an http or https address is required",
            )
            self.pin(
                manifest,
                head,
                "sha256",
                SHA256,
                "the archive's own sha256 is required, 64 lowercase hex characters",
            )
        else:
            self.pin(
                manifest,
                head,
                "commit",
                COMMIT,
                "a full 40-character commit SHA is required; a branch, a tag or a "
                "short SHA moves",
            )

    def pin(
        self,
        manifest: str,
        head: dict[str, object],
        key: str,
        form: re.Pattern[str],
        required: str,
    ) -> None:
        """Report one key of a source that is missing or not of its form."""
        value = text(head, key)
        if value is None:
            self.red(f"{manifest} is missing required key '{key}'")
        elif not form.fullmatch(value):
            self.red(f"{manifest} pins {key} '{value}' — {required}")

    def verify(self, manifest: str, path: str, want: str) -> None:
        """Hash one listed, tracked file against its manifest's sha256."""
        file = Path(path)
        if not file.is_file():
            self.red(f"{path} is tracked but absent from the working tree")
            return
        if hashlib.sha256(file.read_bytes()).hexdigest() != want:
            self.red(
                f"{path} does not match its sha256 in {manifest} (edited in place, "
                "or re-fetched without updating the manifest)"
            )
            return
        self.verified += 1


def main(argv: list[str]) -> int:
    """Verify every tracked file under a vendor/ directory against its pin.

    Returns:
        0 on a skip or a pass, EXIT_RED on any broken rule; argparse's 2
        on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt vendored",
        description="Every tracked file under vendor/ matches its PINNED.toml",
    ).parse_args(argv)
    task = findings.task_name()
    files = tracked.tracked(VENDORED)
    if not files:
        return skipped("no tracked file under a vendor/ directory")
    manifests = [f for f in files if posixpath.basename(f) == MANIFEST]
    known = set(manifests)
    covered: dict[str, list[str]] = {m: [] for m in manifests}
    lint = Lint()
    for path in files:
        if path in known:
            continue
        directory = lint.covering(path, known)
        if directory is not None:
            covered[f"{directory}/{MANIFEST}"].append(path[len(directory) + 1 :])
    for manifest in manifests:
        lint.check(manifest, covered[manifest])
    counted = f"{lint.verified} files verified against {len(manifests)} manifests"
    if lint.problems:
        findings.finding(
            "",
            f"{counted}, {lint.problems} problems above",
            [
                (
                    "vendored text is verified, never linted: re-fetch from a full "
                    "commit or an archive and update PINNED.toml in the same change"
                )
            ],
        )
        return EXIT_RED
    workflow_command.say(f"{task}: {counted}")
    return 0
