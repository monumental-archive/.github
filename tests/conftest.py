"""The hooks every belt test runs under, and its fixtures (#2177, #2706).

Three hooks hold every test of every suite, unasked: one around
collection, two around each test. The two are hooks, `tryfirst` and
`trylast`, because they must run before any fixture the test takes is
set up and after every one is torn down: a fixture, autouse or not, is
ordered among the others, and a session fixture set up first would read
the job's environment before it was cleared (probed on pytest 9.2.0,
#2706).

- THE ENVIRONMENT (#1508, #857, #2886, #3881). While the test files are
  collected, and again while each test runs, `os.environ` is cleared to
  `support.environment()`: the variables INHERITED names, HOME and a
  git identity. A test file's import, a `parametrize` list, a collection
  hook, a fixture and a test see nothing from the job the suite runs in
  (a release job's `VERSION`, a hook's `GIT_DIR`, the gate's
  `MISE_TASK_NAME` and `ORG_FINDINGS`), and a process one of them starts
  inherits the same set. Restored when collection ends and at each
  test's teardown, never cleared for the whole run: the run's own
  machinery reads the job's variables (coverage reaches the xdist
  workers through one, and mutmut's next pytest run takes its arguments
  from `PYTEST_ADDOPTS`). The search by coverage (`audit:python-fuzz`) is
  the other runner of these tests: it collects them with pytest, so that
  hook holds there, and sets up a test's fixtures without the two around
  it. The autouse session fixture `hermetic` serves it: set up before any
  other fixture of ours, it gives the same state, and puts back the job's
  as the search moves to another test. Under pytest the hooks have done
  both by then, and it changes nothing.
- THE WORKING DIRECTORY (#1491). A test that changes directory and
  does not change back fails, by name, at its teardown (after its
  fixtures, so `monkeypatch.chdir` has been undone), and the suite's
  directory is restored for the next test. A test that needs another
  directory takes `monkeypatch.chdir`, which restores it.

Two more hold the run, before the first of those and after the last:

- THE SHIMS DIRECTORY (#3815). A mise that a row starts links every shim
  it writes to the first `mise` on `PATH`, which may be a row's
  stand-in. So `MISE_SHIMS_DIR` names a directory made for the run, and
  the machine's own shims stay as they are. It is set in the job's
  environment, not by a fixture: the hooks above put that environment
  back after each test, and INHERITED names the variable, so collection,
  every test and every process one starts have it. An xdist worker is a
  run of its own, with a directory of its own.

And these are asked for by name, in every suite:

- `env`: `support.environment`, the one environment a process a test
  starts is given, for the processes that remain (git, stele, a shell
  body); tests/repo/conftest.py's adds the tree a started belt runs as;
- `store`: the session's stand-in programs, each text written once and
  linked where a row asks for it (tests/support/standins.py, #3250);
- `track` makes a tree a row made a repository, and `rustc` plants the
  stand-in compiler (#2007, #1877). Each is a factory with nothing of
  its own to set up or tear down, so each is session-scoped, as `store`
  is, which a Hypothesis property can take too;
- `machine_pins`: a mise that names the machine's own cargo, for a row that
  runs the real one in a tree of its own (#3568);
- `as_task`: the task a helper runs under, named for the finding
  writer, with nothing recorded;
- `record`: `tool_run.over` recorded, no tool started, for a row that
  holds what a command hands its tool (#2706);
- `flushed`: a `support.Flushed` stood in for standard output, so a row
  can hold a line to being flushed as it is printed (#1872);
- `mutants_leg` and `mutants_gate`: the Python mutation leg's two
  tasks, each stepping into a planted repository, the second with its
  change's base committed (#2698);
- `tsc_projects`: a tracked tree of TypeScript projects, stood in as
  `lint:tsconfig-dials` (#699), which both suites' rows judge;
- `session_tree` and `outer_stops`: a tool that leaves processes behind,
  and what a stop does outside a session (#3143, #3173);
- `storage` and `plugin`: a directory of the row's own with a search's empty
  storage, and the belt's Hypothesis plugin, imported to read what is in it
  (#3926);
- `alive`: a child process, sleeping, for a row that needs a live pid
  other than the runner's own (#1872).

The fixtures that plant the canon's tree, and run a task's file, are
the repository suite's (tests/repo/conftest.py), so a unit row cannot
reach the tree.
"""

from __future__ import annotations

import importlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

# The helpers the suites share assert as the rows do (#2706): pytest
# rewrites a module's asserts only when it is a test module, a conftest
# or registered before it is imported, so a failing helper assert shows
# its values only when registered here, first.
pytest.register_assert_rewrite("tests.support")

