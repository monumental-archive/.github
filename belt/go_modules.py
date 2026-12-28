"""The tracked Go modules a Go task runs over, and its go guard (#2191).

Every Go task of the belt starts the same way: it lists the tracked
`go.mod` files outside any `vendor/` (belt/selections.py's
`go-modules`, #2295), each a module run in its own directory, in
git's order, and skips by name when there are none. A tracked go.mod
in a repository that pins no go is red (belt/pinned.py), because go is
then a build input, and skipping would be the vacuous success. This is
that start, once:

    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)

`directories` is the first half alone, the modules or the skip, read
from the tree with no go asked for: belt/audit_legs.py asks it whether
a scheduled Go job applies, before any toolchain is installed (#2885).

Not a command: the tasks' modules call it.
"""

from pathlib import Path

from belt import pinned, selections
from belt.skipped import Skip


def directories() -> list[str] | Skip:
    """List the modules' directories, from the tree alone.

    Returns:
        Each module's directory (`.` for the root), or the skip where no
        go.mod is tracked.

    """
    modules = [str(Path(m).parent) for m in selections.selected("go-modules")]
    return modules or Skip("no go.mod tracked")


def found() -> list[str] | Skip:
    """List the modules' directories, once the repository is known to pin go.

    Returns:
        What `directories` answers; its skip whether or not go is pinned.
        A go.mod with no pin is belt/pinned.py's refusal.

    """
    modules = directories()
    if not isinstance(modules, Skip):
        pinned.toolchain("go")
    return modules
