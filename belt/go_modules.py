"""The tracked Go modules a Go task runs over, and its go guard (#2191).

Every Go task of the belt starts the same way: it lists the tracked
`go.mod` files outside any `vendor/` (belt/selections.py's
`go-modules`, #2295), each a module run in its own directory, in
git's order, and skips by name when there are none. A tracked go.mod
with no `go` on PATH is red, because a repository with a go.mod pins
go as a build input, and skipping would be the vacuous success. This
is that start, once:

    directories = go_modules.found()
    if not directories:
        return skipped("no go.mod tracked")

Not a command: the tasks' modules call it.
"""

import shutil
from pathlib import Path

from belt import findings, selections

NO_GO = "go.mod present but go missing — pin go in mise.toml"


def found() -> list[str]:
    """List the modules' directories, once go is known to be there.

    Returns:
        Each module's directory (`.` for the root); none when no go.mod
        is tracked, whether or not go is there.

    Raises:
        findings.RefusedError: a go.mod is tracked and go is missing.

    """
    directories = [str(Path(m).parent) for m in selections.selected("go-modules")]
    if directories and shutil.which("go") is None:
        raise findings.RefusedError(NO_GO)
    return directories
