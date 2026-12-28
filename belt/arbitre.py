"""arbitre, as the belt starts it: one config, one list of files (#3538).

lint:actions, audit:action-pins and fix:actions start arbitre with the
delivered `mise/arbitre.yaml`, and so with no config of the repository's,
on the tracked workflows, actions and templates (belt/selections.py),
never on the directory, which it would walk, untracked files and all.

shellcheck, which arbitre runs on every `run:` script, reads the
delivered `mise/shellcheckrc`. It is named (`--shellcheck`), because
arbitre passes over a shellcheck it cannot find and refuses one it was
told to use. It follows a step that sources the canon tree
(`. "${CANON_PATH}/mise/findings.sh"`) in the tree the package sits in
(belt/tree.py's `ROOT`, #1715): it drops a leading variable and resolves
the rest against `--source-path`.

Imported, never run; stdlib only.
"""

import os

from belt import selections
from belt.shell import ORG_RCFILE
from belt.skipped import Skip
from belt.tree import MISE, ROOT

COMMAND = (
    "arbitre",
    f"--config-file={MISE / 'arbitre.yaml'}",
    "--shellcheck=shellcheck",
    f"--shellcheck-rcfile={ORG_RCFILE}",
)
# arbitre's status when it reported and nothing went wrong. Any other but
# 0 is a run that did not finish: a command line, a config or a file it
# could not read, or a lookup it was told not to skip.
REPORTED = 1


def files() -> list[str] | Skip:
    """List the tracked files arbitre reads: each command's first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    found = [*selections.selected("actions"), *selections.selected("templates")]
    return found or Skip("no workflows, actions or templates")


def environment() -> dict[str, str]:
    """Build the environment arbitre starts shellcheck in.

    Returns:
        This process's own, SHELLCHECK_OPTS naming the canon tree beside
        what it held.

    """
    opts = f"{os.environ.get('SHELLCHECK_OPTS', '')} --source-path={ROOT}"
    return os.environ | {"SHELLCHECK_OPTS": opts}
