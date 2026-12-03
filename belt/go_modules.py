"""The tracked Go modules a Go task runs over, and its two guards (#2191).

Every Go task of the belt starts the same way: the tracked `go.mod`
files outside `vendor/`, each a module run in its own directory, in
git's order; none is a skip, said under the task's name; and a tracked
go.mod with no `go` on PATH is red, because a repository with a go.mod
pins go as a build input, and skipping would be the vacuous success.
This is that start, once.

    status, directories = go_modules.found("lint:go-tidy")
    if not directories:
        return status

Not a command: the tasks' modules call it.
"""

import shutil
from pathlib import Path

from belt import findings, tracked

MODULES = (":!vendor/**", "go.mod", "*/go.mod", "*/*/go.mod")
NO_GO = "go.mod present but go missing — pin go in mise.toml"


def found(task: str) -> tuple[int, list[str]]:
    """List the modules' directories, or say why there are none to run.

    Returns:
        0 and each module's directory (`.` for the root); 0 and none
        after saying the skip; 1 and none after the missing-go finding.

    """
    directories = [str(Path(m).parent) for m in tracked.tracked(*MODULES)]
    if not directories:
        print(f"{task}: no go.mod tracked, skipped")
        return 0, []
    if shutil.which("go") is None:
        findings.finding("", NO_GO)
        return 1, []
    return 0, directories
