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

- `mise install` of the Python and the uv the tree pins, because `mise
  lock` cannot write a `pipx:` tool's dependency graph without both, and
  a locked run refuses the entry. Each is named as the belt pins it: a
  bare `uv` is no name in the config, and mise answers it with the
  newest one;
- `mise lock`, one run for each platform the locks name
  (belt/mise_lock.py, #3932), with every environment of the tree in
  MISE_ENV (`mise.<env>.toml`, tracked), which writes `mise.lock`, each
  `mise.<env>.lock` and the graphs under `.mise/locks/`, and removes
  the graph of a version no config names any more;
- lint:toolbelt-lock's `check`, since `mise lock` exits 0 on a version
  with no release to install (#3548): a lock mise itself would refuse is
  the refusal here, and nothing is handed over.

MISE_LOCKED is 0 for the first two: a locked mise installs nothing whose
lock is not written yet.

With LOCK_CANDIDATES set to a directory, each lock file the run wrote is
copied there at its own repository path, as `audit:lock-idempotent`
does, and the paths it removed are listed, one a line, in the file
beside that directory, `<LOCK_CANDIDATES>.deleted`. A tree whose locks
are current hands nothing over. Unset or empty, the tree alone is
written.

Exit 0 with one line for each lock file written or removed; 1 when mise
could not do its part, its own words above, or refuses the locks it
wrote, its words the finding.
"""

import argparse
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    findings,
    mise_config,
    mise_lock,
    selections,
    tool_run,
    toolbelt_lock,
    tracked,
    workflow_command,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Mapping

# What `mise lock` starts for a `pipx:` tool, by the keys of
# mise/include/base.toml.
GRAPH_TOOLS = ("python", "aqua:astral-sh/uv")


def start(command: list[str], env: Mapping[str, str]) -> None:
    """Run mise on the tree, its output the command's own.

    Raises:
        findings.RefusedError: mise exited with any status but 0. One that
            cannot be started is `tool_run.run`'s.

    """
    status = tool_run.run(command, env)
    if status:
        raise findings.RefusedError(f"`{' '.join(command)}` exited {status}")


def relock() -> list[str]:
    """Write every lock of the tree, uv installed first.

    A lock mise would refuse is `toolbelt_lock.check`'s refusal.

    Returns:
        The lock files that differ from what git holds, the removed ones
        among them, in git's order.

    """
    configs = mise_config.tree_configs()
    locks = [*map(mise_config.lock_of, configs)]
    held = [*map(Path, locks)]
    env = os.environ | {
        "MISE_LOCKED": "0",
        "MISE_ENV": toolbelt_lock.environments(configs),
    }
    start(["mise", "install", *GRAPH_TOOLS], env)
    mise_lock.write(mise_lock.platforms(held), held, env, start)
    toolbelt_lock.check(configs)
    listing = ["ls-files", "-z", "--modified", "--others", *locks]
    listing.append(selections.LOCK_TREES)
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
    if not tracked.has(mise_config.ROOT_CONFIG):
        return skipped(f"no {mise_config.ROOT_CONFIG} tracked")
    moved = relock()
    handed = os.environ.get("LOCK_CANDIDATES")
    if handed:
        hand_over(Path(handed), moved)
    for path in moved:
        workflow_command.say(f"{'wrote' if Path(path).exists() else 'removed'} {path}")
    if not moved:
        workflow_command.say("every lock is current")
    return 0
