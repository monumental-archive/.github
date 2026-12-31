"""The body of `audit:lock-idempotent`: each lock is what `mise lock` writes.

Usage:
  belt lock-idempotent                (in the repository, from its root)

The task's file has the reasons (#899, #904).
No lock tracked is a skip, said so. A lock is a config's: `mise.lock`
that of the `mise.toml` beside it, `mise.<env>.lock` that of the
`mise.<env>.toml` (#3460). The locks of one directory are regenerated
together, with every environment they name in MISE_ENV, by one run for
each platform they name (belt/mise_lock.py, #3932). They are copied to a
scratch tree with their configs, the files of the tree those include
(#3459) and the tracked files under `.mise/locks/` there, the trees of its
`npm:` and `pipx:` tools (#3280, #3618), and `mise lock` runs THERE, never
in the tree. mise keeps a tree it finds and resolves again one it does
not, which any newer dependency would then move. The run sees an empty
MISE_CONFIG_DIR, and MISE_LOCKED=0, since the config's own `locked` would
lock it otherwise (#3336). Each fresh lock is compared byte for byte with
the committed one.

In order:

  a lock whose own config is not tracked is a stray, counted drifted;
  a lock, config or tree file that cannot be read, or a lock of another
  shape, is a refusal naming it, written, and the next directory's locks
  are judged;
  so is an `include` of a file outside the repository, or by an absolute
  path: mise takes both, and the scratch tree holds neither;
  `mise lock` failing is a refusal: its output, then CANNOT_JUDGE on the
  directory's locks, written, and the next directory's are judged;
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

from belt import (
    decoded,
    findings,
    mise_config,
    mise_lock,
    selections,
    tool_run,
    tracked,
    workflow_command,
)
from belt.lock_platforms import readable
from belt.skipped import Skip, skipped

TASK = "audit:lock-idempotent"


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
    return decoded.lines(os.fsdecode(tracked.answer("read the tree's state", command)))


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
        decoded.lines(decoded.text_file(old)),
        decoded.lines(decoded.text_file(fresh)),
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


def config_of(lock: str) -> str:
    """Name the config a lock is of: the file beside it.

    Returns:
        `mise.rust.toml` for `mise.rust.lock`.

    """
    return f"{lock.removesuffix('.lock')}.toml"


def included_by(config: str) -> list[str]:
    """Name the files a config includes from its own repository.

    A config or an entry that does not read is `readable`'s refusal, or
    `decoded.as_path`'s.

    Returns:
        Each file, from the repository's root.

    Raises:
        findings.RefusedError: one is absolute, or leaves the repository,
            which mise takes and this audit cannot copy.

    """
    files: list[str] = []
    for entry in readable(Path(config), mise_config.read).include:
        if "::" in entry:
            continue
        local = decoded.as_path(entry, f"an entry of {config}'s include")
        file = os.path.normpath(Path(config).parent / local)
        if Path(file).is_absolute() or Path(file).parts[0] == os.pardir:
            raise findings.RefusedError(
                f"includes {entry}, which this audit does not follow —",
                [
                    "it runs `mise lock` on a copy of the repository's own files, and",
                    "an entry that is absolute or leaves the repository is none.",
                ],
                subject=config,
            )
        files.append(file)
    return files


def regenerated(held: list[str], scratch: Path, n: int) -> Path:
    """Copy one directory's locks to scratch and run `mise lock` there.

    A file that cannot be read is `readable`'s refusal, and an `include` it
    cannot copy `included_by`'s.

    Returns:
        The scratch tree, each fresh lock at its own path in it.

    """
    # Read here and not in scratch, so a lock refused is named by its own path.
    platforms = mise_lock.platforms(map(Path, held))
    d = Path(held[0]).parent
    top = scratch / f"tree{n}"
    configs = [config_of(lock) for lock in held]
    trees = tracked.tracked(str(d / selections.LOCK_TREES))
    included = [file for config in configs for file in included_by(config)]
    for path in (*held, *configs, *included, *trees):
        copy = top / path
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(readable(Path(path), Path.read_bytes))
    named = filter(None, map(mise_config.environment_of, held))
    env = os.environ | {
        "MISE_ENV": ",".join(named),
        "MISE_LOCKED": "0",
        "MISE_CONFIG_DIR": str(scratch / "conf"),
        "MISE_TRUSTED_CONFIG_PATHS": str(scratch),
    }

    def start(command: list[str], env: dict[str, str]) -> None:
        """Run mise in the scratch tree, its output kept for a failure.

        Raises:
            findings.RefusedError: it failed, its output said first. A mise
                that cannot be started is `tool_run.unstarted`'s.

        """
        try:
            done = subprocess.run(
                command,
                cwd=top / d,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as err:
            tool_run.unstarted(err, "mise")
        if done.returncode:
            said = decoded.shown_text(done.stdout)
            workflow_command.say_lines(said, stream=sys.stderr)
            raise findings.RefusedError(
                f"CANNOT_JUDGE {' '.join(held)} — `{' '.join(command)}` failed in",
                ["scratch (above). Not judged, not passed."],
            )

    mise_lock.write(platforms, [top / lock for lock in held], env, start)
    return top


def compared(lock: str, fresh: Path, candidates: Path | None) -> Verdict:
    """Hold one committed lock to the one `mise lock` wrote.

    A drifted lock is handed over to `candidates` when it is given.

    Returns:
        Whether the two are the same, said as it is found; not judged where
        one of the two is no lock, its refusal written.

    """
    if Path(lock).read_bytes() == fresh.read_bytes():
        workflow_command.say(f"{TASK}: {lock} is what `mise lock` writes today")
        return Verdict.SAME
    headline = f"{lock} is NOT what `mise lock` writes today."
    try:
        named, diff = drift(lock, fresh)
    except decoded.UndecodableError as refused:
        refused.write()
        return Verdict.UNJUDGED
    findings.finding("", headline, named + diff)
    if candidates is not None:
        hand_over(candidates, lock, fresh, [headline, *named])
    return Verdict.DRIFTED


def judged(
    held: list[str], scratch: Path, n: int, candidates: Path | None
) -> list[tuple[str, Verdict]]:
    """Regenerate one directory's locks in scratch and say what that showed.

    Returns:
        Each lock with whether it is what `mise lock` writes today, drifted
        (a stray among them), or not judged.

    """
    strays = [lock for lock in held if not tracked.has(config_of(lock))]
    for lock in strays:
        findings.finding(
            "",
            f"{lock} has no tracked config beside it —",
            [
                "nothing to regenerate it from. A lock without its config is a",
                "stray; delete it or commit the config that produced it.",
            ],
        )
    verdicts = [(lock, Verdict.DRIFTED) for lock in strays]
    owned = [lock for lock in held if lock not in strays]
    if not owned:
        return verdicts
    try:
        top = regenerated(owned, scratch, n)
    except findings.RefusedError as refused:
        refused.write()
        return verdicts + [(lock, Verdict.UNJUDGED) for lock in owned]
    return verdicts + [(lock, compared(lock, top / lock, candidates)) for lock in owned]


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
        directories: dict[Path, list[str]] = {}
        for lock in found:
            directories.setdefault(Path(lock).parent, []).append(lock)
        verdicts = [
            verdict
            for n, held in enumerate(directories.values(), 1)
            for verdict in judged(held, scratch, n, candidates)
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
    workflow_command.say(f"{TASK}: ok — {len(found)} lock(s), working tree unchanged")
    return 0