from belt import pinned, session, tool_run
from belt.testing import property_runner
from tests.support import sessions, standins, tsconfig_dials
from tests.support import shared as support
from tests.support.workflow_command import Runner, runner_in

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Mapping
    from types import ModuleType

# The fixture tests run pytest on planted trees (tests/unit/test_conftest.py,
# tests/unit/test_pytest_config.py).
pytest_plugins = ("pytester",)


ENVIRON: pytest.StashKey[dict[str, str]] = pytest.StashKey()
DIRECTORY: pytest.StashKey[str] = pytest.StashKey()


def replace_environment(wanted: dict[str, str]) -> None:
    """Make this process's environment `wanted` and nothing else."""
    os.environ.clear()
    os.environ.update(wanted)


def start_clean() -> dict[str, str]:
    """Give this process the state a test starts in, whichever runner asks.

    What mise named for another test's tree is forgotten with it.

    Returns:
        The environment it had, to put back.

    """
    before = dict(os.environ)
    replace_environment(support.environment())
    pinned.toolchain.cache_clear()
    return before


def pytest_configure() -> None:
    """Give mise a shims directory of the run's own (#3815)."""
    os.environ["MISE_SHIMS_DIR"] = tempfile.mkdtemp(prefix="mise-shims-")


def pytest_unconfigure() -> None:
    """Take the run's shims directory away, and the variable that names it."""
    shutil.rmtree(os.environ.pop("MISE_SHIMS_DIR"))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection() -> Generator[None, object, object]:
    """Clear the environment while the test files are collected (#2886).

    Outermost, so every import, `parametrize` list and collection hook
    sees what a test sees. Under xdist each worker collects for itself;
    the controller has started them by now, in the job's environment.

    Returns:
        What collection returned.

    Yields:
        Nothing: collection runs in the cleared environment.

    """
    saved = dict(os.environ)
    replace_environment(support.environment())
    try:
        return (yield)
    finally:
        replace_environment(saved)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Hold the directory and clear the environment before a test.

    Runs first, so every fixture the test takes is set up in the
    environment it is given: the variables INHERITED names, HOME and a
    git identity.
    """
    item.stash[DIRECTORY] = str(Path.cwd())
    item.stash[ENVIRON] = start_clean()


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Restore the environment, and fail a test that moved the directory.

    Runs last, after the test's fixtures are torn down, so a
    `monkeypatch.chdir` has been undone before the directory is read.
    A test that moved it fails through `pytest.fail`, named.

    """
    replace_environment(item.stash[ENVIRON])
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


@pytest.fixture(scope="session", autouse=True)  # ruff: ignore[pytest-fixture-autouse] -- the state every test starts in
def hermetic() -> Generator[None]:
    """Start a test clean under the search by coverage, which runs no hook.

    Yields:
        Nothing: the session's other fixtures and its tests run cleared.

    """
    before = start_clean()
    yield
    replace_environment(before)


@pytest.fixture(scope="session")
def env() -> support.Env:
    """Give a row the environment a process it starts is given.

    Returns:
        `support.environment`.

    """
    return support.environment


@pytest.fixture(scope="session")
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


@pytest.fixture(scope="session")
def store() -> Generator[standins.Store]:
    """Give a row the session's stand-in programs (#3250).

    In a directory of Python's own making: the search by coverage has no
    `tmp_path_factory` to give (#3881).

    Yields:
        The store: `store.toolchain(bins / "cargo", CARGO)`.

    """
    with tempfile.TemporaryDirectory(prefix="standins-") as folder:
        yield standins.Store(Path(folder))


@pytest.fixture(scope="session")
def rustc(store: standins.Store) -> support.Rustc:
    """Give a row the stand-in `rustc` planter (#1877).

    Returns:
        The planter: `bin_dir/rustc`, answering `rustc -vV` as
        `support.rustc_verbose` renders it; it returns the stub's path.

    """

    def planted(bin_dir: Path) -> Path:
        return store.toolchain(bin_dir / "rustc", support.RUSTC_STUB)

    return planted


@pytest.fixture
def machine_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """Have mise name the machine's own toolchains, as a pin of theirs would.

    For a row that runs the real cargo in a tree of its own, which pins none
    (#3568): no tree of this repository's does.
    """
    mise = store.plant(
        tmp_path / "machine-pins" / "mise", standins.over(support.tool("mise"))
    )
    monkeypatch.setenv("PATH", str(mise.parent), prepend=os.pathsep)


@pytest.fixture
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


