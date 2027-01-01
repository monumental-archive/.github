"""The repository suite's utilities: the canon as a tree (#1714, #2177, #2706).

What a repository row asks for beyond tests/support/shared.py: the
canon's tree and the delivered directories in it, the files it tracks,
a task file run as mise runs it, and the environment a started belt is
given. A unit row reaches none of it: this module, and the fixtures in
this directory's conftest.py, are this suite's alone. A row imports it
beside the root's:

    from tests.support import shared as support
    from tests.repo import support as repo_support

A REPOSITORY THAT TAKES THE BELT is planted by `delivered` and run under
the environment `mise_env` builds: its `mise.toml` names the canon's
tools and tasks by path, as the canon's own does (#3459), and the mise
it starts installs nothing and reads no network:

    (tree / "mise.toml").write_text(repo_support.delivered(OWN_TASKS))
    subprocess.run(["mise", "run", "lint:x"], cwd=tree,
                   env=repo_support.mise_env(tmp_path, env=env))

THE CANON is the tree this module sits in, named from its place
(#2809). Under it, the directories a row reads the delivered files
from: the belt's own (`MISE`: task files, tool configs, tables), the
release scripts (`RELEASE`) and the package (`PACKAGE`). A row reads a
file of the tree with `read_text()`: no repository row runs in
mutmut's copy, which runs the unit suite alone (setup.cfg, #2706), so
this file's place is the checkout's.

The files a tree tracks are read here, in the shared environment
(#1618):

    names = repo_support.tracked(repo_support.CANON, "*.py")      # relative to CANON

A row that lists the canon's own tree calls `tracked`, never `git
ls-files` itself, so every listing runs under the same environment and
an empty one is red by name.

A row that runs a belt task runs its file as mise does (#1934,
#2189), through the conftest fixture `task_run`:

    run = task_run("lint:dco")                    # mise/tasks/lint/dco
    subprocess.run(run.argv, env=env(home) | run.env, ...)

`task_file` names the file, for a row that reads or edits it;
`task_run(name, source)` runs edited text in its place. `launched`
names the belt commands a text starts: it is tests/support/launcher.py's
reader of the launch line, never a copy (#2706).

A row that needs a belt or a canon tree of its own gets the whole one
(#1714) from the conftest fixtures `belt` and `canon`, every tracked
file a link, with only what it stubs replaced (`plant` links any
tracked names; each typed here):

    belt_dir = belt(tmp / "tree", stubs={"mutants-go.sh": STUB})
    canon(work / "canon")

A belt is planted as the tree it is delivered in: `mise/`, the `belt/`
package beside it (#2177) and the launcher at the top, `__main__.py`
(#2743), so a task that starts the tree, or a script that finds the
package beside its own directory, finds the planted one. `belt` returns
the `mise/` directory. A
stub named `belt/<module>.py` replaces a module of the planted package.

A row that needs a real Postgres takes the conftest fixture `server`
(#2163, #3959): one container a module, from the image the canon pins,
in which each row makes databases of its own (`Server`).

A hand-kept list of the files a helper reads goes stale the day it
gains an import or starts a sibling. No test links or copies a path
from the belt or the canon itself; `test_support.py` holds them to it.
"""

import ast
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from belt import decoded, launcher
from tests.support import launcher as launch_line
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tests.support import standins


# The canon under test: the tree this module sits in, two directories
# up (tests/repo/support.py). Named from the file's place, path
# arithmetic at import (#2809): no repository row runs in mutmut's
# copy, which runs the unit suite alone (#2706), so the file's place is
# the checkout's. Then the directories a test reads the delivered files
# from (#2177): the belt's own (task bodies, tool configs, tables), the
# release scripts, and the package.
CANON = Path(__file__).resolve().parents[2]

MISE = CANON / "mise"

RELEASE = CANON / "release"

PACKAGE = CANON / "belt"

# A belt command as a call site names it (#2177, #2743): the one reader
# of the launch line, never a copy (#2706).
LAUNCHED = launch_line.LAUNCH

launched = launch_line.launched


# What a workflow step that starts the belt from the canon action's tree
# states: `python -I "${CANON_PATH:?}" <command>` (#3459).
CANON_PATH = {"CANON_PATH": "${{ steps.canon.outputs.path }}"}


def command_module(command: str, package: Path = PACKAGE) -> Path | None:
    """Find the module `belt <command>` runs, as the launcher searches.

    Returns:
        Its file under `package`, or None when no module answers.

    """
    stem = command.replace("-", "_")
    for name in launcher.PACKAGES:
        path = package.joinpath(*name.split(".")[1:], f"{stem}.py")
        if path.is_file():
            return path
    return None


