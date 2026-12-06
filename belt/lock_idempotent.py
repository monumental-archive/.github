"""The body of `audit:lock-idempotent`: each lock is what `mise lock` writes.

Usage:
  belt lock-idempotent                (in the repository, from its root)

The task's comment in mise/config.toml has the reasons (#899, #904).
The task file keeps the skip, no mise.lock tracked. Each tracked lock
(`mise.lock` or `*/mise.lock`, vendor/ aside) is copied to a scratch
tree with the tracked configs beside it (`mise.toml`, `.mise.toml`,
`config.toml`), and `mise lock` runs THERE, never in the tree. The run
sees an empty MISE_CONFIG_DIR, no MISE_LOCKED, and as its global config
a copy of the delivered belt's `config.toml` (ORG_BELT_DIR), or an
empty file where the lock's directory is the belt itself. The fresh
lock is compared byte for byte with the committed one.

In order:

  ORG_BELT_DIR empty, or naming no config.toml, is red: CANNOT_JUDGE;
  a lock with no tracked config beside it is a stray, counted drifted;
  `mise lock` failing is red: its output, then CANNOT_JUDGE on the lock,
  and the next lock is judged;
  a lock that differs is drifted, its finding naming each [[tools.*]]
  entry that moved (tool#occurrence, compared as TOML), then the diff;
  the working tree changing during the run is red, before and after;
  any drifted lock is red, naming them all.

Every finding is said before the run goes red once (#2500).

Exit 0 every lock is what `mise lock` writes today, else 1.
"""

import argparse
import difflib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import decoded, findings, selections, tracked

TASK = "audit:lock-idempotent"
CONFIGS = ("mise.toml", ".mise.toml", "config.toml")


class LockFailedError(Exception):
    """`mise lock` failed; the text is its output, stderr merged in order."""


