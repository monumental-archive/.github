"""What a change touched, for the mutation the gate runs (#2977).

A language's leg in the gate judges the code a change touches: you touch
it, you kill it. Each mutation tool selects from a diff in its own way,
and each leg asks this module for the diff, so no two legs read one
change differently.

THE DIFF IS OF THE TREE THE TOOL MUTATES, the tracked files as they
stand, against the change's base (belt/queue_head.py's `base`): in the
gate that is the head commit, in a clone it holds an uncommitted edit
too. So the lines it names are the lines the tool reads.

A SETTING OUTSIDE THE TREE CHANGES NOTHING (`patch`). `diff.noprefix`,
`diff.mnemonicPrefix` and `color.diff` in a user's config change what a
bare `git diff` prints, and a tool handed that diff finds no file in it,
selects nothing and passes. git's own flags pin each.

WHEN THE WHOLE POPULATION IS JUDGED (`whole`): the change touches the
file that adopts the language's leg, or moves the leg's tool in a
lockfile the repository tracks. Either can change the verdict on a line
nobody touched. A tool the belt pins (cargo-mutants) is in no
repository's own lockfile: it moves with the repository's canon pin,
and the next weekly run, which judges every mutant, judges that move.

Imported, never run; stdlib only.
"""

import subprocess
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from belt import decoded, tracked

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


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
    return git(
        "diff",
        "--default-prefix",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        base,
        "--",
    )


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


def whole(
    base: str, adoption: str, locks: Mapping[str, Callable[[bytes], object]]
) -> str | None:
    """Say why a change has a language's whole population judged.

    `locks` is each lockfile name that can pin the leg's tool, and what
    reads the tool's entry from such a file's bytes; a lockfile the
    change adds or deletes is read as empty on the side that lacks it.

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
