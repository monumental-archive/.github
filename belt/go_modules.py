"""The tracked Go modules a Go task runs over, and its go guard (#2191).

Every Go task of the belt starts the same way: it lists the tracked
`go.mod` files outside any `vendor/` (belt/selections.py's
`go-modules`, #2295), each a module run in its own directory, in
git's order, and skips by name when there are none. A tracked go.mod
with no `go` on PATH is red, because a repository with a go.mod pins
go as a build input, and skipping would be the vacuous success. This
is that start, once:

    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)

`directories` is the first half alone, the modules or the skip, read
from the tree with no go asked for: belt/audit_legs.py asks it whether
a scheduled Go job applies, before any toolchain is installed (#2885).

Not a command: the tasks' modules call it.
"""

import shutil
from pathlib import Path

from belt import findings, selections
from belt.skipped import Skip

NO_GO = "go.mod present but go missing — pin go in mise.go.toml"


def directories() -> list[str] | Skip:
    """List the modules' directories, from the tree alone.

    Returns:
        Each module's directory (`.` for the root), or the skip where no
        go.mod is tracked.

    """
    modules = [str(Path(m).parent) for m in selections.selected("go-modules")]
    return modules or Skip("no go.mod tracked")


def found() -> list[str] | Skip:
    """List the modules' directories, once go is known to be there.

    Returns:
        What `directories` answers; its skip whether or not go is there.

    Raises:
        findings.RefusedError: a go.mod is tracked and go is missing.

    """
    modules = directories()
    if not isinstance(modules, Skip) and shutil.which("go") is None:
        raise findings.RefusedError(NO_GO)
    return modules
