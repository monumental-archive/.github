r"""audit:canon-pins: every canon reference against the canon's latest tag.

    belt canon-lag

The alarm on the Renovate mechanism (#133); the task's comment in
mise/config.toml has the history. The canon is `belt identity`'s owner
and repo. The walk:

1. the canon's `v*` tags, in `sort -V` order; none is a skip, by name;
2. the tree's canon references: in each tracked YAML file (vendor/
   aside), the `# vX.Y.Z` on a `uses: <canon>/` line not commented
   before the `uses:`, and, in a file naming `github.com/<canon>`,
   each version on a `ref: v…` line; in each tracked Renovate config,
   the `#vX.Y.Z` of a `github><canon>#` preset; none is a skip, by
   name;
3. a reference behind the latest tag is red only once the EARLIEST tag
   newer than it is over 24 hours old (#310 finding 1). An age that
   could not be read is its own red, staleness UNKNOWN, never "over
   24h" (#349 finding 11): a finding's evidence is the read that
   produced it.

Exit 0 with one line, or the post-release window's four; 1 with the
finding.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    belt_current,
    canon_pins,
    decoded,
    findings,
    identity,
    tracked,
    typed_std,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

TASK = "audit:canon-pins"
GRACE = 86400
HOUR = 3600
VERSION = r"v[0-9][0-9.]*"
TAG = re.compile(rf"refs/tags/({VERSION})$")
TAGGED = re.compile(VERSION)
COMMENTED = re.compile(rf"# ({VERSION})")
REF = re.compile(rf"^{canon_pins.SPACE}*ref:{canon_pins.SPACE}*v[0-9]")
STAMP = "%Y-%m-%dT%H:%M:%SZ"
YAML = (":!vendor/**", "*.yml", "*.yaml")
RENOVATE = (":!vendor/**", "renovate.json", "*/renovate.json", ".github/renovate.json")


class Args(argparse.Namespace):
    """The command takes no argument."""


@dataclass(frozen=True)
class Done:
    """What one `git` or `gh` call gave: its status and standard output."""

    status: int
    out: str


def run(argv: Sequence[str]) -> Done:
    """Run one `git` or `gh` call, its stderr the task's own.

    Returns:
        Its status and its standard output.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    done = subprocess.run(
        [typed_std.on_path(argv[0]), *argv[1:]],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    return Done(done.returncode, done.stdout)


def canon_tags(canon: str) -> list[str] | None:
    """List the canon's release tags, oldest first.

    Returns:
        Each `v*` tag in `sort -V` order, or None when git cannot list them.

    """
    done = run(["git", "ls-remote", "--tags", f"https://github.com/{canon}", "v[0-9]*"])
    if done.status:
        return None
    found = [m.group(1) for line in done.out.splitlines() if (m := TAG.search(line))]
    return sorted(found, key=belt_current.key)


def references(canon: str, root: Path | None = None) -> list[tuple[str, str]]:
    """Extract a tree's canon references.

    Returns:
        Each reference as (file, version), file by file in git's order.

    """
    literal = re.escape(canon)
    pin = re.compile(rf"^[^#]*uses:{canon_pins.SPACE}*{literal}/")
    preset = re.compile(rf"github>{literal}#({VERSION})")
    base = Path() if root is None else root
    found: list[tuple[str, str]] = []
    for name in tracked.tracked(*YAML, root=root):
        text = canon_pins.read(base / name)
        lines = text.split("\n")
        found += [
            (name, m.group(1))
            for line in lines
            if pin.match(line)
            for m in COMMENTED.finditer(line)
        ]
        if f"github.com/{canon}" in text:
            found += [
                (name, m.group(0))
                for line in lines
                if REF.match(line)
                for m in TAGGED.finditer(line)
            ]
    for name in tracked.tracked(*RENOVATE, root=root):
        text = canon_pins.read(base / name)
        found += [(name, m.group(1)) for m in preset.finditer(text)]
    return found


def age(canon: str, tag: str) -> int | None:
    """Ask how long ago the commit `tag` names was committed.

    Returns:
        Whole seconds, or None when the read, its date or its sign fails.

    """
    done = run(["gh", "api", f"repos/{canon}/commits/{tag}"])
    if done.status:
        return None
    try:
        commit = decoded.as_object(decoded.load_json(done.out), "the commit")
        inner = decoded.as_object(commit.get("commit"), "commit")
        committer = decoded.as_object(inner.get("committer"), "committer")
        date = decoded.as_str(committer.get("date"), "date")
        stamp = datetime.strptime(date, STAMP).replace(tzinfo=UTC)
    except decoded.UndecodableError, ValueError:
        return None
    seconds = int(time.time() - stamp.timestamp())
    return seconds if seconds >= 0 else None


@dataclass
class Lag:
    """The stale references, judged by the age of the tag that left them behind."""

    canon: str
    tags: list[str]
    stale: str

    def judge(self) -> int:
        """Measure each distinct stale version, then say what was measured.

        Returns:
            0 inside the post-release window; 1 past it, or unmeasured.

        """
        red = False
        unmeasured = ""
        oldest = 0
        versions = {v.rsplit(":", 1)[1] for v in self.stale.split()}
        for v in sorted(versions, key=belt_current.key):
            newer = self.tags[self.tags.index(v) + 1 :] if v in self.tags else []
            if not newer:
                unmeasured += f" {v}(no successor tag resolved)"
                continue
            succ = newer[0]
            seconds = age(self.canon, succ)
            if seconds is None:
                unmeasured += (
                    f" {v}(age lookup failed: repos/{self.canon}/commits/{succ})"
                )
                continue
            red = red or seconds >= GRACE
            oldest = max(oldest, seconds)
        latest = self.tags[-1]
        if not red and not unmeasured:
            print(
                f"{TASK}: post-release window — canon at {latest}, references"
                f" stale for {oldest // HOUR}h:{self.stale}"
            )
            print("  the lag is structural (#227): a commit cannot contain its own")
            print("  release SHA, and Renovate's chore(canon) bump closes it in one")
            print("  bot cycle. Red only past the 24h grace (#290, #310).")
            return 0
        if red:
            findings.finding(
                "",
                f"references behind canon {latest}, MEASURED over the 24h grace"
                f" (oldest {oldest // HOUR}h):{self.stale}",
                [
                    "Outside the post-release grace — Renovate should have bumped",
                    "these within one bot cycle. Check the Renovate dashboard and",
                    "default.json's first-party rules before bumping by hand",
                    "(#133, #290, #310).",
                ],
            )
        if unmeasured:
            findings.finding(
                "",
                "staleness age UNKNOWN — the lookup failed, no duration was"
                f" measured:{unmeasured}",
                [
                    "Unknown staleness is not fresh (fail closed), but it is not",
                    "'over 24h' either — fix the read (GH_TOKEN present? API up?)",
                    "and re-run before concluding anything about Renovate (#349 f11).",
                ],
            )
        return 1


def main(argv: list[str]) -> int:
    """Compare this tree's canon references with the canon's latest tag.

    Returns:
        0 when every reference is current, inside the grace, or there is
        nothing to compare; 1 on a finding.

    """
    argparse.ArgumentParser(
        prog="belt canon-lag",
        description="Compare this tree's canon references with the canon's latest tag",
    ).parse_args(argv, namespace=Args())
    try:
        canon = f"{identity.field('owner')}/{identity.field('repo')}"
    except identity.IdentityError as err:
        findings.finding("", str(err))
        return 1
    tags = canon_tags(canon)
    if tags is None:
        findings.finding("", f"could not list the tags of https://github.com/{canon}")
        return 1
    if not tags:
        print(f"{TASK}: canon has no tags, skipped")
        return 0
    claims = references(canon)
    if not claims:
        print(f"{TASK}: no canon references, skipped")
        return 0
    latest = tags[-1]
    stale = "".join(f" {name}:{v}" for name, v in claims if v != latest)
    if stale:
        return Lag(canon, tags, stale).judge()
    print(f"{TASK}: {len(claims)} canon references, all at {latest}")
    return 0