def belt_modules(source: str, package: Path = PACKAGE) -> list[Path]:
    """Name the belt modules a module's text imports, as files.

    `from belt import x`, `from belt.release import y`, `from belt.x import
    name` and `import belt.x` each name the module's file under `package`.

    Returns:
        The files, each once, in import order.

    """
    out: list[Path] = []
    for node in ast.walk(ast.parse(source)):
        dotted: list[str] = []
        if isinstance(node, ast.Import):
            dotted = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            dotted = [f"{node.module}.{alias.name}" for alias in node.names]
            dotted.append(node.module)
        for name in dotted:
            parts = name.split(".")
            if parts[0] != "belt" or len(parts) == 1:
                continue
            path = package.joinpath(*parts[1:]).with_suffix(".py")
            if path.is_file() and path not in out:
                out.append(path)
    return out


# Where the belt's task files are (#2189): the task's name with `:` as
# `/`, and `<group>/_default` for a name that is also a group.
TASKS = MISE / "tasks"

DEFAULT = "_default"


@dataclass(frozen=True)
class TaskRun:
    """How mise runs one task file: the command line and what it adds."""

    argv: list[str]
    env: dict[str, str]


# The template a cached lint extends (#3462), stated empty: nothing is cached.
TEMPLATE = "[task_templates.cached]\n"


def delivered(own: str = "", *, belt: Path = MISE) -> str:
    """Write the `mise.toml` of a repository that takes the belt from this tree.

    `own` is what the repository states beside it: its tasks. `belt` is
    the `mise/` directory it names, a planted one where the row edits it.

    Returns:
        The file's text.

    """
    return (
        f'include = ["{belt}/include/base.toml"]\n\n'
        "[settings]\nexperimental = true\n\n"
        f'[task_config]\nincludes = ["{belt}/tasks", "mise-tasks"]\n\n'
        f"{TEMPLATE}\n{own}"
    )


def mise_env(base: Path, *, env: support.Env, **given: str) -> dict[str, str]:
    """Build the environment of a real mise in a tree planted under `base`.

    It reads no config but the tree's and what that includes, installs
    nothing and asks no network, so a tool the belt pins and the gate has
    not installed is a red row, never a download. `given` is the row's.

    Returns:
        The environment.

    """
    config = base / "mise-config"
    config.mkdir(exist_ok=True)
    return env(
        **{
            "MISE_CONFIG_DIR": str(config),
            "XDG_CONFIG_HOME": str(config),
            "MISE_TRUSTED_CONFIG_PATHS": f"{base}:{CANON}",
            "MISE_CEILING_PATHS": str(base),
            "MISE_OFFLINE": "1",
            "MISE_YES": "1",
            "MISE_AUTO_INSTALL": "0",
            "MISE_TASK_RUN_AUTO_INSTALL": "0",
        }
        | given
    )


def path_without(tool: str) -> str:
    """Narrow this suite's PATH to a clone's, which has no `tool` of its own.

    The suite runs under the belt's tools, and a machine may hold a shim.

    Returns:
        PATH, less every directory that holds `tool`.

    """
    listed = os.environ["PATH"].split(os.pathsep)
    return os.pathsep.join(d for d in listed if not (Path(d) / tool).exists())


def plant_ps(store: standins.Store, bins: Path) -> None:
    """Plant a `ps` that lists this suite's process as no one's parent.

    The run a suite is measured into is the outermost mise's
    (belt/coverage_run.py), and in the gate this suite runs under one: a
    row that runs a real mise in a tree of its own is measured into that
    tree's run only where the ancestry ends at the row.
    """
    real = support.tool("ps")
    store.plant(
        bins / "ps",
        f"#!/bin/sh\n{real} \"$@\" | awk '$1 != {os.getpid()}'\n",
    )


def task_file(name: str) -> Path:
    """Name the file a belt task runs (#2189).

    Returns:
        The path under mise/tasks/.

    """
    path = TASKS / name.replace(":", "/")
    return path / DEFAULT if path.is_dir() else path


def measuring(task: str, task_run: TaskRunner) -> TaskRun:
    """Give a row the step of a coverage task that measures (#1667).

    coverage:adopt creates the floor, runs `test` as mise runs it, then
    measures: its last line, which is what the row runs.

    Returns:
        The task as mise runs it, or that one line under its opening.

    """
    if task != "coverage:adopt":
        return task_run(task)
    *_, write = task_file(task).read_text().splitlines()
    return task_run(task, f"#!/usr/bin/env bash\nset -euo pipefail\n{write}\n")


def config_lines(config: Path, table: str, *keys: str) -> dict[str, str]:
    """Read keys of one table of a config, each its whole line, verbatim.

    A row that plants a stub of the belt carries the belt's REAL lines,
    never a copy of them: `config` is one of the canon's own files. Each
    line must say what the parsed file says, so a value split over
    several lines is caught here rather than planted half.

    Returns:
        Each key to its `key = value` line.

    Raises:
        AssertionError: a key is not one whole line of `config`.

    """
    source = config.read_bytes()
    parsed = decoded.as_object(decoded.load_toml(source)[table], f"[{table}]")
    lines = source.splitlines()
    found: dict[str, str] = {}
    for key in keys:
        hits = [ln for ln in lines if ln.startswith(f"{key} = ".encode())]
        if len(hits) != 1:
            raise AssertionError(
                f"{config.name} holds {len(hits)} `{key} = ` lines, not one"
            )
        if decoded.load_toml(hits[0])[key] != parsed[key]:
            raise AssertionError(
                f"the `{key} = ` line of {config.name} is not the whole value"
            )
        found[key] = hits[0].decode()
    return found


