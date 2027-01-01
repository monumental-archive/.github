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

`module_path` is the path a module's go.mod states, as go reads it: the
subject of its advisories (belt/go_vulns.py), and what its lint config is
filled with (belt/golangci_config.py, #3864).

Not a command: the tasks' modules call it.
"""

import subprocess
from pathlib import Path

from belt import decoded, findings, pinned, selections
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


def module_path(directory: str) -> str:
    """Read the module path the directory's go.mod declares, by go.

    Returns:
        The module's path.

    Raises:
        findings.RefusedError: go could not read the go.mod, on the
            module's directory, in go's own words.

    """
    ran = subprocess.run(
        [pinned.toolchain("go"), "mod", "edit", "-json"],
        cwd=directory,
        capture_output=True,
    )
    if ran.returncode:
        raise findings.RefusedError(
            f"go mod edit -json exited {ran.returncode}",
            decoded.lines(decoded.shown_text(ran.stderr)),
            subject=directory,
        )
    doc = decoded.as_object(decoded.load_json(ran.stdout), "go mod edit -json")
    module = decoded.as_object(doc.get("Module"), "Module")
    return decoded.as_str(module.get("Path"), "Module.Path")