def status() -> list[str]:
    """Read the working tree's state, untracked files included.

    Returns:
        `git status --porcelain=v1`'s lines.

    """
    listed = subprocess.run(
        ["git", "status", "--porcelain=v1", "--untracked-files=all"],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return listed.splitlines()


def spelled(state: list[str]) -> list[str]:
    """Indent a working tree's state as a finding's detail.

    Returns:
        One line per changed path, or `(clean)`.

    """
    return [f"  {line}" for line in state or ["(clean)"]]


def entries(text: bytes, where: str) -> dict[str, object]:
    """Key a lock's [[tools.*]] entries by tool and occurrence.

    A tool pinned as an array has several entries: `tool#1`, `tool#2`.

    Returns:
        Each entry's table under its key.

    """
    doc = decoded.load_toml(text)
    tools = decoded.as_object(doc.get("tools", {}), f"{where}: tools")
    keyed: dict[str, object] = {}
    for tool, listed in tools.items():
        for n, entry in enumerate(decoded.as_array(listed, f"{where}: {tool}"), 1):
            keyed[f"{tool}#{n}"] = entry
    return keyed


def moved(committed: dict[str, object], fresh: dict[str, object]) -> list[str]:
    """Name the entries that differ between two locks.

    Returns:
        One line per entry, sorted: dropped, added, or changed.

    """
    named = [f"{k} (dropped)" for k in committed if k not in fresh]
    named += [f"{k} (added)" for k in fresh if k not in committed]
    named += [k for k in committed if k in fresh and committed[k] != fresh[k]]
    return sorted(named)


def drift(lock: str, fresh: Path) -> list[str]:
    """Spell a drifted lock's detail: the entries that moved, then the diff.

    Returns:
        The finding's detail lines.

    """
    old = Path(lock).read_bytes()
    new = fresh.read_bytes()
    named = moved(entries(old, lock), entries(new, str(fresh)))
    if named:
        detail = ["entries that moved (tool#occurrence):", *named]
    else:
        detail = ["the difference is outside every [[tools.*]] entry:"]
    diff = difflib.unified_diff(
        old.decode().splitlines(),
        new.decode().splitlines(),
        lock,
        str(fresh),
        lineterm="",
    )
    return detail + [f"  {line}" for line in diff]


def regenerated(lock: str, scratch: Path, n: int, global_config: Path) -> Path | None:
    """Copy one lock and its configs to scratch and run `mise lock` there.

    Returns:
        The fresh lock; None when no tracked config sits beside it.

    Raises:
        LockFailedError: `mise lock` failed.

    """
    d = Path(lock).parent
    work = scratch / f"tree{n}" / d
    work.mkdir(parents=True)
    shutil.copyfile(lock, work / "mise.lock")
    copied = [c for c in CONFIGS if tracked.has(str(d / c))]
    for c in copied:
        shutil.copyfile(d / c, work / c)
    if not copied:
        return None
    env = {k: v for k, v in os.environ.items() if k != "MISE_LOCKED"}
    env |= {
        "MISE_CONFIG_DIR": str(scratch / "conf"),
        "MISE_GLOBAL_CONFIG_FILE": str(global_config),
        "MISE_TRUSTED_CONFIG_PATHS": str(scratch),
    }
    done = subprocess.run(
        ["mise", "lock"],
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if done.returncode:
        raise LockFailedError(done.stdout)
    return work / "mise.lock"


def main(argv: list[str]) -> int:
    """Regenerate each tracked lock in scratch and red on any difference.

    Returns:
        0 when every lock is what `mise lock` writes today, else 1.

    """
    argparse.ArgumentParser(prog=TASK, description=__doc__).parse_args(argv)
    locks = selections.selected("mise-locks")
    belt_dir = os.environ.get("ORG_BELT_DIR")
    if not belt_dir or not (Path(belt_dir) / "config.toml").is_file():
        findings.finding(
            "",
            "CANNOT_JUDGE — the belt did not arrive",
            [
                "(ORG_BELT_DIR is empty). Every lock was resolved under the belt's",
                "settings, so a run without it would judge a different resolver.",
            ],
        )
        return 1
    belt = Path(belt_dir).resolve()
    before = status()
    drifted: list[str] = []
    unjudged: list[str] = []
    with tempfile.TemporaryDirectory() as made:
        scratch = Path(made).resolve()
        (scratch / "conf").mkdir()
        (scratch / "belt").mkdir()
        shutil.copyfile(belt / "config.toml", scratch / "belt" / "config.toml")
        (scratch / "empty.toml").touch()
        for n, lock in enumerate(locks, 1):
            here = Path(lock).parent.resolve()
            chosen = "empty.toml" if here == belt else "belt/config.toml"
            try:
                fresh = regenerated(lock, scratch, n, scratch / chosen)
            except LockFailedError as failed:
                print(failed, end="", file=sys.stderr)
                findings.finding(
                    "",
                    f"CANNOT_JUDGE {lock} — `mise lock` failed in",
                    ["scratch (above). Not judged, not passed."],
                )
                unjudged.append(lock)
                continue
            if fresh is None:
                findings.finding(
                    "",
                    f"{lock} has no tracked config beside it —",
                    [
                        "nothing to regenerate it from. A lock without its config is a",
                        "stray; delete it or commit the config that produced it.",
                    ],
                )
                drifted.append(lock)
            elif Path(lock).read_bytes() == fresh.read_bytes():
                print(f"{TASK}: {lock} is what `mise lock` writes today")
            else:
                drifted.append(lock)
                findings.finding(
                    "",
                    f"{lock} is NOT what `mise lock` writes today.",
                    drift(lock, fresh),
                )
    after = status()
    changed = before != after
    if changed:
        findings.finding(
            "",
            "the working tree CHANGED during the check —",
            [
                "it must run entirely in scratch. Before:",
                *spelled(before),
                "After:",
                *spelled(after),
            ],
        )
    if drifted:
        findings.finding(
            "",
            f"drifted from today's resolution: {' '.join(drifted)}",
            [
                "Regenerating is not the whole fix, and that is the accepted cost",
                "(#904): prove the newly resolved assets actually run (#899 ran every",
                "binary in ubuntu:24.04 on both architectures), then commit the lock",
                "in a change of its own.",
            ],
        )
    if unjudged or changed or drifted:
        return 1
    print(f"{TASK}: ok — {len(locks)} lock(s), working tree unchanged")
    return 0
