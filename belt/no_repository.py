"""The git variables every test the belt runs is given: they name no repository (#3943).

git printed this file's path because a git call inherited its environment
from the belt. The belt sets `GIT_DIR` and `GIT_INDEX_FILE` for the tests,
properties, fuzz targets and mutants of a repository, each to a path below
this file. A path below a regular file can never be made, so such a call
ends where it is made, with status 128, and reaches no repository.

git obeys the two over the directory a command names, and exports them to a
hook it runs in a linked worktree. A test that hands on what it was given
therefore writes into the real clone when the suite runs from a hook, and
nowhere else: green in CI, and found by its damage.

THE FIX IS IN THE CALL (CONTRIBUTING.md, "A test's git names its
repository"): a git call in a test, or in code a test runs, names its
repository's directory and is given an environment without git's
repository-local variables, the ones `git rev-parse --local-env-vars` lists.

Imported, never run; stdlib only.
"""

from pathlib import Path

GIT_DIR = f"{Path(__file__).resolve()}/git-variables-inherited-by-a-test"
# What a process that runs a repository's test code is given, over whatever
# this one inherited.
NO_REPOSITORY = {"GIT_DIR": GIT_DIR, "GIT_INDEX_FILE": f"{GIT_DIR}/index"}
