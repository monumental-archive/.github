"""The repository suite's utilities: the canon as a tree (#1714, #2177, #2706).

What a repository row asks for beyond tests/support/shared.py: the
canon's tree and the delivered directories in it, the files it tracks, a task
file run as mise runs it, a command's guard read from its source, and
the environment a started belt is given. A unit row reaches none of
it: this module, and the fixtures in this directory's conftest.py, are
this suite's alone. A row imports it beside the root's:

    from tests.support import shared as support
    from tests.repo import support as repo_support

THE CANON is the repository this module's directory sits in, asked of
git (#2199). Under it, the directories a row reads the delivered files
from: the belt's own (`MISE`: task files, tool configs, tables), the
release scripts (`RELEASE`) and the package (`PACKAGE`). A row reads a
file of the tree with `read_text()`: no repository row runs in
mutmut's copy, which runs the unit suite alone (setup.cfg).

THE ENVIRONMENT A STARTED BELT IS GIVEN is tests/support/shared.py's, plus
the tree the belt is started as, ORG_CANON_DIR: the canon's own, or
the parent of a planted belt the row names as ORG_BELT_DIR. This
directory's `env` fixture is it.

The files a tree tracks are read here, through that environment
(#1618):

    names = repo_support.tracked(repo_support.CANON, "*.py")      # relative to CANON

A row that lists the canon's own tree calls `tracked`, never `git
ls-files` itself, so every listing runs under the same environment and
an empty one is red by name.

A law that reads a task's guard reads a command's guard here
(#2706): a belt task's file is one command, and `python_guard` names
the pathspecs its `main` tests before its first `skipped`:

    paths = repo_support.python_guard(module.read_text())

A row that runs a belt task runs its file as mise does (#1934,
#2189), through the conftest fixture `task_run`:

    run = task_run("lint:dco")                    # mise/tasks/lint/dco
    subprocess.run(run.argv, env=env(home) | run.env, ...)

`task_file` names the file, for a row that reads or edits it;
`task_run(name, source)` runs edited text in its place. `launched`
names the belt commands a text starts: it is the launcher's own reader
of the launch line, never a copy (#2706).

A row that needs a belt or a canon tree of its own gets the whole one
(#1714) from the conftest fixtures `belt` and `canon`, every tracked
file a link, with only what it stubs replaced (`plant` links any
tracked names; each typed here):

    belt_dir = belt(tmp / "tree", stubs={"mutants-go.sh": STUB})
    canon(work / ".org-canon")

A belt is planted as the tree it is delivered in: `mise/`, the `belt/`
package beside it (#2177) and the launcher at the top, `__main__.py`
(#2743), so a task that starts the tree, or a script that finds the
package beside its own directory, finds the planted one. `belt` returns
the `mise/` directory, ORG_BELT_DIR; its parent is ORG_CANON_DIR. A
stub named `belt/<module>.py` replaces a module of the planted package.

A hand-kept list of the files a helper reads goes stale the day it
gains an import or starts a sibling. No test links or copies a path
from the belt or the canon itself; `test_support.py` holds them to it.
"""

import ast
import contextlib
import os
import subprocess
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

from belt import decoded, identity, launcher, python_runs, selections
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping


def environment(
    home: Path | str | None = None,
    *,
    tools: Iterable[str] = (),
    **overrides: str,
) -> dict[str, str]:
    """Build a started belt's environment: the shared one, and its tree.

    Returns:
        `support.environment`'s, with ORG_CANON_DIR the canon's own;
        an ORG_BELT_DIR among the overrides brings its own parent,
        unless they name ORG_CANON_DIR too.

    """
    out = support.environment(home, tools=tools, ORG_CANON_DIR=str(CANON))
    out |= overrides
    belt_dir = overrides.get("ORG_BELT_DIR")
    if belt_dir and "ORG_CANON_DIR" not in overrides:
        out["ORG_CANON_DIR"] = str(Path(belt_dir).parent)
    return out


def toplevel(here: Path) -> Path:
    """Ask git for the top of the repository a directory sits in (#2199).

    git runs with an environment of PATH alone: the suite runs under
    `belt git-decoy`, which sets GIT_DIR at a decoy, and git obeys that
    whatever `-C` names. `environment` cannot serve here: it reads CANON.

    Returns:
        The repository's top, as git names it.

    Raises:
        RuntimeError: the directory is in no repository.

    """
    asked = subprocess.run(
        ["git", "-C", str(here), "rev-parse", "--show-toplevel"],
        env={"PATH": os.environ.get("PATH", "")},
        capture_output=True,
        text=True,
    )
    if asked.returncode != 0:
        raise RuntimeError(
            f"repo_support.CANON: {here} is in no git repository:"
            f" {asked.stderr.strip()}"
        )
    return Path(asked.stdout.strip())