@pytest.fixture
def storage(
    pytester: pytest.Pytester,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Stand a row where `audit:python-fuzz` stands before a search (#3926).

    `pytester` gives the directory, and puts back the modules a reading in
    this process imports.

    Returns:
        The search's storage directory, empty.

    """
    as_task(property_runner.LABELS["fuzz"])
    path = pytester.path / "storage"
    path.mkdir()
    monkeypatch.setenv(property_runner.STORAGE, str(path))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    return path


@pytest.fixture
def plugin(storage: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[ModuleType]:
    """Import the plugin itself, for a row to read a record in this process.

    With a Hypothesis of its own, which reads the storage's name as it is
    imported: under `-v` pytest has one already, imported before the row named
    any. The row's takes the interpreter's one tracing slot, and gives it up
    as the row ends.

    Yields:
        The module.

    """
    del storage
    for name in [n for n in sys.modules if n.partition(".")[0] == "hypothesis"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
    yield importlib.import_module(property_runner.PLUGIN)
    sys.modules["hypothesis.internal.branches"].uninstall()


@pytest.fixture
def record(monkeypatch: pytest.MonkeyPatch) -> support.Record:
    """Give a row the stand-in for the tool: `tool_run.over`, recorded.

    A pinned tool is looked up as its bare name; belt/pinned.py's own rows
    hold the lookup.

    Returns:
        The recorder: the statuses each call ends with, in turn, in; each
        call's command and files, as they are made, out.

    """

    def recorded(*statuses: int) -> support.Calls:
        calls = []

        def over(
            command: list[str], files: list[str], env: Mapping[str, str] = os.environ
        ) -> int:
            assert env is os.environ
            calls.append((command, files))
            return statuses[len(calls) - 1]

        monkeypatch.setattr(tool_run, "over", over)
        monkeypatch.setattr(pinned, "tool", lambda name, _environment: name)
        return calls

    return recorded


@pytest.fixture
def mutants_leg(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> support.Enter:
    """Name the task audit:mutants, to step into a planted repository.

    Given a shard, the leg runs as repo-mutants.yml's matrix runs it:
    MUTANTS_SHARD names it, and MUTANTS_SUMMARY_DIR is `summary` beside
    the root.

    Returns:
        A function that steps into the root.

    """
    as_task("audit:mutants")

    def enter(root: Path, shard: str = "") -> None:
        if shard:
            monkeypatch.setenv("MUTANTS_SHARD", shard)
            monkeypatch.setenv("MUTANTS_SUMMARY_DIR", str(root.parent / "summary"))
        monkeypatch.chdir(root)

    return enter


@pytest.fixture
def mutants_gate(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> Callable[[Path], None]:
    """Name the gate's task, to step into a tree with its change's base.

    Returns:
        A function that commits what the tree tracks as origin/main's
        tip and steps in.

    """
    as_task("test:python-mutants")

    def enter(root: Path) -> None:
        monkeypatch.chdir(root)
        for args in (
            ("commit", "-q", "-m", "base"),
            ("update-ref", "refs/remotes/origin/main", "HEAD"),
        ):
            subprocess.run(["git", *args], env=support.environment(), check=True)

    return enter


@pytest.fixture
def tsc_projects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Callable[[dict[str, str]], None]:
    """Stand a row in a tracked tree of its files, as lint:tsconfig-dials does.

    Returns:
        A function that plants and tracks `files`, then steps in.

    """

    def plant(files: dict[str, str]) -> None:
        as_task(tsconfig_dials.TASK)
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return plant


@pytest.fixture
def runner(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Runner:
    """Name the files a step's outputs and a job's variables go to (#3708).

    Returns:
        Both files, empty.

    """
    return runner_in(tmp_path_factory.mktemp("runner"), monkeypatch)


@pytest.fixture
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


@pytest.fixture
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


@pytest.fixture
def session_tree(
    tmp_path: Path, env: support.Env, store: standins.Store
) -> Iterator[sessions.Tree]:
    """Give a row a tool that leaves processes behind (#3143).

    Whatever a failing row leaves is ended by its id.

    Yields:
        The row's Tree.

    """
    tree = sessions.Tree(tmp_path, env, store)
    yield tree
    for pid in tree.left():
        os.kill(pid, signal.SIGKILL)


@pytest.fixture
def outer_stops() -> Iterator[Callable[[int, object], None]]:
    """Stand in for what a stop does outside a session (#3143).

    A stop the leg does not hold is this row's failure, never the end of
    the process that runs the tests.

    Yields:
        The handler.

    """

    def reached(number: int, _frame: object) -> None:
        raise AssertionError(f"signal {number} was not the leg's to hold")

    before = {number: signal.signal(number, reached) for number in session.STOPS}
    yield reached
    for number, handler in before.items():
        signal.signal(number, handler)
