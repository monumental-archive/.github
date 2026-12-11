"""The hooks every belt test runs under, and its fixtures (#2177).

Two hooks hold every test, unasked. They are hooks, not autouse
fixtures: ruff's `pytest-fixture-autouse` reds an autouse fixture and
has no code, so a fixture would need a suppression.

- THE ENVIRONMENT (#1508, #857). Before a test runs, `os.environ` is
  cleared to `support.environment()`: the variables INHERITED names, HOME and
  a git identity. In-process code sees nothing from the job the suite
  runs in (a release job's `VERSION`, a hook's `GIT_DIR`, the gate's
  `MISE_TASK_NAME` and `ORG_FINDINGS`), and a process the test starts
  inherits the same set. Restored at its teardown.
- THE WORKING DIRECTORY (#1491). A test that changes directory and
  does not change back fails, by name, at its teardown (after its
  fixtures, so `monkeypatch.chdir` has been undone), and the suite's
  directory is restored for the next test. A test that needs another
  directory takes `monkeypatch.chdir`, which restores it.

And these are asked for by name:

- `env`: `support.environment`, the one environment a process a test
  starts is given, for the processes that remain (git, stele, a shell
  body);
- the tree planters (#1714, #2007, #1877): `belt` and `canon` plant a
  whole belt or canon tree, every tracked file a link with only the
  row's stubs replaced; `plant` links any tracked names; `track` makes
  a planted tree a repository; `rustc` writes the stand-in compiler.
  Each is a factory with nothing of its own to set up or tear down, so
  each is session-scoped, which a Hypothesis property can take too;
- `as_task`: the task a helper runs under, named for the finding
  writer, with nothing recorded;
- `task_run`: how mise runs a belt task's file (#1934, #2189), for a
  row that runs the task itself;
- `flushed`: a `support.Flushed` stood in for standard output, so a row
  can hold a line to being flushed as it is printed (#1872);
- `alive`: a child process, sleeping, for a row that needs a live pid
  other than the runner's own (#1872).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt.belt_scripts import script
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

# The fixture tests run pytest on planted trees (tests/unit/test_conftest.py,
# tests/unit/test_pytest_config.py).
pytest_plugins = ("pytester",)


ENVIRON: pytest.StashKey[dict[str, str]] = pytest.StashKey()
DIRECTORY: pytest.StashKey[str] = pytest.StashKey()


def _setup(item: pytest.Item) -> None:
    """Hold the directory and clear the environment before a test.

    Runs first, so every fixture the test takes is set up in the
    environment it is given: the variables INHERITED names, HOME and a
    git identity.
    """
    item.stash[DIRECTORY] = str(Path.cwd())
    item.stash[ENVIRON] = dict(os.environ)
    wanted = support.environment()
    os.environ.clear()
    os.environ.update(wanted)


def _teardown(item: pytest.Item) -> None:
    """Restore the environment, and fail a test that moved the directory.

    Runs last, after the test's fixtures are torn down, so a
    `monkeypatch.chdir` has been undone before the directory is read.
    A test that moved it fails through `pytest.fail`, named.

    """
    os.environ.clear()
    saved: dict[str, str] = item.stash[ENVIRON]
    os.environ.update(saved)
    start = item.stash[DIRECTORY]
    try:
        now = str(Path.cwd())
    except OSError:
        now = "a directory that no longer exists"
    if now != start:
        os.chdir(start)
        pytest.fail(
            f"{item.nodeid} left the working directory at {now}"
            f" (the suite runs from {start}); take monkeypatch.chdir",
            pytrace=False,
        )


# Called with the function, the marker returns it typed; as a
# decorator mypy reads it as Any.
pytest_runtest_setup = pytest.hookimpl(_setup, tryfirst=True)
pytest_runtest_teardown = pytest.hookimpl(_teardown, trylast=True)


@fixture(scope="session")
def env() -> support.Env:
    """Give a row the environment a process it starts is given.

    Returns:
        `support.environment`.

    """
    return support.environment


@fixture(scope="session")
def plant() -> support.Plant:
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
            link.symlink_to(support.CANON / name)
        for name, text in stubs.items():
            path = dest / name
            real = support.CANON / name
            path.unlink(missing_ok=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            if real.exists():
                path.chmod(real.stat().st_mode & 0o7777)
        return dest

    return planted


@fixture(scope="session")
def belt(plant: support.Plant) -> support.Belt:
    """Give a row the belt planter: `mise/`, `belt/`, `__main__.py` (#1714, #2743).

    Each file is a link to the real one, so a helper that gains an
    import, or a script that starts a new sibling, finds it with no
    change to the row. `stubs` (a name under `mise/`, or `belt/<path>`
    for the package, to its text) are what the row means to replace; a
    row whose point is a file MISSING removes it after planting.

        belt_dir = belt(tmp / "tree", stubs={"mutants-go.sh": STUB})

    Returns:
        A planter returning `dest/mise`, the planted belt directory
        (ORG_BELT_DIR); `dest` is its ORG_CANON_DIR.

    """

    def planted(dest: Path | str, *, stubs: Mapping[str, str] | None = None) -> Path:
        names = support.tracked(support.CANON, "__main__.py", "mise/", "belt/")
        named = {
            (name if name.startswith("belt/") else f"mise/{name}"): text
            for name, text in (stubs or {}).items()
        }
        return plant(Path(dest), names, named) / "mise"

    return planted


@fixture(scope="session")
def canon(plant: support.Plant) -> support.Canon:
    """Give a row the canon planter: the belt's tree and `release/` (#1714).

    `also` are pathspecs from the canon's top (an action directory,
    `security/identity.toml`), for a row that plants `.org-canon` or a
    canon checkout. Every file is a link, and `stubs` (a path from the
    canon's top to its text) replace theirs, as `belt`'s do.

    Returns:
        A planter returning `dest`, as a Path.

    """

    def planted(
        dest: Path | str, *also: str, stubs: Mapping[str, str] | None = None
    ) -> Path:
        names = support.tracked(
            support.CANON, "__main__.py", "mise/", "belt/", "release/", *also
        )
        return plant(Path(dest), names, stubs or {})

    return planted


@fixture(scope="session")
def track() -> support.Track:
    """Give a row the tracker: a tree made a repository of its files (#2007).

    A belt task reads the files git tracks, never a directory's walk, so
    a row that plants files for a task body to read tracks them, under
    `env`. Idempotent: a tree already a repository is added to.

    Returns:
        The tracker.

    """

    def tracking(tree: Path | str) -> None:
        for args in (("init", "-q"), ("add", "-A")):
            subprocess.run(
                ["git", "-C", str(tree), *args],
                env=support.environment(),
                capture_output=True,
                check=True,
            )

    return tracking


@fixture(scope="session")
def rustc() -> support.Rustc:
    """Give a row the stand-in `rustc` writer (#1877).

    Returns:
        The writer: `bin_dir/rustc`, answering `rustc -vV` as
        `support.rustc_verbose` renders it; it returns the stub's path.

    """

    def written(bin_dir: Path) -> Path:
        stub = bin_dir / "rustc"
        stub.write_text(support.RUSTC_STUB)
        stub.chmod(0o755)
        return stub

    return written


@fixture
def as_task(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Name the task a helper runs under, recording nothing (#1934).

    The finding writer reads MISE_TASK_NAME and ORG_FINDINGS. Unnamed,
    a finding names the running program; an empty ORG_FINDINGS records
    nothing.

    Returns:
        The namer: `as_task("lint:task-shell")`.

    """

    def name(task: str) -> None:
        monkeypatch.setenv("MISE_TASK_NAME", task)
        monkeypatch.setenv("ORG_FINDINGS", "")

    return name


@fixture(scope="session")
def task_run(tmp_path_factory: pytest.TempPathFactory) -> support.TaskRunner:
    """Give a row what mise gives a belt task's file (#1934, #2189).

    `argv` is bash, found by `tool` on the suite's PATH, so a row whose
    child PATH holds only its stubs still runs it, then the task's file,
    which runs on its own shebang and `set -euo pipefail`; a row that
    runs edited text passes it as `source`, written to a file of its
    own. `env` is what a row merges into its environment:
    MISE_TASK_NAME, the task's name, which the finding writer reads
    (#1890), and BASH_ENV, the belt's findings.sh, which the belt's
    `[env]` names so every task has `org_finding`.

    Returns:
        The runner.

    """
    bash = support.tool("bash")
    writer = str(script(support.MISE, "findings.sh"))

    def run(name: str, source: str | None = None) -> support.TaskRun:
        path = support.task_file(name)
        if source is not None:
            path = tmp_path_factory.mktemp("task") / path.name
            path.write_text(source)
            path.chmod(0o755)
        return support.TaskRun(
            [bash, str(path)], {"MISE_TASK_NAME": name, "BASH_ENV": writer}
        )

    return run


@fixture
def flushed(monkeypatch: pytest.MonkeyPatch) -> Callable[[], support.Flushed]:
    """Stand a recorder of flushes in for standard output (#1872).

    pytest's captures write through, so neither `capsys` nor `capfd`
    tells a line printed with `flush=True` from one printed bare. The
    stand-in keeps what had been written at each flush. It is installed
    when the row calls it, in the row's own body: the capture sets
    `sys.stdout` again as each phase starts, so one installed at setup
    is gone by the call.

    Returns:
        The installer: `out = flushed()`, standard output until teardown.

    """

    def install() -> support.Flushed:
        out = support.Flushed()
        monkeypatch.setattr(sys, "stdout", out)
        return out

    return install


@fixture
def alive() -> Iterator[subprocess.Popen[bytes]]:
    """Start a process that lives until the row ends (#1872).

    A run named for a live pid. The runner's own pid is live too, but a
    probe that sent a real signal would signal the runner, and the row
    could not say how it ended; this child it can.

    Yields:
        The child, sleeping; killed at teardown.

    """
    with subprocess.Popen(["sleep", "600"]) as child:
        try:
            yield child
        finally:
            child.kill()