def tracked(root: Path | str, *pathspecs: str, **overrides: str) -> list[str]:
    """Name the files a tree tracks, relative to the tree's root (#1618).

    `root` is a checkout's top: the listing is git's NUL-separated one
    there, as belt/tracked.py reads it, for the pathspecs given, under
    the shared environment with the row's `overrides`.

    Returns:
        The names, in git's order.

    Raises:
        RuntimeError: git lists no file at all: an empty listing where
            files were asked for is never a pass.

    """
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", *pathspecs],
        env=support.environment(**overrides),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    names = [n for n in listed.split("\0") if n]
    if not names:
        raise RuntimeError(
            f"repo_support.tracked: git lists no tracked file under {root}"
            f" for {list(pathspecs) or ['(every file)']}"
        )
    return names


# The image a row that needs a real Postgres starts (#2163, #3959): the
# org's database image, digest-pinned.
IMAGE_PIN = CANON / "docker" / "plpgsql-coverage-image.toml"
# Seconds the database may take to start; its image is already fetched.
READY = 120


def pinned_image() -> str:
    """Read the image a real Postgres runs on.

    Returns:
        The image reference, tag and digest.

    """
    pin = decoded.as_object(decoded.load_toml(IMAGE_PIN.read_bytes()), "the pin")
    return decoded.as_str(pin["image"], "the pin's image")


@dataclass(frozen=True)
class Server:
    """The container a module's real-database rows share."""

    container: str
    make_env: support.Env

    def environment(self) -> dict[str, str]:
        """Build the environment the container's clients run in.

        Returns:
            The `env` fixture's, with docker reachable.

        """
        return self.make_env(tools=("docker",))

    def client(self) -> list[str]:
        """Name the client a container-hosted suite's teardown names (#2114).

        Returns:
            The client's words.

        """
        return [
            "docker",
            *("exec", "-i", self.container, "psql"),
            *("-h", "127.0.0.1", "-U", "postgres"),
        ]

    def psql(self, database: str, text: str) -> subprocess.CompletedProcess[str]:
        """Run SQL in one database, which an error ends.

        Returns:
            psql's status and what it printed.

        """
        return subprocess.run(
            [
                *self.client(),
                *("-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"),
                *("-d", database),
            ],
            input=text,
            env=self.environment(),
            capture_output=True,
            text=True,
        )

    def sql(self, database: str, text: str) -> str:
        """Run SQL that has to succeed in one database.

        Returns:
            What psql printed.

        """
        done = self.psql(database, text)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def database(self, *schema: str, options: str = "") -> str:
        """Make a database of the row's own, from the schema it gives.

        `options` are CREATE DATABASE's.

        Returns:
            Its name.

        """
        name = f"row_{os.urandom(6).hex()}"
        self.sql("postgres", f"CREATE DATABASE {name} {options};")
        self.sql(name, "".join(schema))
        return name

    def ready(self) -> None:
        """Wait until the database takes connections over TCP.

        Raises:
            AssertionError: it took no connection in time.

        """
        # Over TCP: the image's first start serves its socket only while
        # it initialises, then restarts; the TCP listener is the last one.
        for _ in range(READY * 2):
            ready = subprocess.run(
                [
                    "docker",
                    "exec",
                    self.container,
                    "pg_isready",
                    "-q",
                    *("-h", "127.0.0.1", "-U", "postgres"),
                ],
                env=self.environment(),
                capture_output=True,
            )
            if ready.returncode == 0:
                return
            time.sleep(0.5)
        msg = f"the database took no connection within {READY} s"
        raise AssertionError(msg)

    def remove(self) -> None:
        """Remove the container and its databases with it."""
        subprocess.run(
            ["docker", "rm", "--force", self.container],
            env=self.environment(),
            capture_output=True,
        )


class TaskRunner(Protocol):
    """The `task_run` fixture: how mise runs one belt task's file."""

    def __call__(self, name: str, source: str | None = None) -> TaskRun:
        """Run the task's file, or `source` written in its place."""
        ...


class Belt(Protocol):
    """The `belt` fixture: plant a whole belt tree, return its `mise/`."""

    def __call__(
        self, dest: Path | str, *, stubs: Mapping[str, str] | None = None
    ) -> Path:
        """Plant the belt at `dest`."""
        ...


class Canon(Protocol):
    """The `canon` fixture: plant a canon tree and what `also` names."""

    def __call__(
        self, dest: Path | str, *also: str, stubs: Mapping[str, str] | None = None
    ) -> Path:
        """Plant the canon at `dest`."""
        ...


class Plant(Protocol):
    """The `plant` fixture: link tracked names into a tree, then the stubs."""

    def __call__(self, dest: Path, names: list[str], stubs: Mapping[str, str]) -> Path:
        """Plant `names` and `stubs` at `dest`."""
        ...
