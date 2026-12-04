"""The one selection of each kind of file the belt reads (#2295).

Each kind of file more than one task reads is named here and nowhere
else, so no two tasks can disagree about what a Dockerfile or a Go
module is: the action files (#1448), the workflows and the templates
(#2007), and every other kind the tasks share (#2295). A task reads a
selection through its command; a belt module calls `selected`. A site
that wants part of a kind (one directory, one suffix) filters the
selection's answer; it never respells the patterns.

    belt selections SELECTION...

prints, NUL-separated and never quoted, the tracked files each
SELECTION names, in the order given, for mise/tracked.sh's
`org_nul_read`:

- `workflows`: `.github/workflows/*.y*ml`, at any depth below it;
- `actions`: the workflows, and every tracked action definition
  WHEREVER it lives: `action.yml` or `action.yaml` at the root, and
  `*/action.yml` or `*/action.yaml` at any depth, which no
  `my-action.yml` matches. An action is identified by its file name,
  which the platform fixes, never by a directory: a repository that
  publishes `actions/<name>/action.yml` (consumed as
  `owner/repo/actions/<name>@<commit>`) is read exactly as one holding
  `.github/actions/<name>/action.yml` is. Naming a second fixed
  directory was rejected: the next layout would be a third;
- `templates`: `workflow-templates/*.y*ml`, the same form one
  directory over;
- `dockerfiles`: `Dockerfile` and `Dockerfile.<x>` at the root or in
  any directory, and `<x>.Dockerfile` anywhere;
- `go-modules`: every `go.mod`, and none under a `vendor/` at any
  depth: a vendored module is a dependency's, not the repository's;
- `cargo-manifests`, `cargo-locks`, `mise-locks`: every `Cargo.toml`,
  `Cargo.lock` or `mise.lock`, at the root and below it;
- `markdown`: `*.md` and `*.markdown`; `sql`: `*.sql`; `python`:
  `*.py` and `*.pyi`.

git's pathspec `*` crosses `/`, so `*/go.mod` names a module at any
depth. Tracked files only (belt/tracked.py, #1986), never a walker,
and vendor/ is not ours to lint. A task that names particular
workflows (`build-*.yml`, `publish.yml`) is not selecting "the
workflows" and names its own. mise/gate-tools.toml's `when` rows are
literal lists, held to these by tests/test_gate_tools.py; the action
rows name the wider `*action.y*ml`, so the gate installs pinact and
zizmor wherever this selects a file.

Exit 0 with the list (empty when nothing is tracked), 1 with git's
failure as a finding, 2 on a usage error. Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from belt import findings
from belt.tracked import tracked

if TYPE_CHECKING:
    from pathlib import Path

EXIT_RED = 1
VENDOR = ":!vendor/**"
WORKFLOWS = (".github/workflows/*.y*ml",)
SELECTIONS: dict[str, tuple[str, ...]] = {
    "workflows": WORKFLOWS,
    "actions": (
        *WORKFLOWS,
        "action.yml",
        "action.yaml",
        "*/action.yml",
        "*/action.yaml",
    ),
    "templates": ("workflow-templates/*.y*ml",),
    "dockerfiles": (
        "Dockerfile",
        "*/Dockerfile",
        "*.Dockerfile",
        "Dockerfile.*",
        "*/Dockerfile.*",
    ),
    "go-modules": (":!*/vendor/*", "go.mod", "*/go.mod"),
    "cargo-manifests": ("Cargo.toml", "*/Cargo.toml"),
    "cargo-locks": ("Cargo.lock", "*/Cargo.lock"),
    "markdown": ("*.md", "*.markdown"),
    "mise-locks": ("mise.lock", "*/mise.lock"),
    "sql": ("*.sql",),
    "python": ("*.py", "*.pyi"),
}


def selected(name: str, root: Path | None = None) -> list[str]:
    """List the tracked files one selection names.

    Returns:
        The paths, relative to the tree's top, in git's order.

    """
    return tracked(VENDOR, *SELECTIONS[name], root=root)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    selections: list[str]


def main(argv: list[str]) -> int:
    """Print each selection's files, NUL-separated.

    Returns:
        0 with the list, EXIT_RED when git fails, 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt selections",
        description="Print the tracked files each selection names, NUL-separated",
    )
    names: list[str] = list(SELECTIONS)
    parser.add_argument("selections", nargs="+", choices=names, metavar="SELECTION")
    args = parser.parse_args(argv, namespace=Args())
    paths: list[str] = []
    for name in args.selections:
        try:
            paths += selected(name)
        except subprocess.CalledProcessError as err:
            said: object = err.stderr
            text = os.fsdecode(said) if isinstance(said, bytes) else ""
            findings.finding(
                "",
                f"git could not list the {name} (exit {err.returncode})",
                text.strip().splitlines(),
            )
            return EXIT_RED
    sys.stdout.write("".join(f"{path}\0" for path in paths))
    return 0
