"""Every tracked file under vendor/ is pinned to its upstream commit (#1160).

The belt's linters skip vendor/ on purpose: vendored text is someone
else's, and linting it would mean editing it. Skipping it left nothing
asking what is there, so a tracked file under vendor/ was checked by
nothing at all. This is that missing half. It generalises the private
repository's scripts/check-vendored-pins.sh, which covered one
subdirectory and only `.md` files, and reads the same manifest format
unchanged:

    repo = "https://github.com/<owner>/<repo>"
    commit = "<40 hex characters>"
    upstream_path = "<path in that repository>"

    [files]
    "<path relative to the manifest>" = "<sha256>"

    [omitted]
    "<path>" = "<why it was not taken>"

The rules, each red with its own message:

  1. A tracked file under vendor/ is covered by the PINNED.toml in its
     own directory, or else the nearest one in an ancestor that is
     still under that vendor/ directory. No covering manifest is red.
  2. A manifest states repo, commit and upstream_path, and commit is a
     full 40-character SHA. A branch, a tag or a short SHA moves.
  3. Every tracked file a manifest covers, other than the manifest, is
     listed under [files] with its sha256. Unlisted is red, listed and
     untracked is red, listed and different is red, and a [files] line
     that is not a `"<path>" = "<sha256>"` entry is red by its line.

[omitted] is a record of files deliberately not taken. It is parsed
past and never checked: whether upstream still has them is a question
about upstream. The manifest is read line by line, as the format's
first reader did, so a red names the line it is on.

OFFLINE BY CONSTRUCTION. Nothing here fetches upstream, so nothing here
proves the pinned commit really holds these bytes: that is review's
job, when the manifest is written. What the gate proves is that the
tree has not moved since. Tracked files only, hashed as they stand in
the working tree.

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
from pathlib import Path

from belt import findings, tracked

EXIT_RED = 1
MANIFEST = "PINNED.toml"
VENDORED = ":(glob)**/vendor/**"
KEYS = ("repo", "upstream_path")
KEY = re.compile(r'(repo|commit|upstream_path)\s*=\s*"([^"]*)"\s*', re.ASCII)
SECTION = re.compile(r"\[([^]]*)\]\s*", re.ASCII)
ENTRY = re.compile(r'"([^"]+)"\s*=\s*"([0-9a-f]{64})"\s*', re.ASCII)
SKIPPED = re.compile(r"\s*(#|$)", re.ASCII)
COMMIT = re.compile(r"[0-9a-f]{40}", re.ASCII)


def vendor_root(path: str) -> str:
    """Name the outermost vendor/ directory a path sits under.

    A covering manifest is looked for up to and including it, never
    above it.

    Returns:
        `vendor`, or the text before the path's first `/vendor/` and
        then `/vendor`.

    """
    if path.startswith("vendor/"):
        return "vendor"
    return path.split("/vendor/", 1)[0] + "/vendor"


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

        Returns:
            The directory of the nearest PINNED.toml at or above the
            file's own, no higher than its vendor root; None, reported,
            when there is none.

        """
        root = vendor_root(path)
        directory = posixpath.dirname(path)
        while True:
            if f"{directory}/{MANIFEST}" in manifests:
                return directory
            if directory == root:
                break
            directory = posixpath.dirname(directory)
        self.red(
            f"{path} has no PINNED.toml in its directory or any ancestor under "
            f"{root}/ — vendored text must be pinned to an upstream commit"
        )
        return None

    def check(self, manifest: str, covered: list[str]) -> None:
        """Hold one manifest's keys and [files] to the tree it covers."""
        mdir = posixpath.dirname(manifest)
        head, entries = self.read(manifest)
        self.keys(manifest, head)
        for path, want in entries.items():
            if path in covered:
                self.verify(manifest, f"{mdir}/{path}", want)
            else:
                self.red(
                    f"{mdir}/{path} is listed in {manifest} but not tracked under it"
                )
        for rel in covered:
            if rel not in entries:
                self.red(f"{mdir}/{rel} is tracked but not listed in {manifest}")

    def read(self, manifest: str) -> tuple[dict[str, str], dict[str, str]]:
        """Read a manifest line by line, reporting each bad [files] line.

        A head key read twice keeps its last value; a line in the head
        that is not one of the three keys, and every table but [files],
        is parsed past.

        Returns:
            The head's keys, then [files]' entries, path to sha256.

        """
        head: dict[str, str] = {}
        entries: dict[str, str] = {}
        section = ""
        text = Path(manifest).read_bytes().decode("utf-8", "surrogateescape")
        lines = text.split("\n")
        if not lines[-1]:
            lines.pop()
        for lineno, line in enumerate(lines, start=1):
            if SKIPPED.match(line):
                continue
            if found := SECTION.fullmatch(line):
                section = found[1]
            elif not section:
                if found := KEY.fullmatch(line):
                    head[found[1]] = found[2]
            elif section == "files":
                self.entry(manifest, lineno, line, entries)
        return head, entries

    def keys(self, manifest: str, head: dict[str, str]) -> None:
        """Report each required key missing, then a commit that moves."""
        for key in KEYS:
            if not head.get(key):
                self.red(f"{manifest} is missing required key '{key}'")
        if "commit" not in head:
            self.red(f"{manifest} is missing required key 'commit'")
        elif not COMMIT.fullmatch(head["commit"]):
            self.red(
                f"{manifest} pins commit '{head['commit']}' — a full 40-character "
                "commit SHA is required; a branch, a tag or a short SHA moves"
            )

    def entry(
        self, manifest: str, lineno: int, line: str, entries: dict[str, str]
    ) -> None:
        """Read one [files] line into `entries`, or report why it is not one."""
        found = ENTRY.fullmatch(line)
        if not found:
            self.red(
                f'{manifest}:{lineno} is not a "<path>" = "<sha256>" entry '
                "(64 lowercase hex characters)"
            )
            return
        path = found[1]
        if path in entries:
            mdir = posixpath.dirname(manifest)
            self.red(f"{mdir}/{path} is listed twice in {manifest}")
            return
        entries[path] = found[2]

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
        print(f"{task}: no tracked file under a vendor/ directory, skipped", flush=True)
        return 0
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
                    "vendored text is verified, never linted: re-fetch at a full "
                    "commit and update PINNED.toml in the same change"
                )
            ],
        )
        return EXIT_RED
    print(f"{task}: {counted}", flush=True)
    return 0
