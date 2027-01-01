"""The repository suite's fixtures: the canon as a tree (#1714, #2706).

tests/conftest.py's hooks and fixtures hold here too; these are this
suite's alone, so a unit row cannot reach the tree:

- the tree planters (#1714, #2007): `belt` and `canon` plant a whole
  belt or canon tree, every tracked file a link with only the row's
  stubs replaced; `plant` links any tracked names. Each is a factory
  with nothing of its own to set up or tear down, so each is
  session-scoped, which a Hypothesis property can take too;
- `task_run`: how mise runs a belt task's file (#1934, #2189), for a
  row that runs the task itself;
- `server`: a real Postgres in a container, one a module (#2163, #3959),
  started with what the module's `server_command` names.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import fetch_images
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from tests.support import standins


@pytest.fixture(scope="session")
def plant() -> repo_support.Plant:
    """Give a row the planter of tracked names.

    Returns:
        A planter: each name a link to the canon's file, then each stub
        written over its link with the real file's mode (a stub with no
        real file has the default mode), so a row that edits one never
        writes through to the canon. Names and stubs are paths from the
        canon's top; it returns `dest`.

    """

    def planted(dest: Path, names: list[str], stubs: Mapping[str, str]) -> Path:
        dest.mkdir(parents=True, exist_ok=True)
        for name in names:
            link = dest / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(repo_support.CANON / name)
        for name, text in stubs.items():
            path = dest / name
            real = repo_support.CANON / name
            path.unlink(missing_ok=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            if real.exists():
                path.chmod(real.stat().st_mode & 0o7777)
        return dest

    return planted


@pytest.fixture(scope="session")
def belt(plant: repo_support.Plant) -> repo_support.Belt:
    """Give a row the belt planter: `mise/`, `belt/`, `__main__.py` (#1714, #2743).

    Each file is a link to the real one, so a helper that gains an
    import, or a script that starts a new sibling, finds it with no
    change to the row. `stubs` (a name under `mise/`, or `belt/<path>`
    for the package, to its text) are what the row means to replace; a
    row whose point is a file MISSING removes it after planting.

        belt_dir = belt(tmp / "tree", stubs={"mutants-go.sh": STUB})

    Returns:
        A planter returning `dest/mise`, the planted belt directory;
        `dest` is its tree.

    """

    def planted(dest: Path | str, *, stubs: Mapping[str, str] | None = None) -> Path:
        names = repo_support.tracked(
            repo_support.CANON, "__main__.py", "mise/", "belt/"
        )
        named = {
            (name if name.startswith("belt/") else f"mise/{name}"): text
            for name, text in (stubs or {}).items()
        }
        return plant(Path(dest), names, named) / "mise"

    return planted


@pytest.fixture(scope="session")
def canon(plant: repo_support.Plant) -> repo_support.Canon:
    """Give a row the canon planter: the belt's tree and `release/` (#1714).

    `also` are pathspecs from the canon's top (an action directory,
    `security/identity.toml`), for a row that plants a canon checkout.
    Every file is a link, and `stubs` (a path from the canon's top to
    its text) replace theirs, as `belt`'s do.

    Returns:
        A planter returning `dest`, as a Path.

    """

    def planted(
        dest: Path | str, *also: str, stubs: Mapping[str, str] | None = None
    ) -> Path:
        names = repo_support.tracked(
            repo_support.CANON, "__main__.py", "mise/", "belt/", "release/", *also
        )
        return plant(Path(dest), names, stubs or {})

    return planted


@pytest.fixture(scope="session")
def task_run(
    tmp_path_factory: pytest.TempPathFactory, store: standins.Store
) -> repo_support.TaskRunner:
    """Give a row what mise gives a belt task's file (#1934, #2189).

    `argv` is bash, found by `tool` on the suite's PATH, so a row whose
    child PATH holds only its stubs still runs it, then the task's file,
    which runs on its own shebang and `set -euo pipefail`; a row that
    runs edited text passes it as `source`, planted from the store
    (#3250). `env` is what a row merges into its environment, as mise
    sets it: MISE_TASK_NAME, the task's name, which the finding writer
    reads (#1890), and MISE_TASK_DIR, the directory of the task's file,
    by which it finds its tree (#3459).

    Returns:
        The runner.

    """
    bash = support.tool("bash")

    def run(name: str, source: str | None = None) -> repo_support.TaskRun:
        path = repo_support.task_file(name)
        env = {"MISE_TASK_NAME": name, "MISE_TASK_DIR": str(path.parent)}
        if source is not None:
            path = store.plant(tmp_path_factory.mktemp("task") / path.name, source)
        return repo_support.TaskRun([bash, str(path)], env)

    return run


@pytest.fixture(scope="module")
def server_command() -> tuple[str, ...]:
    """Name what the module's server container runs: the image's own command.

    A module whose rows need the server started otherwise defines a
    fixture of this name.

    Returns:
        The command's words.

    """
    return ()


@pytest.fixture(scope="module")
def server(
    env: support.Env, server_command: tuple[str, ...]
) -> Iterator[repo_support.Server]:
    """Fetch the image, start the database, remove it after.

    The start never pulls, so one that fails is never a fetch (#3227):
    an image the registry does not give is `fetch`'s refusal, by name.

    Yields:
        The server, once it takes connections.

    Raises:
        AssertionError: it did not start, or took no connection in
            time; docker's own words are the message.

    """
    name = f"canon-postgres-{os.getpid()}-{os.urandom(4).hex()}"
    up = repo_support.Server(name, env)
    image = repo_support.pinned_image()
    fetch_images.fetch([image], up.environment())
    started = subprocess.run(
        [
            "docker",
            "run",
            *("--pull", "never"),
            "--detach",
            "--rm",
            "--name",
            up.container,
            "--env",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            image,
            *server_command,
        ],
        env=up.environment(),
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        msg = f"the database did not start: {started.stderr}"
        raise AssertionError(msg)
    try:
        up.ready()
        yield up
    finally:
        up.remove()