# The canon under test: the repository this module's directory sits in,
# asked of git, never named from this file's place. Then the
# directories a test reads the delivered files from (#2177): the belt's
# own (task bodies, tool configs, tables), the release scripts, and the
# package.
CANON = toplevel(Path(__file__).resolve().parent)

MISE = CANON / "mise"

RELEASE = CANON / "release"

PACKAGE = CANON / "belt"

# A belt command as a call site names it (#2177, #2743): the launcher's
# own reader of its launch line, never a copy (#2706).
LAUNCHED = launcher.LAUNCH

launched = launcher.launched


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


# A command's guard, read from its syntax tree (#2706). The calls that
# read the tracked files, by the module and name each is defined at.
READS = {
    ("belt.tracked", "tracked"): "tracked",
    ("belt.tracked", "has"): "has",
    ("belt.selections", "selected"): "selected",
    ("belt.identity", "is_canon"): "is_canon",
}

# How deep the reader follows a call into the function it names.
DEPTH = 8


class CommandGuard(NamedTuple):
    """What a command tests before it may skip, and what it starts first.

    `paths` are the pathspecs read on the way to its first `skipped`
    return; `started` the tools a call on that way starts, as
    belt/python_runs.py reads a call, which run on every tree.
    """

    paths: frozenset[str]
    started: frozenset[str]


@dataclass
class _Module:
    """One module's syntax tree, read for what the reader follows."""

    name: str
    tree: ast.Module

    @cached_property
    def functions(self) -> dict[str, ast.FunctionDef]:
        """Name the module's top-level functions."""
        return {
            node.name: node
            for node in self.tree.body
            if isinstance(node, ast.FunctionDef)
        }

    @cached_property
    def constants(self) -> dict[str, object]:
        """Read the module's top-level names bound to a literal."""
        out: dict[str, object] = {}
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                [target] = node.targets
                if isinstance(target, ast.Name):
                    with contextlib.suppress(ValueError):
                        out[target.id] = ast.literal_eval(node.value)
        return out

    @cached_property
    def imported(self) -> dict[str, tuple[str, str | None]]:
        """Name what each imported name is: a module, or a module's name.

        Returns:
            `x` to (`belt.x`, None) for a module; (`belt.x`, `f`) for `f`.

        """
        out: dict[str, tuple[str, str | None]] = {}
        for node in self.tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    out[alias.asname or alias.name] = (alias.name, None)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    whole = f"{node.module}.{alias.name}"
                    out[alias.asname or alias.name] = (node.module, alias.name)
                    out.setdefault(
                        f"module:{alias.asname or alias.name}", (whole, None)
                    )
        return out

    @cached_property
    def prelude(self) -> list[ast.stmt]:
        """List the statements a call is read beside: imports and constants."""
        return [
            node
            for node in self.tree.body
            if isinstance(node, ast.Import | ast.ImportFrom | ast.Assign)
        ]

    def starts(self, node: ast.stmt | ast.expr, read: set[str]) -> set[str]:
        """Name the tools a statement starts, as belt/python_runs.py reads it.

        Read beside the module's imports and constants, so a call is
        qualified as the module names it; a constant argv the statement
        names (`[*SHFMT, "-"]`) starts what the constant heads, unless
        the statement only hands it to a tracked-file read (`read`).

        Returns:
            The commands.

        """
        stmt = node if isinstance(node, ast.stmt) else ast.Expr(node)
        alone = python_runs.calls(ast.Module(body=self.prelude, type_ignores=[]))
        beside = ast.Module(body=[*self.prelude, stmt], type_ignores=[])
        named = {n.id for n in ast.walk(stmt) if isinstance(n, ast.Name)} - read
        constants = [
            python_runs.calls(ast.Module(body=[*self.prelude[:i], a], type_ignores=[]))
            for i, a in enumerate(self.prelude)
            if isinstance(a, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id in named for t in a.targets)
        ]
        return (python_runs.calls(beside) - alone).union(*constants)


