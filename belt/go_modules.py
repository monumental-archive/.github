"""The tracked Go modules a Go task runs over, and its go guard (#2191).

Every Go task of the belt starts the same way. Its task file lists the
tracked `go.mod` files outside `vendor/` and skips, by name, when there
are none: the skip stays in the file, where the gate-tools table reads
it (mise/gate-tools.toml, #1410). Its command then takes the same list,
each a module run in its own directory, in git's order; and a tracked
go.mod with no `go` on PATH is red, because a repository with a go.mod
pins go as a build input, and skipping would be the vacuous success.
This is that start, once.

    status, directories = go_modules.found()
    if status:
        return status

Not a command: the tasks' modules call it.
"""

import shutil
from pathlib import Path

from belt import findings, tracked

MODULES = (":!vendor/**", "go.mod", "*/go.mod", "*/*/go.mod")
NO_GO = "go.mod present but go missing — pin go in mise.toml"


def found() -> tuple[int, list[str]]:
    """List the modules' directories, once go is known to be there.

    Returns:
        0 and each module's directory (`.` for the root); 1 and none
        after the missing-go finding.

    """
    directories = [str(Path(m).parent) for m in tracked.tracked(*MODULES)]
    if shutil.which("go") is None:
        findings.finding("", NO_GO)
        return 1, []
    return 0, directories
