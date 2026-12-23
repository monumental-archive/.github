"""What a change touched, for the mutation the gate runs (#2977).

A language's leg in the gate judges the code a change touches: you touch
it, you kill it. Each mutation tool selects from a diff in its own way,
and each leg asks this module for the diff, so no two legs read one
change differently.

THE DIFF IS OF THE TREE THE TOOL MUTATES, the tracked files as they
stand, against the change's base (belt/queue_head.py's `base`): in the
gate that is the head commit, in a clone it holds an uncommitted edit
too. So the lines it names are the lines the tool reads. It is read
three ways, one per tool: the diff itself (`patch`, cargo-mutants), the
lines it adds (`added`, StrykerJS) and the files it changes (`changed`,
gomu).

A SETTING OUTSIDE THE TREE CHANGES NOTHING (PINNED). `diff.noprefix`,
`diff.mnemonicPrefix` and `color.diff` in a user's config change what a
bare `git diff` prints, and a tool handed that diff finds no file in it,
selects nothing and passes. git's own flags pin each.

WHEN THE WHOLE POPULATION IS JUDGED (`whole`): the change touches the
file that adopts the language's leg, or moves the leg's tool in a
lockfile the repository tracks. Either can change the verdict on a line
nobody touched. A tool the belt pins (cargo-mutants, gomu) is in no
repository's own lockfile: it moves with the repository's canon pin,
and the next weekly run, which judges every mutant, judges that move.

What else every leg shares in the gate is here too: how it names itself
(`label`), where it is measured from (`measured`) and how long one
mutant's tests get (TIMEOUT).

Imported, never run; stdlib only.
"""

import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from belt import decoded, findings, queue_head, tracked, typed_std

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    # What reads a tool's entry from each lockfile name that can pin it.
    Locks = Mapping[str, Callable[[bytes], object]]

# The seconds one mutant's tests get in the gate, whatever the language
# and however fast the runner ran the unmutated ones (#2977). It is
# cargo-mutants' own figure for a run with nothing to scale from, and
# past the slowest suites measured on 2026-12-23: stele's slowest Go
# package takes 32 s, monumental-archive's whole suite 187 s.
TIMEOUT = 300
# What pins the diff git prints, where a user's config could change it.
PINNED = (
    "--default-prefix",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--find-renames",
)
# Where one file's part of a diff begins; no line of a file's text does.
SECTION = re.compile(r"^diff --git ", re.MULTILINE)
# A hunk's new side: its first line, and its count where that is not 1.
HUNK = re.compile(r"^@@ -\S+ \+(?P<start>\d+)(?:,(?P<count>\d+))? @@", re.MULTILINE)


def label(language: str) -> str:
    """Name a language's leg under the task that runs it.

    Returns:
        `<task>: <language>`, so a finding's subject is the leg.

    """
    return f"{findings.task_name()}: {language}"


def git(*args: str) -> bytes:
    """Run one git command in the checkout.

    Returns:
        What it printed.

    Raises:
        tracked.GitUnanswerableError: git exited with any status but 0.

    """
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode != 0:
        raise tracked.GitUnanswerableError(
            f"git could not say what the change touched (exit {done.returncode}):"
            f" {done.stderr.decode(errors='replace').strip()}"
        )
    return done.stdout


def patch(base: str) -> bytes:
    """Diff the tree against the base, as a tool reads a diff.

    Returns:
        The unified diff, `a/` and `b/` before its paths.

    """
    return git("diff", *PINNED, base, "--")


def added(base: str) -> dict[str, list[range]]:
    """Read the lines the change adds to each file, or rewrites.

    A renamed file is its new name, and holds only the lines the rename
    came with. A deletion adds none, so a file that only lost lines is
    not in the answer.

    git prints one part per file, in the order it names the files, so
    each part is taken with its name and no name is read out of a diff.

    Returns:
        Each file's runs of added lines, in the file's order.

    """
    listed = git("diff", "--name-only", "--find-renames", "-z", base, "--")
    flags = ("--unified=0", "--inter-hunk-context=0")
    diff = git("diff", *PINNED, *flags, base, "--").decode(errors="replace")
    parts = SECTION.split(diff)[1:]
    found: dict[str, list[range]] = {}
    for path, part in zip(tracked.split(listed), parts, strict=True):
        for hunk in HUNK.finditer(part):
            start = int(typed_std.required(hunk, "start"))
            count = int(hunk["count"] or 1)
            if count:
                found.setdefault(path, []).append(range(start, start + count))
    return found


def changed(base: str) -> list[str]:
    """Name every tracked file that differs from the base.

    Returns:
        The paths, in git's order: a deleted file too, and a renamed one
        under both names.

    """
    return tracked.split(git("diff", "--name-only", "--no-renames", "-z", base, "--"))


def mise_entry(tool: str, lock: bytes) -> object:
    """Read one tool's entry of a mise.lock.

    Returns:
        The entry, or None where the lock has none.

    """
    tools = decoded.load_toml(lock).get("tools", {})
    return decoded.as_object(tools, "tools").get(tool)


def pnpm_entry(scope: str, lock: bytes) -> object:
    """Read a scope's packages from a pnpm-lock.yaml, as its text spells them.

    pnpm keys each package it resolves `<name>@<version>`, the peers it
    was resolved against after it in brackets: those move with other
    packages, and are left out.

    Returns:
        Each package and its version, sorted.

    """
    spelled = re.compile(rf"(?<=')@{re.escape(scope)}/[^@'(]+@[^'(]+")
    found = spelled.finditer(decoded.load_text(lock))
    return sorted({typed_std.required(match, 0) for match in found})


def whole(base: str, adoption: str, locks: Locks) -> str | None:
    """Say why a change has a language's whole population judged.

    A lockfile the change adds or deletes is read as empty on the side
    that lacks it.

    Returns:
        The reason, or None where only the lines it touches are judged.

    """
    paths = changed(base)
    if adoption in paths:
        return f"the change touches {adoption}"
    for path in paths:
        entry = locks.get(PurePosixPath(path).name)
        if entry is None:
            continue
        held = tracked.split(git("ls-tree", "--name-only", "-z", base, "--", path))
        before = git("show", f"{base}:{path}") if held else b""
        after = Path(path).read_bytes() if Path(path).is_file() else b""
        if entry(before) != entry(after):
            return f"the change moves the leg's tool in {path}"
    return None


def measured(language: str, adoption: str, locks: Locks) -> str | None:
    """Say, in the log, what a language's leg judges in the gate.

    Returns:
        The base the change is measured from, or None where the leg's
        whole population is judged.

    """
    base = queue_head.base()
    why = whole(base, adoption, locks)
    if why is not None:
        print(f"{label(language)}: judging every mutant: {why}")
        return None
    print(f"{label(language)}: judging what changed since {base}")
    return base
