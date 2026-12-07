r"""How far a tree's canon references lag the canon's latest tag.

audit:org-pins' judgment (belt/org_pins.py), for each repository it
clones (#310 finding 1). A library, not a command:

- `canon_tags`: the canon's `v*` tags, in `sort -V` order;
- `references`: a tree's canon references. In each tracked YAML file
  (vendor/ aside), the `# vX.Y.Z` on a `uses: <canon>/` line not
  commented before the `uses:`, and, in a file naming
  `github.com/<canon>`, each version on a `ref: v…` line; in each
  tracked Renovate config, the `#vX.Y.Z` of a `github><canon>#` preset;
- `measure`: each distinct stale version aged by the EARLIEST tag newer
  than it, past the grace once that tag is 24 hours old. An age that
  cannot be read is unmeasured, said with why, never an age: an answer
  that does not read carries the reader's reason (#1676).

Every `git` and `gh` call goes through `run`, the one place a row
replaces with its stand-in for GitHub.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from belt import canon_pins, decoded, tracked

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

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
PART = re.compile(r"(\d+)")


def key(version: str) -> list[int | str]:
    """Order a version as `sort -V` does: digit runs as numbers.

    Split on its digit runs, a version alternates text and digits, text
    first and last (either may be empty), so two keys hold the same
    kind at every place they share.

    Returns:
        The version's parts: its text runs as written, its digit runs
        as numbers.

    """
    return [
        int(part) if place % 2 else part
        for place, part in enumerate(PART.split(version))
    ]


@dataclass(frozen=True)
class Done:
    """What one `git` or `gh` call gave: its status and standard output."""

    status: int
    out: bytes


def run(argv: Sequence[str], env: Mapping[str, str] | None = None) -> Done:
    """Run one `git` or `gh` call with `env` (the process's when None).

    Its stderr is the task's own.

    Returns:
        Its status and its standard output.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    done = subprocess.run(
        argv, stdout=subprocess.PIPE, env=None if env is None else dict(env)
    )
    return Done(done.returncode, done.stdout)


def canon_tags(canon: str, env: Mapping[str, str] | None = None) -> list[str] | None:
    """List the canon's release tags, oldest first.

    Returns:
        Each `v*` tag in `sort -V` order, or None when git cannot list them.

    """
    done = run(
        ["git", "ls-remote", "--tags", f"https://github.com/{canon}", "v[0-9]*"], env
    )
    if done.status:
        return None
    listed = done.out.decode().splitlines()
    found = [m.group(1) for line in listed if (m := TAG.search(line))]
    return sorted(found, key=key)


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


def age(canon: str, tag: str, env: Mapping[str, str] | None = None) -> int | None:
    """Ask how long ago the commit `tag` names was committed.

    Returns:
        Whole seconds, or None when the read fails or the date is ahead
        of the clock.

    Raises:
        UndecodableError: the answer, or its date, does not read, with
        the reader's reason (#1676).

    """
    done = run(["gh", "api", f"repos/{canon}/commits/{tag}"], env)
    if done.status:
        return None
    doc = decoded.as_object(decoded.load_json(done.out), "the commit")
    commit = decoded.as_object(doc.get("commit"), "commit")
    committer = decoded.as_object(commit.get("committer"), "commit.committer")
    date = decoded.as_str(committer.get("date"), "commit.committer.date")
    try:
        stamp = datetime.strptime(date, STAMP).replace(tzinfo=UTC)
    except ValueError as err:
        msg = f"commit.committer.date: {err}"
        raise decoded.UndecodableError(msg) from None
    seconds = int(time.time() - stamp.timestamp())
    return seconds if seconds >= 0 else None


@dataclass
class Measured:
    """How long the stale versions have been catchable, and what was not measured."""

    oldest: int = 0
    past: bool = False
    unmeasured: list[str] = field(default_factory=list)


def measure(
    canon: str,
    tags: list[str],
    versions: set[str],
    env: Mapping[str, str] | None = None,
) -> Measured:
    """Age each distinct stale version by the EARLIEST tag newer than it.

    The grace is staleness duration, not releases behind (#310 finding
    1): past it once that tag is 24 hours old. A version with no newer
    tag, or an age that cannot be read, is unmeasured, said with why.

    Returns:
        The oldest age measured, whether any is past the grace, and
        each unmeasured version.

    """
    measured = Measured()
    for v in sorted(versions, key=key):
        newer = tags[tags.index(v) + 1 :] if v in tags else []
        if not newer:
            measured.unmeasured.append(f"{v}(no successor tag resolved)")
            continue
        lookup = f"age lookup failed: repos/{canon}/commits/{newer[0]}"
        try:
            seconds = age(canon, newer[0], env)
        except decoded.UndecodableError as err:
            measured.unmeasured.append(f"{v}({lookup}: {err})")
            continue
        if seconds is None:
            measured.unmeasured.append(f"{v}({lookup})")
            continue
        measured.past = measured.past or seconds >= GRACE
        measured.oldest = max(measured.oldest, seconds)
    return measured