@dataclass
class _Reader:
    """A walk from `main` to the first `skipped` return it can reach."""

    sources: Callable[[str], str | None]
    paths: set[str]
    started: set[str]
    on: list[tuple[str, str]]

    def module(self, name: str) -> _Module | None:
        """Parse a belt module the walk reaches, by its dotted name.

        Returns:
            The module, or None for one outside the belt or not found.

        """
        if not name.startswith("belt"):
            return None
        text = self.sources(name)
        return None if text is None else _Module(name, ast.parse(text))

    def callee(
        self, mod: _Module, call: ast.Call
    ) -> tuple[_Module, ast.FunctionDef] | None:
        """Find the function a call names, in its module or another belt module.

        Returns:
            Its module and definition; None for any other call.

        """
        func = call.func
        imported = mod.imported
        where: tuple[str, str | None] | None = None
        name = ""
        if isinstance(func, ast.Name):
            if func.id in mod.functions:
                return mod, mod.functions[func.id]
            where, name = imported.get(func.id), func.id
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            alias = func.value.id
            where = imported.get(f"module:{alias}") or imported.get(alias)
            name = func.attr
        if where is None:
            return None
        module_name, attr = where
        found = self.module(module_name)
        if found is None:
            return None
        defined = found.functions.get(attr or name)
        return None if defined is None else (found, defined)

    def read(
        self, mod: _Module, node: ast.stmt | ast.expr, env: dict[str, object]
    ) -> bool:
        """Read one statement or test: its process starts, its reads, its calls.

        Returns:
            True when a call it makes reaches the skip.

        """
        read: set[str] = set()
        followed: list[tuple[ast.Call, _Module, ast.FunctionDef]] = []
        for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
            exists = _exists(call)
            if exists is not None:
                self.paths.add(exists)
                continue
            target = self.callee(mod, call)
            kind = READS.get((target[0].name, target[1].name)) if target else None
            if kind is None and target is None:
                kind = next((k for k in READS.values() if k == _called(call)), None)
            if kind is not None:
                self.paths |= _pathspecs(call, kind, {**mod.constants, **env})
                read |= {
                    n.id
                    for a in call.args
                    for n in ast.walk(a)
                    if isinstance(n, ast.Name)
                }
            elif target is not None:
                followed.append((call, *target))
        self.started |= mod.starts(node, read)
        return any(self.follow(mod, c, into, f, env) for c, into, f in followed)

    def follow(
        self,
        mod: _Module,
        call: ast.Call,
        into: _Module,
        function: ast.FunctionDef,
        env: dict[str, object],
    ) -> bool:
        """Walk a called function, its parameters bound to literal arguments.

        Returns:
            True when its walk reaches the skip.

        """
        key = (into.name, function.name)
        if key in self.on or len(self.on) >= DEPTH:
            return False
        bound: dict[str, object] = {}
        for param, arg in zip(function.args.args, call.args, strict=False):
            value = _value(arg, {**mod.constants, **env})
            if value is not None:
                bound[param.arg] = value
        self.on.append(key)
        try:
            return self.walk(into, function.body, bound)
        finally:
            self.on.pop()

    def walk(self, mod: _Module, body: list[ast.stmt], env: dict[str, object]) -> bool:
        """Read statements in order up to the first guard.

        Returns:
            True when the walk reaches a `skipped` return.

        """
        for statement in body:
            if isinstance(statement, ast.If) and self.guards(mod, statement.body):
                self.read(mod, statement.test, env)
                for inner in statement.body:
                    self.read(mod, inner, env)
                return True
            if self.read(mod, statement, env):
                return True
        return False

    def guards(self, mod: _Module, body: list[ast.stmt]) -> bool:
        """Say whether a branch is a guard: it skips, and every path ends.

        Returns:
            True when a `skipped` return is in it and each of its paths
            ends in a return, a raise or a call of a `Never` function.

        """
        skips = any(
            isinstance(n, ast.Return)
            and isinstance(n.value, ast.Call)
            and _called(n.value) == "skipped"
            for n in ast.walk(ast.Module(body=body, type_ignores=[]))
        )
        return skips and self.ends(mod, body)

    def ends(self, mod: _Module, body: list[ast.stmt]) -> bool:
        """Say whether every path through a block ends it.

        Returns:
            True for a block whose last statement returns, raises, calls a
            `Never` function, or is an `if` both of whose branches end.

        """
        if not body:
            return False
        last = body[-1]
        if isinstance(last, ast.Return | ast.Raise):
            return True
        if isinstance(last, ast.If):
            return self.ends(mod, last.body) and self.ends(mod, last.orelse)
        if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call):
            target = self.callee(mod, last.value)
            returns = target[1].returns if target else None
            named = returns.attr if isinstance(returns, ast.Attribute) else None
            named = returns.id if isinstance(returns, ast.Name) else named
            return named in {"Never", "NoReturn"}
        return False


