"""The body of `audit:lock-idempotent`: each lock is what `mise lock` writes.

Usage:
  belt lock-idempotent                (in the repository, from its root)

The task's comment in mise/config.toml has the reasons (#899, #904).
No mise.lock tracked is a skip, said so. Each tracked lock
(`mise.lock` or `*/mise.lock`, vendor/ aside) is copied to a scratch
tree with the tracked configs beside it (`mise.toml`, `.mise.toml`,
`config.toml`) and the tracked files under `.mise/locks/` there, the
trees of its `npm:` tools (#3280), and `mise lock` runs THERE, never in
the tree. mise keeps a tree it finds and resolves again one it does
not, which any newer dependency would then move. The run
sees an empty MISE_CONFIG_DIR, MISE_LOCKED=0, since the belt's own
`locked` would lock it otherwise (#3336), and as its global config a
copy of the belt's `config.toml` (the package's own tree, belt/tree.py),
or an empty file where the lock's directory is the belt itself. The
fresh lock is compared byte for byte with the committed one.

In order:

  a lock, config or tree file that cannot be read is a refusal naming
  it, written, and the next lock is judged;
  a lock with no tracked config beside it is a stray, counted drifted;
  `mise lock` failing is a refusal: its output, then CANNOT_JUDGE on the
  lock, written, and the next lock is judged;
  a lock that differs is drifted, its finding naming each [[tools.*]]
  entry that moved (tool#occurrence, compared as TOML), then the diff;
  the working tree changing during the run is red, before and after;
  any drifted lock is red, naming them all.

Every finding is said before the run goes red once (#2500).

With LOCK_CANDIDATES set to a directory, each drifted lock that was
regenerated (a stray has nothing to hand over) is written there at its
own repository path, and its finding's words, the entries that moved
without the diff, are added to the summary beside that directory,
`<LOCK_CANDIDATES>.md` (#2728). repo-dependencies.yml hands both to
its `propose-lock` job, which proposes them as a pull request, so the
proposal is the very file this run judged. Unset or empty, nothing is
written. The tree is never written, and the run is red on any drift.

Exit 0 when every lock is what `mise lock` writes today or none is
tracked, else 1.
"""

import argparse
import difflib
import enum
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import decoded, findings, selections, tracked
from belt.lock_platforms import readable
from belt.skipped import Skip, skipped
from belt.tree import MISE

TASK = "audit:lock-idempotent"
CONFIGS = ("mise.toml", ".mise.toml", "config.toml")


class Verdict(enum.Enum):
    """What regenerating one lock showed."""

    SAME = enum.auto()
    DRIFTED = enum.auto()
    UNJUDGED = enum.auto()


def status() -> list[str]:
    """Read the working tree's state, untracked files included.

    Returns:
        `git status --porcelain=v1`'s lines.

    """
    command = ["status", "--porcelain=v1", "--untracked-files=all"]
    return os.fsdecode(tracked.answer("read the tree's state", command)).splitlines()


def spelled(state: list[str]) -> list[str]:
    """Indent a working tree's state as a finding's detail.

    Returns:
        One line per changed path, or `(clean)`.

    """
    return [f"  {line}" for line in state or ["(clean)"]]


def entries(doc: dict[str, object], where: str) -> dict[str, object]:
    """Key a lock's [[tools.*]] entries by tool and occurrence.

    A tool pinned as an array has several entries: `tool#1`, `tool#2`.

    Returns:
        Each entry's table under its key.

    """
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


def drift(lock: str, fresh: Path) -> tuple[list[str], list[str]]:
    """Spell a drifted lock's detail: the entries that moved, then the diff.

    Returns:
        The lines naming the entries that moved, and the diff's lines.

    """
    old = Path(lock)
    named = moved(
        entries(decoded.toml_file(old), lock),
        entries(decoded.toml_file(fresh), str(fresh)),
    )
    if named:
        detail = ["entries that moved (tool#occurrence):", *named]
    else:
        detail = ["the difference is outside every [[tools.*]] entry:"]
    diff = difflib.unified_diff(
        decoded.text_file(old).splitlines(),
        decoded.text_file(fresh).splitlines(),
        lock,
        str(fresh),
        lineterm="",
    )
    return detail, [f"  {line}" for line in diff]


