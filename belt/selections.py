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
SELECTION names, in the order given:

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
- `cargo-manifests`, `cargo-locks`: every `Cargo.toml` or `Cargo.lock`,
  at the root and below it;
- `mise-locks`: every `mise.lock` and `mise.<env>.lock` (#3460), at the
  root and below it;
- `markdown`: `*.md` and `*.markdown`; `sql`: `*.sql`; `python`:
  `*.py` and `*.pyi`;
- `ruff-configs`: every `ruff.toml`, `.ruff.toml` or `pyproject.toml`,
  at the root and below it: the configuration files ruff reads as
  input beside the Python (#2851). A `pyproject.toml` with no
  `[tool.ruff]` table is in the selection and does not make lint:python
  or fix:python apply (#3638), so where a repository has no Python and
  configures no ruff, nothing holds one to `invalid-pyproject-toml`,
  ruff's rule that it is a valid project file.

git's pathspec `*` crosses `/`, so `*/go.mod` names a module at any
depth. Tracked files only (belt/tracked.py, #1986), never a walker.
No selection lists a file under vendor/ or one of the trees `mise lock`
writes (NOT_LOCK_TREES, #3605): neither is the repository's own to lint.
A module that builds a list of its own passes those pathspecs itself.

`selected` is the names git holds, for a check that judges a named set and
refuses a file that is gone. `files` is the same selection as the files to
read (`tracked.files`, #3704), for a fixer or a lint of what files hold.

A task that names particular workflows (`build-*.yml`, `publish.yml`) is
not selecting "the workflows" and names its own.

Exit 0 with the list (empty when nothing is tracked), 2 on a usage
error; a git that cannot list is belt/launcher.py's finding, in git's
own words (#2453). Stdlib only.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from belt import tracked, workflow_command

if TYPE_CHECKING:
    from pathlib import Path

VENDOR = ":!vendor/**"
# Where `mise lock` writes the dependency trees of `npm:` and `pipx:`
# tools, beside a lock of format 5: a directory for each tool and version,
# holding the lockfile with every package's hash and the manifest it was
# resolved from, `aube-lock.yaml` and `package.json` for an `npm:` tool,
# `uv.lock` and `pyproject.toml` for a `pipx:` one.
LOCK_TREES = ".mise/locks"
# The pathspec that leaves those trees out of a list of files, at any
# depth: a lock in a subdirectory has its trees beside it (#3280). A
# lockfile is its writer's output, as belt/yaml_lint.py says of
# `pnpm-lock.yaml`: its form is mise's, and an edit to a file breaks the
# digest mise.lock holds of it.
NOT_LOCK_TREES = f":(exclude,glob)**/{LOCK_TREES}/**"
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
    "mise-locks": ("mise.lock", "mise.*.lock", "*/mise.lock", "*/mise.*.lock"),
    "sql": ("*.sql",),
    "python": ("*.py", "*.pyi"),
    "ruff-configs": (
        "ruff.toml",
        "*/ruff.toml",
        ".ruff.toml",
        "*/.ruff.toml",
        "pyproject.toml",
        "*/pyproject.toml",
    ),
}


def selected(name: str, root: Path | None = None) -> list[str]:
    """List the tracked files one selection names.

    Returns:
        The paths, relative to the tree's top, in git's order.

    """
    return tracked.tracked(VENDOR, NOT_LOCK_TREES, *SELECTIONS[name], root=root)


def files(name: str, root: Path | None = None) -> list[str]:
    """List the files to read among those one selection names (#3704).

    Returns:
        The paths, relative to the tree's top, in git's order, each one a
        file in the working tree.

    """
    return tracked.files(VENDOR, NOT_LOCK_TREES, *SELECTIONS[name], root=root)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    selections: list[str]


def main(argv: list[str]) -> int:
    """Print each selection's files, NUL-separated.

    Returns:
        0 with the list, 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt selections",
        description="Print the tracked files each selection names, NUL-separated",
    )
    names: list[str] = list(SELECTIONS)
    parser.add_argument("selections", nargs="+", choices=names, metavar="SELECTION")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    paths: list[str] = []
    for name in args.selections:
        paths += selected(name)
    workflow_command.value("".join(f"{path}\0" for path in paths))
    return 0