def python_guard(
    source: str, sources: Callable[[str], str | None] = lambda _: None
) -> CommandGuard | None:
    """Read what a command tests before it may skip (#2706).

    A belt task's file is one command, so its guard is the command's:
    the first `if` reachable from `main`, through nested blocks and the
    functions it calls (its own module's, and a belt module's that
    `sources` names), whose branch returns `skipped(...)` and ends on
    every path. Its pathspecs are every one handed to `tracked`, `has`,
    `selected` or `is_canon` (the identity's declaration, #738), or a
    literal `Path(...).is_file()` or `.exists()`, on the way there: a
    read narrowed by a filter or by content still names them, and a
    pathspec computed at run time reads as every file, `*`. Nothing but
    a process start counts against the guard: the tools started on the
    way, as belt/python_runs.py reads a call, run on every tree.

    Returns:
        The guard; None when `main` reaches no skip.

    """
    command = _Module("__main__", ast.parse(source))
    main = command.functions.get("main")
    if main is None:
        return None
    reader = _Reader(sources, set(), set(), [])
    if not reader.walk(command, main.body, {}):
        return None
    return CommandGuard(frozenset(reader.paths), frozenset(reader.started))


def _called(call: ast.Call) -> str:
    """Name a call by its last word: `tracked.has(...)` is `has`.

    Returns:
        The word, or empty for a call of anything but a name.

    """
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _exists(call: ast.Call) -> str | None:
    """Read `Path("<literal>").is_file()` or `.exists()` as a pathspec.

    Returns:
        The literal, or None for any other call.

    """
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr not in {"is_file", "exists"}:
        return None
    made = func.value
    if (
        isinstance(made, ast.Call)
        and _called(made) == "Path"
        and len(made.args) == 1
        and isinstance(made.args[0], ast.Constant)
        and isinstance(made.args[0].value, str)
    ):
        return made.args[0].value
    return None


def _value(node: ast.expr, names: dict[str, object]) -> object | None:
    """Read an argument as a literal: a constant, or a name bound to one.

    Returns:
        The value; `selections.VENDOR` as its string; None when computed.

    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Attribute) and node.attr == "VENDOR":
        return selections.VENDOR
    return None


def _pathspecs(call: ast.Call, kind: str, names: dict[str, object]) -> set[str]:
    """Read the pathspecs one tracked-file read names.

    Returns:
        Each literal pathspec, exclusions left out; `*` for a read with
        none, or with one computed at run time.

    """
    if kind == "is_canon":
        return {identity.DECLARATION}
    if kind == "selected":
        first = _value(call.args[0], names) if call.args else None
        if isinstance(first, str) and first in selections.SELECTIONS:
            return {p for p in selections.SELECTIONS[first] if not p.startswith(":!")}
        return {"*"}
    words: list[object] = []
    for arg in call.args:
        value = _value(arg.value if isinstance(arg, ast.Starred) else arg, names)
        if value is None:
            return {"*"}
        words += value if isinstance(value, tuple | list) else [value]
    kept = {w for w in words if isinstance(w, str) and not w.startswith(":!")}
    return kept or {"*"}


# Where the belt's task files are (#2189): the task's name with `:` as
# `/`, and `<group>/_default` for a name that is also a group.
TASKS = MISE / "tasks"

DEFAULT = "_default"


@dataclass(frozen=True)
class TaskRun:
    """How mise runs one task file: the command line and what it adds."""

    argv: list[str]
    env: dict[str, str]


def task_file(name: str) -> Path:
    """Name the file a belt task runs (#2189).

    Returns:
        The path under mise/tasks/.

    """
    path = TASKS / name.replace(":", "/")
    return path / DEFAULT if path.is_dir() else path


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


def belt_statement(tree: Path | str, sha: str) -> str:
    """Name what the hooks' `belt` job states for a cache tree (#2190).

    `.config/mise/conf.d/belt-dir.toml`, beside the clone's links: the
    belt's path in `tree`, unless MISE_GLOBAL_CONFIG_FILE names one, and
    the pin's sha. tests/repo/test_belt_link_hook.py asserts the job writes
    exactly this; the rows that read a statement plant it.

    Returns:
        The file's text.

    """
    default = f"{tree}/mise/config.toml"
    return (
        "[env]\n"
        "ORG_BELT_DIR = \"{{ get_env(name='MISE_GLOBAL_CONFIG_FILE',"
        f" default='{default}') | dirname }}}}\"\n"
        f'ORG_BELT_PIN = "{sha}"\n'
    )


def tracked(root: Path | str, *pathspecs: str, **overrides: str) -> list[str]:
    """Name the files a tree tracks, relative to the tree's root (#1618).

    `root` is a checkout's top: the listing is git's NUL-separated one
    there, as belt/tracked.py reads it, for the pathspecs given, under
    `env` with the row's `overrides`.

    Returns:
        The names, in git's order.

    Raises:
        RuntimeError: git lists no file at all: an empty listing where
            files were asked for is never a pass.

    """
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", *pathspecs],
        env=environment(**overrides),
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