def summary(candidates: Path) -> Path:
    """Name the summary file handed over beside the candidates directory.

    Returns:
        `<candidates>.md`.

    """
    return candidates.with_name(f"{candidates.name}.md")


def hand_over(candidates: Path, lock: str, fresh: Path, said: list[str]) -> None:
    """Write a drifted lock's fresh text at its path, and its finding's words."""
    where = candidates / lock
    where.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(fresh, where)
    with summary(candidates).open("a") as out:
        out.write("".join(f"{line}\n" for line in said))


def regenerated(lock: str, scratch: Path, n: int, global_config: Path) -> Path | None:
    """Copy one lock, its configs and trees to scratch; run `mise lock` there.

    Returns:
        The fresh lock; None when no tracked config sits beside it.

    Raises:
        findings.RefusedError: `mise lock` failed, its output said first.
            A file that cannot be read is `readable`'s.

    """
    d = Path(lock).parent
    top = scratch / f"tree{n}"
    configs = [str(d / c) for c in CONFIGS if tracked.has(str(d / c))]
    trees = tracked.tracked(str(d / selections.LOCK_TREES))
    for path in (lock, *configs, *trees):
        copy = top / path
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(readable(Path(path), Path.read_bytes))
    if not configs:
        return None
    work = top / d
    env = os.environ | {
        "MISE_LOCKED": "0",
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
        print(done.stdout, end="", file=sys.stderr)
        raise findings.RefusedError(
            f"CANNOT_JUDGE {lock} — `mise lock` failed in",
            ["scratch (above). Not judged, not passed."],
        )
    return work / "mise.lock"


def judged(lock: str, scratch: Path, n: int, candidates: Path | None) -> Verdict:
    """Regenerate one lock in scratch and say what that showed.

    The global config is the belt's copy in scratch, or the empty file
    where the lock's directory is the belt itself. A drifted lock is
    handed over to `candidates` when it is given.

    Returns:
        Whether the lock is what `mise lock` writes today, drifted (a
        stray among them), or not judged, each said as it is found.

    """
    here = Path(lock).parent.resolve()
    chosen = "empty.toml" if here == MISE else "belt/config.toml"
    try:
        fresh = regenerated(lock, scratch, n, scratch / chosen)
    except findings.RefusedError as refused:
        refused.write()
        return Verdict.UNJUDGED
    if fresh is None:
        findings.finding(
            "",
            f"{lock} has no tracked config beside it —",
            [
                "nothing to regenerate it from. A lock without its config is a",
                "stray; delete it or commit the config that produced it.",
            ],
        )
        return Verdict.DRIFTED
    if Path(lock).read_bytes() == fresh.read_bytes():
        print(f"{TASK}: {lock} is what `mise lock` writes today")
        return Verdict.SAME
    headline = f"{lock} is NOT what `mise lock` writes today."
    named, diff = drift(lock, fresh)
    findings.finding("", headline, named + diff)
    if candidates is not None:
        hand_over(candidates, lock, fresh, [headline, *named])
    return Verdict.DRIFTED


def locks() -> list[str] | Skip:
    """List the tracked mise.locks the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("mise-locks") or Skip("no mise.lock tracked")


def main(argv: list[str]) -> int:
    """Regenerate each tracked lock in scratch and red on any difference.

    Returns:
        0 when every lock is what `mise lock` writes today, or no lock is
        tracked (a skip); else 1.

    """
    argparse.ArgumentParser(
        prog="belt lock-idempotent", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    found = locks()
    if isinstance(found, Skip):
        return skipped(found.why)
    handed = os.environ.get("LOCK_CANDIDATES")
    candidates = Path(handed) if handed else None
    before = status()
    with tempfile.TemporaryDirectory() as made:
        scratch = Path(made).resolve()
        (scratch / "conf").mkdir()
        (scratch / "belt").mkdir()
        shutil.copyfile(MISE / "config.toml", scratch / "belt" / "config.toml")
        (scratch / "empty.toml").touch()
        verdicts = [
            (lock, judged(lock, scratch, n, candidates))
            for n, lock in enumerate(found, 1)
        ]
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
    drifted = [lock for lock, verdict in verdicts if verdict is Verdict.DRIFTED]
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
    if changed or any(verdict is not Verdict.SAME for _, verdict in verdicts):
        return 1
    print(f"{TASK}: ok — {len(found)} lock(s), working tree unchanged")
    return 0
