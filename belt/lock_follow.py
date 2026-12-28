"""Write the locks a pull request's pins need, for its own head (#3461).

    belt lock-follow                    (in the repository, from its root)

The belt's tools are locked in the repository that includes them, so a
pin moved through an `include` arrives without its lock, and a locked
run refuses the tree. Neither Renovate nor mise writes that lock on the
pull request: the issue has what each of them does instead. So
repo-dependencies.yml's `lock-follow` job runs this on the pull
request's head, and `propose-lock-follow` commits what it handed over
(belt/release/propose_mise_lock.py). `belt canon-bump` runs the same
`relock` for a bump made by hand.

No mise.toml tracked is a skip, said so. Else, in the tree itself:

- `mise install uv`, because `mise lock` leaves a `pipx:` tool without
  its dependency graph where uv is not installed, and a locked run
  refuses the entry;
- one `mise lock` with every environment of the tree in MISE_ENV
  (`mise.<env>.toml`, tracked), which writes `mise.lock`, each
  `mise.<env>.lock` and the graphs under `.mise/locks/`, and removes
  the graph of a version no config names any more.

MISE_LOCKED is 0 for both: a locked mise installs nothing whose lock is
not written yet.

With LOCK_CANDIDATES set to a directory, each lock file the run wrote is
copied there at its own repository path, as `audit:lock-idempotent`
does, and the paths it removed are listed, one a line, in the file
beside that directory, `<LOCK_CANDIDATES>.deleted`. A tree whose locks
are current hands nothing over. Unset or empty, the tree alone is
written.

Exit 0 with one line for each lock file written or removed; 1 when mise
could not do its part, its own words above.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from belt import findings, selections, tracked
from belt.skipped import skipped

CONFIG = "mise.toml"
ENVIRONMENT = re.compile(r"mise\.([^.]+)\.toml")
# What `mise lock` writes at the root: `glob`, so that a `*` stays there.
LOCKS = ("mise.lock", ":(glob)mise.*.lock", selections.LOCK_TREES)


def environments() -> str:
    """Name the tree's environments, as MISE_ENV takes them.

    Returns:
        Each tracked `mise.<env>.toml`'s name, comma-separated in git's
        order; empty when there is none.

    """
    configs = tracked.tracked(":(glob)mise.*.toml")
    return ",".join(m[1] for c in configs if (m := ENVIRONMENT.fullmatch(c)))


def mise(*args: str) -> None:
    """Run mise on the tree, unlocked, its output the command's own.

    Raises:
        findings.RefusedError: mise exited with any status but 0.

    """
    sys.stdout.flush()
    env = os.environ | {"MISE_LOCKED": "0", "MISE_ENV": environments()}
    status = subprocess.run(["mise", *args], env=env).returncode
    if status:
        raise findings.RefusedError(f"`mise {' '.join(args)}` exited {status}")


def relock() -> list[str]:
    """Write every lock of the tree, uv installed first.

    Returns:
        The lock files that differ from what git holds, the removed ones
        among them, in git's order.

    """
    mise("install", "uv")
    mise("lock")
    listing = ["ls-files", "-z", "--modified", "--others", "--", *LOCKS]
    return tracked.split(tracked.answer("list the locks that moved", listing))


def deletions(candidates: Path) -> Path:
    """Name the list of removed locks handed over beside the candidates.

    Returns:
        `<candidates>.deleted`.

    """
    return candidates.with_name(f"{candidates.name}.deleted")


def hand_over(candidates: Path, moved: list[str]) -> None:
    """Copy each lock there is to its path; list each one that is gone."""
    gone = []
    for path in moved:
        if Path(path).exists():
            where = candidates / path
            where.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, where)
        else:
            gone.append(f"{path}\n")
    if gone:
        candidates.mkdir(parents=True, exist_ok=True)
        deletions(candidates).write_text("".join(gone))


def main(argv: list[str]) -> int:
    """Write the tree's locks, and hand over the ones that moved.

    Returns:
        0; a mise that could not is a refusal, ended at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt lock-follow", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(CONFIG):
        return skipped(f"no {CONFIG} tracked")
    moved = relock()
    handed = os.environ.get("LOCK_CANDIDATES")
    if handed:
        hand_over(Path(handed), moved)
    for path in moved:
        print(f"{'wrote' if Path(path).exists() else 'removed'} {path}")
    if not moved:
        print("every lock is current")
    return 0
