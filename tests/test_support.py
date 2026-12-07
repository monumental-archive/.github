"""Tests for support.py and the law it holds the suite to (#1514).

The helper: a variable the suite's process carries reaches a fixture
only if INHERITED or a named tool extension names it; a row's override
always does. Its reader names the files a checkout tracks (#1618).
Its CANON is the repository git names, even imported from mutmut's
copy with a decoy's GIT_DIR in force (#2199).
The law: no
test file in the four discovery roots builds a fixture's environment by
copying the caller's, or asks git for a plain listing of what a tree
tracks instead of calling support.tracked (#1618).
"""

import ast
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest

from belt import call_names, decoded
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

HERE = support.MISE

CANON = HERE.parent
# The suite's one discovery root (#2177).
ROOTS = ("tests",)

# The release job's step inputs, the runner's ambient, and the
# provisioning the gate exports: each has reached, or could reach, a
# script under test by inheritance (#1508).
PLANTED = {
    "VERSION": "1.69.4",
    "PLAN": "{}",
    "APP_SLUG": "canon-release",
    "GITHUB_REF": "refs/heads/main",
    "RUNNER_TEMP": "/runner-temp",
    "ORG_PGRX_MAJORS": "17,18",
    "GIT_DIR": "/nowhere/.git",
    "GIT_INDEX_FILE": "/nowhere/.git/index",
}

# A whole-mapping read of the environment, by method (#1638).
WHOLE_READS = frozenset({"copy", "items", "keys", "values"})


def environment_names(module: ast.Module) -> tuple[set[str], set[str]]:
    """Name what the file binds to `os` and to the environment itself.

    `import os` and `import os as x` bind the module; `from os import
    environ` (aliased or not) and `name = <the environment>` bind the
    environment, followed until nothing new is bound.

    Returns:
        The names bound to `os`, and the names bound to `os.environ`.

    """
    modules: set[str] = set()
    environs: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name == "os"}
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            environs |= {a.asname or a.name for a in node.names if a.name == "environ"}
    assigned = [
        (t.id, node.value)
        for node in ast.walk(module)
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name)
    ]
    grew = True
    while grew:
        grew = False
        for name, value in assigned:
            if name not in environs and is_environment(value, modules, environs):
                environs.add(name)
                grew = True
    return modules, environs


def is_environment(node: ast.AST, modules: set[str], environs: set[str]) -> bool:
    """Say whether an expression IS the process environment, whole.

    Returns:
        True for `os.environ` through any binding of `os`, or a name
        bound to the environment.

    """
    if isinstance(node, ast.Name):
        return node.id in environs
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id in modules
    )


def copies(source: str) -> list[int]:
    """Find every line where a file reads the environment whole (#1638).

    A copy is a dict display with `**` the environment; `dict(...)`
    given it, plainly or as `**`; `.copy()`, `.items()`, `.keys()` or
    `.values()` on it; it as either side of `|`, the right of `|=`, or
    an argument of `.update(`; a comprehension or `for` over it. One
    variable read (`os.environ["X"]`, `.get("X")`, `in`) is not a copy,
    nor is `mock.patch.dict(os.environ, env, clear=True)`, which
    REPLACES the environment: it calls an attribute `dict`, never the
    bare name.

    Returns:
        The line of each copy, sorted.

    """
    module = ast.parse(source)
    modules, environs = environment_names(module)

    def env(node: ast.AST | None) -> bool:
        return node is not None and is_environment(node, modules, environs)

    return sorted(line_of(node) for node in ast.walk(module) if reads_whole(node, env))


def line_of(node: ast.AST) -> int:
    """Name the line a node `reads_whole` accepts stands on.

    Returns:
        A comprehension's iterable's line; any other node's own.

    Raises:
        TypeError: a node that carries no line, which `reads_whole`
            never accepts.

    """
    if isinstance(node, ast.comprehension):
        return node.iter.lineno
    if isinstance(node, (ast.expr, ast.stmt)):
        return node.lineno
    msg = f"{type(node).__name__} carries no line"
    raise TypeError(msg)


def reads_whole(node: ast.AST, env: Callable[[ast.AST | None], bool]) -> bool:
    """Say whether one node reads the environment whole (see `copies`).

    Returns:
        True for each shape `copies` names.

    """
    if isinstance(node, ast.Dict):
        return any(
            k is None and env(v) for k, v in zip(node.keys, node.values, strict=True)
        )
    if isinstance(node, ast.Call):
        func = node.func
        given = [*node.args, *(k.value for k in node.keywords if k.arg is None)]
        if isinstance(func, ast.Name):
            return func.id == "dict" and any(env(a) for a in given)
        return isinstance(func, ast.Attribute) and (
            (func.attr in WHOLE_READS and env(func.value))
            or (func.attr == "update" and any(env(a) for a in given))
        )
    if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, ast.BitOr):
        sides = [node.left, node.right] if isinstance(node, ast.BinOp) else [node.value]
        return any(env(side) for side in sides)
    if isinstance(node, (ast.comprehension, ast.For, ast.AsyncFor)):
        return env(node.iter)
    return False


# What starts a process, by module: `subprocess.run(...)`, `os.execv(...)`.
# What starts a process, by its module's own dotted name, however the
# file imported it (call_names.qualifier): exact names, and the `os`
# families by prefix (`os.execve`, `os.spawnlpe`, `os.posix_spawnp`).
STARTS = frozenset({
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.check_output",
    "subprocess.check_call",
    "subprocess.call",
    "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
})
STARTS_BY_PREFIX = ("os.exec", "os.spawn", "os.posix_spawn")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

# What a row expects, named so each carries its element type.
NOTHING: list[object] = []
LINE_TWO: list[int] = [2]
NO_NAMES: set[str] = set()


def dotted(node: ast.AST) -> str | None:
    """Spell a name or one attribute of a name: `env`, `self.env`.

    Returns:
        The spelling, or None for anything else.

    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def traced(node: ast.AST) -> str | None:
    """Spell what an environment is held in: a name, or an attribute by its name.

    An attribute is spelled `.env` whatever object holds it: a state
    class sets `self.env` and its rows read `state.env` (#2177).

    Returns:
        The spelling, or None for anything else.

    """
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f".{node.attr}"
    return dotted(node)


def starts_process(spelled: str | None) -> bool:
    """Say whether a call, by its dotted name, starts a process.

    Returns:
        True for a name in STARTS or under a STARTS_BY_PREFIX family.

    """
    return spelled in STARTS or (spelled or "").startswith(STARTS_BY_PREFIX)


def given_environment(call: ast.Call, spelled: str) -> list[ast.expr]:
    """Find the environment a process-starting call is handed.

    Returns:
        Its `env=` argument; for `os.posix_spawn` and `os.posix_spawnp`,
        the third by place; for `os.execve` and the other `os.exec*` and
        `os.spawn*` names ending in `e`, the last by place.

    """
    given = [k.value for k in call.keywords if k.arg == "env"]
    if spelled.startswith("os.posix_spawn"):
        given += call.args[2:3]
    elif spelled.startswith(("os.exec", "os.spawn")) and spelled.endswith("e"):
        given += call.args[-1:]
    return given


class Environments:
    """Where each child environment in one test file comes from (#1542)."""

    def __init__(self, source: str) -> None:
        """Read the file's assignments, returns and parameters by scope."""
        self.module = ast.parse(source)
        self.qualify = call_names.qualifier(self.module)
        self.parent: dict[ast.AST, ast.AST] = {}
        # (scope, name) -> values; scope is a function or the module.
        self.assigned: dict[tuple[ast.AST, str], list[ast.AST]] = {}
        self.returns: dict[str, list[ast.AST]] = {}
        self.params: dict[str, list[str]] = {}
        # Per function: the parameters typed as the `env` fixture.
        self.builders: dict[ast.AST, set[str]] = {}
        for node in ast.walk(self.module):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
        for node in ast.walk(self.module):
            if isinstance(node, FUNCTIONS):
                a = node.args
                self.params[node.name] = [
                    x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs)
                ]
                self.builders[node] = {
                    x.arg
                    for x in (*a.posonlyargs, *a.args, *a.kwonlyargs)
                    if x.annotation is not None
                    and ast.unparse(x.annotation) == "support.Env"
                }
                self.returns[node.name] = [
                    n.value
                    for n in ast.walk(node)
                    if isinstance(n, ast.Return) and n.value
                ]
            elif (
                isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None
            ):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                # A class body's names are its attributes: no function
                # reads them by their bare name.
                in_class = isinstance(self.parent.get(node), ast.ClassDef)
                for target in targets:
                    name = traced(target)
                    if name is not None and not (in_class and "." not in name):
                        scope = self.module if "." in name else self.scope(node)
                        self.assigned.setdefault((scope, name), []).append(node.value)

    def scope(self, node: ast.AST) -> ast.AST:
        """Name the function a node is in, or the module.

        Returns:
            The innermost enclosing function, else the module.

        """
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, FUNCTIONS):
                return node
        return self.module

    def values(self, name: str, at: ast.AST) -> list[ast.AST] | None:
        """Find what a name holds where it is read.

        Returns:
            Its assigned values in the nearest scope that assigns it, or
            None when no scope does (a parameter, or a global import).

        """
        scope = self.module if "." in name else self.scope(at)
        while True:
            found = self.assigned.get((scope, name))
            if found is not None:
                return found
            if scope is self.module:
                return None
            scope = self.scope(scope)

    def hermetic(self, node: ast.AST, seen: frozenset[str]) -> bool | None:
        """Say whether an environment starts from support.environment.

        Returns:
            True when it does, False when it is built otherwise, None
            when it is a parameter, judged where it is passed.

        """
        if isinstance(node, ast.Call):
            return self.called(node, seen)
        start = self.start(node)
        if start is not None:
            return start is not False and bool(self.hermetic(start, seen))
        name = traced(node)
        if name is None:
            return False
        if name in seen:
            return True
        found = self.values(name, node)
        if found is None:
            return None if "." not in name else False
        return all(self.hermetic(v, seen | {name}) for v in found)

    @staticmethod
    def start(node: ast.AST) -> ast.AST | Literal[False] | None:
        """Find the environment a composite expression starts from.

        Returns:
            The left of `|`, the first `**` of a display, or the mapping
            a comprehension filters; False for a display or comprehension
            that starts from nothing; None for any other node, which
            `hermetic` then judges itself (a conditional expression is
            not followed, so it is refused).

        """
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return node.left
        if isinstance(node, ast.Dict):
            first = node.keys[0] is None if node.keys else False
            return node.values[0] if first else False
        if isinstance(node, ast.DictComp):
            source = node.generators[0].iter
            if isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute):
                return source.func.value
            return False
        return None

    def called(self, call: ast.Call, seen: frozenset[str]) -> bool:
        """Say whether a call returns an environment from support.environment.

        Returns:
            True for `support.environment(...)`, the `env` fixture (a
            parameter typed `support.Env`, or a state's `make_env` it was
            stored as), an alias of one, `dict()` of one, or a function of
            this file whose every return is one.

        """
        name = dotted(call.func) or ""
        if self.builder(call, name):
            return True
        if name == "dict":
            return bool(call.args) and bool(self.hermetic(call.args[0], seen))
        function = name.rpartition(".")[2]
        if function in self.returns and function not in seen:
            found = self.returns[function]
            return bool(found) and all(
                self.hermetic(r, seen | {function}) for r in found
            )
        aliases = self.values(name, call) if name else None
        return bool(aliases) and all(
            dotted(a) == "support.environment" for a in aliases or []
        )

    def builder(self, call: ast.Call, name: str) -> bool:
        """Say whether a call is itself one of the environment's builders.

        Returns:
            True for `support.environment(...)`, a state's `make_env`, and
            the `env` fixture where an enclosing function takes it.

        """
        if name == "support.environment":
            return True
        if isinstance(call.func, ast.Attribute):
            return call.func.attr == "make_env"
        return isinstance(call.func, ast.Name) and self.builds(call.func.id, call)

    def builds(self, name: str, node: ast.AST) -> bool:
        """Say whether a name is the `env` fixture where a node stands.

        Returns:
            True when an enclosing function takes it typed `support.Env`.

        """
        while node in self.parent:
            node = self.parent[node]
            if name in self.builders.get(node, set()):
                return True
        return False

    def built_by_hand(self) -> list[int]:
        """Find every child environment not taken from support.environment.

        Returns:
            The line of each, sorted.

        """
        refused: set[int] = set()
        pending: list[tuple[str, str]] = []
        done: set[tuple[str, str]] = set()

        def judge(value: ast.expr, at: ast.AST) -> None:
            verdict = self.hermetic(value, frozenset())
            function = self.scope(at)
            if verdict is None and isinstance(function, FUNCTIONS):
                pending.append((function.name, dotted(value) or ""))
            elif not verdict:
                refused.add(value.lineno)

        calls = [n for n in ast.walk(self.module) if isinstance(n, ast.Call)]
        for call in calls:
            spelled = self.qualify(call.func)
            if not starts_process(spelled):
                continue
            for value in given_environment(call, spelled or ""):
                judge(value, call)
        while pending:
            forwarded = pending.pop()
            if forwarded in done:
                continue
            done.add(forwarded)
            for value, call in self.passed(*forwarded, calls):
                judge(value, call)
        return sorted(refused)

    def passed(
        self, function: str, param: str, calls: list[ast.Call]
    ) -> list[tuple[ast.expr, ast.Call]]:
        """Find what each call of a file's own function passes a parameter.

        Returns:
            Each passed value with its call.

        """
        names = self.params[function]
        bound = 1 if names[:1] in (["self"], ["cls"]) else 0
        out: list[tuple[ast.expr, ast.Call]] = []
        for call in calls:
            if (dotted(call.func) or "").rpartition(".")[2] != function:
                continue
            given = [k.value for k in call.keywords if k.arg == param]
            index = names.index(param) - (
                bound if isinstance(call.func, ast.Attribute) else 0
            )
            if not given and 0 <= index < len(call.args):
                given = [call.args[index]]
            out += [(value, call) for value in given]
        return out


def source_text(path: str) -> str:
    """Read a tracked file of the canon.

    Returns:
        The file's text.

    """
    return (CANON / path).read_text()


def listed_test_files() -> list[str]:
    """Name every test file in the four discovery roots.

    Returns:
        Their paths, relative to the canon.

    """
    return support.tracked(
        CANON,
        *(f"{r}/test_*.py" for r in ROOTS),
        *(f"{r}/prop_*.py" for r in ROOTS),
    )


# What `ls-files` may carry and still be a plain listing of what a tree
# tracks (#1618): `support.tracked`'s own question. Any other option
# asks git something else (`--others`, `--modified`, `--stage`, ...).
PLAIN_LISTING = frozenset({"-z", "--full-name", "--"})


def plain_listings(source: str) -> list[int]:
    """Find every line where a test asks git for the files a tree tracks.

    The law asks what the listing is, not whose tree it is (#1618's
    amendment): an argument list holding `ls-files` whose later words
    are all pathspecs, `-z`, `--full-name` or `--` is a plain listing,
    and a test makes it through `support.tracked(root, ...)` whatever
    the root: the canon, a parameter, a scratch repository. The list is
    read wherever it is written: a process start, a name, the argument
    of a file's own `git()` wrapper.

    Returns:
        The line of each plain listing, sorted.

    """
    found: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.List, ast.Tuple)):
            continue
        words = [e.value if isinstance(e, ast.Constant) else None for e in node.elts]
        if "ls-files" not in words:
            continue
        after = words[words.index("ls-files") + 1 :]
        options = [w for w in after if isinstance(w, str) and w.startswith("-")]
        if all(w in PLAIN_LISTING for w in options):
            found.add(node.lineno)
    return sorted(found)


def which_calls(source: str) -> list[int]:
    """Find every line where a test looks a tool up itself (#1684).

    A call is judged by what it calls, however the file imported it
    (call_names.qualifier): `shutil.which`, `s.which` under `import
    shutil as s`, and `which` or its alias under `from shutil import
    which`. A name for `shutil.which` that is never called, as in
    `mock.patch.object(shutil, "which", ...)`, looks nothing up.

    Returns:
        The line of each call, sorted.

    """
    module = ast.parse(source)
    qualify = call_names.qualifier(module)
    return sorted(
        node.lineno
        for node in ast.walk(module)
        if isinstance(node, ast.Call) and qualify(node.func) == "shutil.which"
    )


# What copies or links a file, by its module's dotted name (#1714):
# the first argument, or `src=`, is what is planted.
PLANTERS = frozenset({
    "shutil.copy",
    "shutil.copy2",
    "shutil.copyfile",
    "shutil.copytree",
    "os.symlink",
    "os.link",
})
# The Path methods that plant: `link.symlink_to(target)`.
PATH_PLANTERS = frozenset({"symlink_to", "hardlink_to"})
# A fixture directory: what a test keeps under it is the test's own.
FIXTURES = "testdata"


# What names the canon's own tree in a test: `__file__`, and support's
# paths into it.
TREE_ROOTS = frozenset({
    "__file__",
    "support.CANON",
    "support.MISE",
    "support.RELEASE",
    "support.PACKAGE",
})


def from_tree(value: ast.AST, rooted: set[str]) -> bool:
    """Say whether an expression is a path in the canon's own tree.

    Returns:
        True when it reads `__file__` or a rooted name, and names no
        fixture directory on the way.

    """
    names = {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}
    names |= {
        f"support.{n.attr}"
        for n in ast.walk(value)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == "support"
    }
    fixture = any(
        isinstance(n, ast.Constant) and n.value == FIXTURES for n in ast.walk(value)
    )
    return bool(names & (rooted | TREE_ROOTS)) and not fixture


def bindings(scope: ast.AST) -> list[tuple[str, ast.AST]]:
    """Read what one scope binds to a plain name, and from what.

    A module's are its own statements; a function's are every
    assignment or `for` in its body, nested blocks included.

    Returns:
        Each (name, value) pair, a `for` target bound to its iterable.

    """
    nodes = scope.body if isinstance(scope, ast.Module) else list(ast.walk(scope))
    out: list[tuple[str, ast.AST]] = []
    for node in nodes:
        if isinstance(node, ast.Assign):
            out += [(t.id, node.value) for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            if isinstance(node.target, ast.Name):
                out.append((node.target.id, node.value))
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            targets = [n for n in ast.walk(node.target) if isinstance(n, ast.Name)]
            out += [(t.id, node.iter) for t in targets]
    return out


def tree_names(scope: ast.AST, outer: set[str]) -> set[str]:
    """Name what is a path in the canon's tree, in one scope.

    `outer` is what the module roots; a name the scope binds itself is
    rooted only by its own bindings.

    Returns:
        The rooted names visible in the scope.

    """
    bound = bindings(scope)
    own = {name for name, _ in bound}
    rooted = outer - own
    grew = True
    while grew:
        grew = False
        for name, value in bound:
            if name not in rooted and from_tree(value, rooted):
                rooted.add(name)
                grew = True
    return rooted


def planted_source(call: ast.Call, spelled: str | None) -> ast.AST | None:
    """Find what a call copies or links, when it is a planting call.

    Returns:
        The source path expression, or None for any other call.

    """
    func = call.func
    if spelled in PLANTERS:
        keyword = "src"
    elif isinstance(func, ast.Attribute) and func.attr in PATH_PLANTERS:
        keyword = "target"
    else:
        return None
    given = [*call.args[:1], *(k.value for k in call.keywords if k.arg == keyword)]
    return given[0] if given else None


def plants_from_tree(source: str) -> list[int]:
    """Find every line where a test links or copies the belt or canon (#1714).

    A planting call is `shutil.copy`, `copy2`, `copyfile`, `copytree`,
    `os.symlink` or `os.link` however imported (call_names.qualifier),
    or `Path.symlink_to` / `hardlink_to`. Its source is from the tree
    when it reads `__file__` or a name bound from it, in the module or
    in the call's own function; a fixture under `testdata/`, and a file
    the test wrote itself, are the test's own.

    Returns:
        The line of each such call, sorted.

    """
    module = ast.parse(source)
    qualify = call_names.qualifier(module)
    rooted = tree_names(module, set())
    parent = {
        child: node for node in ast.walk(module) for child in ast.iter_child_nodes(node)
    }

    def scope_of(node: ast.AST) -> ast.AST:
        while node in parent:
            node = parent[node]
            if isinstance(node, FUNCTIONS):
                return node
        return module

    scopes: dict[ast.AST, set[str]] = {}
    lines: list[int] = []
    for call in (n for n in ast.walk(module) if isinstance(n, ast.Call)):
        planted = planted_source(call, qualify(call.func))
        if planted is None:
            continue
        scope = scope_of(call)
        if scope not in scopes:
            scopes[scope] = rooted if scope is module else tree_names(scope, rooted)
        if from_tree(planted, scopes[scope]):
            lines.append(call.lineno)
    return sorted(lines)


# Excepted by name: the helper itself, and this file, which plants and
# names the spellings it looks for.
EXCEPTED = frozenset({"tests/support.py", "tests/test_support.py"})


# What support.environment lets through.
def test_planted_variables_do_not_reach_a_fixture(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """The job's inputs and git's own variables stay with the suite."""
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env("/fixture-home")
    reached = sorted(set(PLANTED) & set(environ))
    assert reached == NOTHING


def test_only_the_allow_list_is_inherited(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """Every inherited name is INHERITED's, or one the helper sets."""
    set_here = {
        "HOME",
        "ORG_CANON_DIR",
        "GIT_EDITOR",
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    }
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env()
    extra = set(environ) - set(support.INHERITED) - set_here
    assert extra == NO_NAMES


def test_a_rows_override_reaches_the_fixture(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A row states its own input, and that wins over the suite's."""
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env("/fixture-home", VERSION="2.0.0")
    assert environ["VERSION"] == "2.0.0"


def test_home_is_the_fixtures_or_the_suites(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A given home wins; without one the suite's HOME is kept."""
    monkeypatch.setenv("HOME", "/suite-home")
    assert env("/fixture-home")["HOME"] == "/fixture-home"
    assert env()["HOME"] == "/suite-home"


def test_each_tool_adds_exactly_its_names(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A tool extension adds its variables and nothing else."""
    every = {n for names in support.TOOLS.values() for n in names}
    planted = dict.fromkeys(every | set(support.INHERITED), "x")
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    base = set(env())
    for tool, names in support.TOOLS.items():
        assert set(names) - base == set(env(tools=(tool,))) - base


def test_an_unknown_tool_is_refused(env: support.Env) -> None:
    """A tool nobody measured has no extension to borrow."""
    with pytest.raises(KeyError):
        env(tools=("no-such-tool",))


def test_a_task_file_runs_under_bash_and_the_writer(
    task_run: support.TaskRunner,
) -> None:
    """task_run: bash and the task's file, the task's name, the writer."""
    writer = support.CANON / "mise" / "findings.sh"
    run = task_run("lint:dco")
    want: dict[str, str] = {"MISE_TASK_NAME": "lint:dco", "BASH_ENV": str(writer)}
    assert want == run.env
    bash: str = support.tool("bash")
    file = support.MISE / "tasks" / "lint" / "dco"
    assert [bash, str(file)] == run.argv
    assert writer.is_file()
    assert file.is_file()


def test_a_group_task_runs_its_default_file(task_run: support.TaskRunner) -> None:
    """`ci` is also a group: its file is `ci/_default` (#2189)."""
    assert task_run("ci").argv[-1] == str(support.MISE / "tasks" / "ci" / "_default")


def test_edited_source_runs_from_a_file_of_its_own(
    task_run: support.TaskRunner,
) -> None:
    """A row's own text is written to an executable file, never the belt's."""
    run = task_run("lint:dco", "#!/usr/bin/env bash\ntrue\n")
    path = Path(run.argv[-1])
    assert path != support.MISE / "tasks" / "lint" / "dco"
    assert path.read_text() == "#!/usr/bin/env bash\ntrue\n"
    assert path.stat().st_mode & 0o111


def test_config_lines_are_each_keys_whole_line(tmp_path: Path) -> None:
    """Each key to its one line, as the file holds it."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\nA = "é"\nB = 1\n[other]\nC = 2\n')
    lines = support.config_lines(config, "env", "A", "B")
    assert lines == {"A": 'A = "é"', "B": "B = 1"}


def test_a_key_on_no_line_is_red_by_name(tmp_path: Path) -> None:
    """A key the table does not hold on a line of its own is never planted."""
    config = tmp_path / "config.toml"
    config.write_text("[env]\nA = 1\n")
    with pytest.raises(AssertionError) as raised:
        support.config_lines(config, "env", "A", "B")
    assert str(raised.value) == "config.toml holds 0 `B = ` lines, not one"


def test_a_value_split_over_lines_is_the_loaders_refusal(tmp_path: Path) -> None:
    """The first line of a split value is no document: never planted half."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\nA = [\n  "x",\n]\n')
    with pytest.raises(decoded.UndecodableError) as raised:
        support.config_lines(config, "env", "A")
    with pytest.raises(decoded.UndecodableError) as loader:
        decoded.load_toml(b"A = [")
    assert str(raised.value) == str(loader.value)


def test_a_line_that_is_not_the_tables_value_is_red_by_name(tmp_path: Path) -> None:
    """The one `A = ` line is another table's: not the value the table holds."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\n"A" = 2\n[other]\nA = 1\n')
    with pytest.raises(AssertionError) as raised:
        support.config_lines(config, "env", "A")
    assert str(raised.value) == "the `A = ` line of config.toml is not the whole value"


class Tracked:
    """support.tracked, in a checkout (#1618)."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a repository with tracked files in and out of `vendor/`."""
        self.make_env = env
        self.root = tmp_path
        for name in ("a.py", "pkg/b.py", "pkg/c.sh", "vendor/v.py", "d.py"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("x\n")
        self.git("init", "-q")
        self.git("add", ".")

    def git(self, *args: str) -> None:
        """Run git in the planted repository."""
        subprocess.run(["git", *args], cwd=self.root, env=self.make_env(), check=True)


@fixture
def tracked_state(tmp_path: Path, env: support.Env) -> Tracked:
    """Give each row its own Tracked.

    Returns:
        The row's Tracked.

    """
    return Tracked(tmp_path, env=env)


def test_a_checkout_lists_what_git_tracks(tracked_state: Tracked) -> None:
    """The pathspecs select from the tracked files, excludes kept."""
    specs = (":!vendor/**", "*.py", "*.sh")
    selected: list[str] = ["a.py", "d.py", "pkg/b.py", "pkg/c.sh"]
    assert support.tracked(tracked_state.root, *specs) == selected


def test_an_empty_listing_is_red_by_name(tracked_state: Tracked) -> None:
    """Files asked for and none listed is never a pass."""
    with pytest.raises(RuntimeError) as raised:
        support.tracked(tracked_state.root, "*.rs")
    assert str(raised.value) == (
        f"support.tracked: git lists no tracked file under {tracked_state.root} "
        "for ['*.rs']"
    )


# Import the planted copy ahead of the suite's own tests package, the
# belt beside it, and print what it named.
IMPORT_COPY = (
    "import sys; sys.path[:0] = sys.argv[1:]; from tests import support;"
    " print(support.CANON); print(support.MISE)"
)


def imported_copy(tests: Path, env: support.Env, **overrides: str) -> str:
    """Import a copy of support.py planted in `tests`, as mutmut's copy holds it.

    The copy is imported in a process of its own, ahead of the suite's
    own `tests` package, under the row's overrides.

    Returns:
        What the import printed: its CANON and MISE, or its error.

    """
    tests.mkdir(parents=True)
    (tests / "__init__.py").write_text("")
    shutil.copyfile(support.CANON / "tests" / "support.py", tests / "support.py")
    ran = subprocess.run(
        [sys.executable, "-I", "-c", IMPORT_COPY, str(tests.parent), str(CANON)],
        env=env(**overrides),
        capture_output=True,
        text=True,
    )
    return ran.stdout + ran.stderr


def test_canon_is_the_repository_git_names_from_mutmuts_copy(
    tmp_path: Path, track: support.Track, env: support.Env
) -> None:
    """Under mutants/tests/, untracked, with GIT_DIR at another repository."""
    repo, other = tmp_path / "repo", tmp_path / "other"
    for tree in (repo, other):
        tree.mkdir()
        (tree / "README.md").write_text("A tree.\n")
        track(tree)
    said = imported_copy(repo / "mutants" / "tests", env, GIT_DIR=str(other / ".git"))
    top = repo.resolve()
    assert said == f"{top}\n{top / 'mise'}\n"


def test_canon_in_no_repository_is_red_by_name(
    tmp_path: Path, env: support.Env
) -> None:
    """A copy in no repository names support.CANON and the directory."""
    tests = tmp_path / "tests"
    said = imported_copy(tests, env)
    assert (
        f"RuntimeError: support.CANON: {tests.resolve()} is in no git repository: "
        in said
    )


@contextlib.contextmanager
def on_path(path: str) -> Generator[None]:
    """Replace the suite's PATH for one block, through pytest's monkeypatch.

    Yields:
        Nothing: the block runs with PATH set, restored after it.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("PATH", path)
        yield


class Tool:
    """support.tool and support.optional_tool (#1684)."""

    def __init__(self, tmp_path: Path) -> None:
        """Set up the rows' state."""
        self.set_up_tmp(tmp_path)
        self.set_up_test_tool(tmp_path)

    def set_up_tmp(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def set_up_test_tool(self, tmp_path: Path) -> None:
        """Plant a directory holding one executable, `planted-tool`."""
        self.bin = tmp_path
        (self.bin / "planted-tool").write_text("#!/bin/sh\n")
        (self.bin / "planted-tool").chmod(0o755)


@fixture
def tool_state(tmp_path: Path) -> Tool:
    """Give each row its own Tool.

    Returns:
        The row's Tool.

    """
    return Tool(tmp_path)


def test_a_present_tool_is_its_absolute_path(tool_state: Tool) -> None:
    """Found on PATH, the path is absolute."""
    with on_path(str(tool_state.bin)):
        found = support.tool("planted-tool")
    assert str(tool_state.bin / "planted-tool") == found
    assert Path(found).is_absolute()


def test_a_relative_path_entry_still_gives_an_absolute_path(tool_state: Tool) -> None:
    """A relative PATH entry is made absolute and normal, never resolved."""
    with on_path(os.path.relpath(tool_state.bin)):
        found = support.tool("planted-tool")
    assert str(tool_state.bin / "planted-tool") == found


def test_a_link_is_not_resolved(tool_state: Tool) -> None:
    """A mise shim is a link that dispatches on its own name."""
    shims = Path(tempfile.mkdtemp(dir=tool_state.tmp)).resolve()
    (shims / "shim").symlink_to(tool_state.bin / "planted-tool")
    assert str(shims / "shim") == support.tool("shim", path=str(shims))


def test_a_missing_tool_is_red_by_name(tool_state: Tool) -> None:
    """The message names the tool, where it looked, and the remedy."""
    with (
        on_path(str(tool_state.bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("no-such-tool")
    assert str(raised.value) == (
        "support.tool: no-such-tool is not on PATH;"
        " the belt provides it: run mise install"
    )


def test_the_search_path_is_honoured(tool_state: Tool) -> None:
    """`path=` is searched instead of the suite's PATH, both ways."""
    empty = Path(tempfile.mkdtemp(dir=tool_state.tmp)).resolve()
    with on_path(str(empty)):
        found = support.tool("planted-tool", path=str(tool_state.bin))
    assert str(tool_state.bin / "planted-tool") == found
    with (
        on_path(str(tool_state.bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("planted-tool", path=str(empty))
    assert f"the search path {str(empty)!r}" in str(raised.value)


def test_an_optional_tool_is_none_when_absent(tool_state: Tool) -> None:
    """Absence is the row's decision: None, never a raise."""
    with on_path(str(tool_state.bin)):
        assert support.optional_tool("no-such-tool") is None
        assert str(tool_state.bin / "planted-tool") == support.optional_tool(
            "planted-tool"
        )


def test_a_git_only_path_starts_git_and_nothing_else(tmp_path: Path) -> None:
    """The directory is made, holds the suite's git, and is the whole PATH."""
    bare = tmp_path / "bare"
    path = support.git_only(bare)
    assert path == str(bare)
    assert list(bare.iterdir()) == [bare / "git"]
    done = subprocess.run(
        ["git", "--version"], env={"PATH": path}, capture_output=True, check=True
    )
    assert done.stdout.startswith(b"git version ")


class Rustc:
    """support.rustc prints support.rustc_verbose (#1877)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@fixture
def rustc_state(tmp_path: Path) -> Rustc:
    """Give each row its own Rustc.

    Returns:
        The row's Rustc.

    """
    return Rustc(tmp_path)


def test_the_stand_in_prints_the_text_for_its_toolchain(
    rustc_state: Rustc, env: support.Env, rustc: support.Rustc
) -> None:
    """Unset is `stable`; RUSTUP_TOOLCHAIN names the release."""
    bin_dir = Path(tempfile.mkdtemp(dir=rustc_state.tmp)).resolve()
    stub = str(rustc(bin_dir))
    rows = (("", "stable"), ("nightly-2026-07-20", "nightly-2026-07-20"))
    for given, toolchain in rows:
        environ = env()
        environ.pop("RUSTUP_TOOLCHAIN", None)
        if given:
            environ["RUSTUP_TOOLCHAIN"] = given
        done = subprocess.run(
            [stub, "-vV"], env=environ, capture_output=True, text=True, check=True
        )
        assert support.rustc_verbose(toolchain) == done.stdout


class Belt:
    """support.belt and support.canon (#1714)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give each row a scratch directory."""
        self.tmp = tmp_path


@fixture
def belt_state(tmp_path: Path) -> Belt:
    """Give each row its own Belt.

    Returns:
        The row's Belt.

    """
    return Belt(tmp_path)


def test_every_tracked_belt_file_is_a_link_to_it(
    belt_state: Belt, belt: support.Belt
) -> None:
    """The whole belt, nothing more, each file the real one by link."""
    belt_dir = belt(belt_state.tmp / "belt")
    names = {n.removeprefix("mise/") for n in support.tracked(CANON, "mise/")}
    planted = {
        str(p.relative_to(belt_dir)) for p in belt_dir.rglob("*") if not p.is_dir()
    }
    assert names == planted
    unlinked = [
        n
        for n in sorted(names)
        if not (belt_dir / n).is_symlink()
        or (belt_dir / n).resolve() != (CANON / "mise" / n).resolve()
    ]
    assert list[str]() == unlinked


def test_a_stub_replaces_its_link_and_keeps_the_mode(
    belt_state: Belt, belt: support.Belt
) -> None:
    """A stub is a file of its own, executable where the real one is."""
    name = "tasks/lint/zizmor"
    real = CANON / "mise" / name
    mode = real.stat().st_mode & 0o7777
    assert mode & 0o100, f"{name} is not executable in the belt"
    belt_dir = belt(belt_state.tmp / "belt", stubs={name: "stub\n", "new.txt": "new\n"})
    assert not (belt_dir / name).is_symlink()
    assert (belt_dir / name).read_text() == "stub\n"
    assert mode == (belt_dir / name).stat().st_mode & 0o7777
    assert real.read_text() != "stub\n"
    assert (belt_dir / "new.txt").read_text() == "new\n"


def test_a_stub_never_writes_the_canon(belt_state: Belt, plant: support.Plant) -> None:
    """The stub is in the planted file; the canon's file is untouched (#1869)."""
    real = CANON / "mise" / "config.toml"
    before = real.read_bytes()
    dest = plant(
        belt_state.tmp / "belt", ["mise/config.toml"], {"mise/config.toml": "stub\n"}
    )
    assert dest != CANON
    assert not (dest / "mise" / "config.toml").is_symlink()
    assert (dest / "mise" / "config.toml").read_text() == "stub\n"
    assert before == real.read_bytes()


def test_a_file_added_to_the_belt_appears_unasked(
    belt_state: Belt,
    belt: support.Belt,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new helper, or a new sibling a script starts, needs no row change."""
    scratch = belt_state.tmp / "canon"
    (scratch / "mise").mkdir(parents=True)
    (scratch / "mise" / "a.py").write_text("x\n")
    git(scratch, "init", "-q", env=env)
    git(scratch, "add", ".", env=env)
    monkeypatch.setattr(support, "CANON", scratch)
    before = belt(belt_state.tmp / "before")
    (scratch / "mise" / "sub").mkdir()
    (scratch / "mise" / "sub" / "b.sh").write_text("x\n")
    git(scratch, "add", ".", env=env)
    after = belt(belt_state.tmp / "after")
    found: list[str] = sorted(str(p.relative_to(before)) for p in before.rglob("*.*"))
    grown: list[str] = sorted(str(p.relative_to(after)) for p in after.rglob("*.*"))
    once: list[str] = ["a.py"]
    both: list[str] = ["a.py", "sub/b.sh"]
    assert once == found
    assert both == grown
    assert scratch / "mise" / "sub" / "b.sh" == (after / "sub" / "b.sh").readlink()


def test_a_canon_holds_mise_release_and_what_the_row_names(
    belt_state: Belt, canon: support.Canon
) -> None:
    """`mise/` and `release/` always; anything else only when named."""
    tree = canon(
        belt_state.tmp / "canon",
        "security/identity.toml",
        stubs={"release/planted.py": "x\n"},
    )
    for name in (
        "belt/findings.py",
        "release/pgrx/build-root.sh",
        "security/identity.toml",
    ):
        assert CANON / name == (tree / name).readlink()
    assert not (tree / "slsa").exists()
    assert not (tree / "release" / "planted.py").is_symlink()


def git(cwd: Path, *args: str, env: support.Env) -> None:
    """Run git in a scratch canon."""
    subprocess.run(["git", *args], cwd=cwd, env=env(), check=True)


# No test file copies the caller's environment (#1514 item 3).
def test_no_test_file_copies_the_callers_environment() -> None:
    """Every fixture environment is built through support.environment."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in copies(source_text(path))
    ]
    assert offenders == NOTHING


def test_no_test_builds_a_child_environment_by_hand() -> None:
    """Every child environment starts from support.environment (#1542)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in Environments(source_text(path)).built_by_hand()
    ]
    assert offenders == NOTHING


def test_each_way_to_build_an_environment_is_judged() -> None:
    """Planted: hand-built environments refused by line; derived ones pass."""
    head = "import subprocess\n"
    refused = {
        "display": head + 'subprocess.run(a, env={"PATH": p})\n',
        "dict()": head + "subprocess.run(a, env=dict(PATH=p))\n",
        "a name": head + 'e = {"PATH": p}\nsubprocess.run(a, env=e)\n',
        "an attribute": head
        + 'self.env = {"A": "1"}\nsubprocess.run(a, env=self.env)\n',
        "an untyped env parameter": head
        + "def test_x(env) -> None:\n    subprocess.run(a, env=env(A='1'))\n",
        "a wrapper's parameter": head
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + 'run({"PATH": p})\n',
        "os.exec": (
            "import os\nos.execve(p, a, {'PATH': p})\nos.execvpe(p, a, env={})\n"
        ),
    }
    lines = {
        "display": [2],
        "dict()": [2],
        "a name": [3],
        "an attribute": [3],
        "an untyped env parameter": [3],
        "a wrapper's parameter": [4],
        "os.exec": [2, 3],
    }
    for name, source in refused.items():
        assert lines[name] == Environments(source).built_by_hand()

    allowed = {
        "the call": head + "subprocess.run(a, env=support.environment(A='1'))\n",
        "extended": head
        + "subprocess.run(a, env=support.environment() | {'A': '1'})\n",
        "spread": head + "subprocess.run(a, env={**support.environment(), 'A': '1'})\n",
        "a name, then edited": head
        + "e = support.environment()\ne.pop('A', None)\nsubprocess.run(a, env=e)\n",
        "a wrapper": head
        + "def clean():\n    return support.environment(A='1')\n"
        + "subprocess.run(a, env=clean())\n",
        "an alias": head + "h = support.environment\nsubprocess.run(a, env=h())\n",
        "a filter": head
        + "e = {k: v for k, v in support.environment().items() if k}\n"
        + "subprocess.run(a, env=e)\n",
        "a wrapper's parameter": head
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + "run(support.environment())\n",
        "no env": head + "subprocess.run(a)\n",
        "not a process": "f(env={'A': '1'})\n",
        "the fixture": head
        + "def test_x(env: support.Env) -> None:\n"
        + "    subprocess.run(a, env=env(A='1') | {'B': '2'})\n",
        "a state's builder": head
        + "def run(self) -> None:\n    subprocess.run(a, env=self.make_env())\n",
        "a parameter named as a class's field": head
        + "class Row:\n    env: dict[str, str] = {}\n"
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + "run(support.environment())\n",
    }
    for source in allowed.values():
        assert Environments(source).built_by_hand() == NOTHING


def test_every_spelling_of_a_process_start_is_judged() -> None:
    """Planted: each import form and each starter, refused at its line."""
    hand = "{'PATH': p}"
    refused = {
        "import as": f"import subprocess as sp\nsp.run(a, env={hand})\n",
        "from import": f"from subprocess import run\nrun(a, env={hand})\n",
        "from import as": (
            f"from subprocess import Popen as Spawn\nSpawn(a, env={hand})\n"
        ),
        "os as": f"import os as o\no.execve(p, a, {hand})\n",
        "from os": f"from os import execve\nexecve(p, a, {hand})\n",
        "posix_spawn": f"import os\nos.posix_spawn(p, a, {hand})\n",
        "posix_spawnp env=": f"import os\nos.posix_spawnp(p, a, env={hand})\n",
        "asyncio exec": (
            f"import asyncio\nasyncio.create_subprocess_exec(p, env={hand})\n"
        ),
        "asyncio shell": (
            f"from asyncio import create_subprocess_shell as sh\nsh(p, env={hand})\n"
        ),
        "conditional": (
            "import subprocess\n"
            f"subprocess.run(a, env=support.environment() if c else {hand})\n"
        ),
    }
    for source in refused.values():
        assert Environments(source).built_by_hand() == LINE_TWO
    allowed = {
        "import as": "import subprocess as sp\nsp.run(a, env=support.environment())\n",
        "posix_spawn": "import os\nos.posix_spawn(p, a, support.environment())\n",
        "a local run": "def run(a, env):\n    pass\nrun(a, env={'A': '1'})\n",
    }
    for source in allowed.values():
        assert Environments(source).built_by_hand() == NOTHING


def test_every_spelling_of_a_copy_is_found() -> None:
    """Planted: each way to read the environment whole, at its line."""
    planted = {
        "display": "import os\nenv = {**os.environ}\n",
        "multi-line display": (
            "import os\nenv = {\n    **os.environ,\n    'A': '1',\n}\n"
        ),
        "spaced display": "import os\nenv = { **os.environ }\n",
        "dict(env)": "import os\nenv = dict(os.environ)\n",
        "dict(**env)": "import os\nenv = dict(**os.environ)\n",
        "copy": "import os\nenv = os.environ.copy()\n",
        "items": "import os\nenv = dict(os.environ.items())\n",
        "keys": "import os\nnames = list(os.environ.keys())\n",
        "values": "import os\nvals = list(os.environ.values())\n",
        "or": "import os\nenv = os.environ | {'A': '1'}\n",
        "or, no space": "import os\nenv = os.environ|{'A': '1'}\n",
        "or, right": "import os\nenv = {'A': '1'} | os.environ\n",
        "or-assign": "import os\nenv = {}\nenv |= os.environ\n",
        "update": "import os\nenv = {}\nenv.update(os.environ)\n",
        "update **": "import os\nenv = {}\nenv.update(**os.environ)\n",
        "comprehension": (
            "import os\nenv = {k: v for k, v in\n    os.environ.items()}\n"
        ),
        "comprehension over keys": "import os\nenv = {k: 1 for k in os.environ}\n",
        "for": "import os\nenv = {}\nfor k in os.environ:\n    env[k] = 1\n",
        "from os import environ": "from os import environ\nenv = {**environ}\n",
        "from os import environ as e": (
            "from os import environ as e\nenv = e.copy()\n"
        ),
        "import os as x": "import os as x\nenv = dict(x.environ)\n",
        "name = os.environ": "import os\nsrc = os.environ\nenv = {**src}\n",
    }
    lines = {
        "display": [2],
        "multi-line display": [2],
        "spaced display": [2],
        "dict(env)": [2],
        "dict(**env)": [2],
        "copy": [2],
        "items": [2],
        "keys": [2],
        "values": [2],
        "or": [2],
        "or, no space": [2],
        "or, right": [2],
        "or-assign": [3],
        "update": [3],
        "update **": [3],
        "comprehension": [3],
        "comprehension over keys": [2],
        "for": [3],
        "from os import environ": [2],
        "from os import environ as e": [2],
        "import os as x": [2],
        "name = os.environ": [3],
    }
    for name, source in planted.items():
        assert lines[name] == copies(source)


def test_a_single_read_is_not_a_copy() -> None:
    """One variable, or a replacement of the whole, is allowed."""
    allowed = {
        "key": "import os\nx = os.environ['A']\n",
        "get": "import os\nx = os.environ.get('A', '')\n",
        "in": "import os\nx = 'A' in os.environ\n",
        "patch.dict": (
            "import os\nfrom unittest import mock\n"
            "with mock.patch.dict(os.environ, env, clear=True):\n    pass\n"
        ),
        "set one": "import os\nos.environ['A'] = '1'\n",
    }
    for source in allowed.values():
        assert copies(source) == NOTHING


def test_no_test_file_looks_a_tool_up_itself() -> None:
    """Every lookup is support.tool or support.optional_tool (#1684)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in which_calls(source_text(path))
    ]
    assert list[str]() == offenders


def test_every_spelling_of_a_lookup_is_found() -> None:
    """Planted: each way to call `shutil.which`, at its line."""
    planted = {
        "shutil.which": "import shutil\nX = shutil.which('git')\n",
        "from shutil import which": "from shutil import which\nX = which('git')\n",
        "from shutil import which as w": (
            "from shutil import which as w\nX = w('git')\n"
        ),
        "import shutil as s": "import shutil as s\nX = s.which('git')\n",
        "in a row": (
            "import shutil\nclass T:\n    def f(self):\n"
            "        return shutil.which('git', path='/bin')\n"
        ),
        "in a decorator": (
            "import shutil\nimport unittest\n"
            "@unittest.skipUnless(shutil.which('dash'), 'no dash')\n"
            "class T(unittest.TestCase):\n    pass\n"
        ),
    }
    lines = {
        "shutil.which": [2],
        "from shutil import which": [2],
        "from shutil import which as w": [2],
        "import shutil as s": [2],
        "in a row": [4],
        "in a decorator": [3],
    }
    for name, source in planted.items():
        assert lines[name] == which_calls(source)


def test_the_fixture_lookup_is_allowed() -> None:
    """The fixture's lookups, a patched `which`, and another `which` pass."""
    allowed = {
        "tool": "from tests import support\nX = support.tool('git')\n",
        "optional_tool": (
            "from tests import support\nX = support.optional_tool('dash')\n"
        ),
        "patched, not called": (
            "import shutil\nfrom unittest import mock\n"
            "with mock.patch.object(shutil, 'which', return_value=None):\n"
            "    pass\n"
        ),
        "a local which": "def which(x):\n    return x\nX = which('git')\n",
    }
    for source in allowed.values():
        assert list[int]() == which_calls(source)


def test_no_test_file_plants_the_belt_or_canon_itself() -> None:
    """Every planted belt or canon is support.belt or support.canon (#1714)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in plants_from_tree(source_text(path))
    ]
    assert list[str]() == offenders


def test_every_spelling_of_a_plant_is_found() -> None:
    """Planted: each way to link or copy the tree, at its line."""
    head = "import shutil\nfrom pathlib import Path\nBELT = support.MISE\n"
    planted = {
        "symlink_to": (head + "Path('x').symlink_to(BELT / 'a.py')\n", [4]),
        "hardlink_to": (head + "Path('x').hardlink_to(BELT / 'a.py')\n", [4]),
        "copy": (head + "shutil.copy(BELT / 'a.py', 'x')\n", [4]),
        "copy2": (head + "shutil.copy2(BELT / 'a.py', 'x')\n", [4]),
        "copyfile": (head + "shutil.copyfile(BELT / 'a.py', 'x')\n", [4]),
        "copytree": (head + "shutil.copytree(BELT, 'x')\n", [4]),
        "src=": (head + "shutil.copy(src=BELT / 'a', dst='x')\n", [4]),
        "os.symlink": (head + "import os\nos.symlink(BELT / 'a', 'x')\n", [5]),
        "from shutil import copy as c": (
            (
                "from shutil import copy as c\nfrom pathlib import Path\n"
                "HERE = support.MISE\nc(HERE / 'a', 'x')\n"
            ),
            [4],
        ),
        "a constant": (head + "S = BELT / 'a.sh'\nshutil.copy2(S, 'x')\n", [5]),
        "a local in a row": (
            head + "def f():\n    canon = support.CANON\n"
            "    shutil.copyfile(canon / 'REUSE.toml', 'x')\n",
            [6],
        ),
        "a loop over the tree": (
            head + "def f():\n    for p in BELT.iterdir():\n"
            "        Path('x').symlink_to(p)\n",
            [6],
        ),
    }
    for source, lines in planted.values():
        assert lines == plants_from_tree(source)


def test_the_fixture_and_the_tests_own_files_are_allowed() -> None:
    """The fixture's planting, a file the row wrote, a fixture, a tool."""
    head = "import shutil\nfrom pathlib import Path\nBELT = support.MISE\n"
    allowed = {
        "belt": head
        + "def test_x(belt: support.Belt) -> None:\n    belt('x', stubs={})\n",
        "a file the row wrote": (
            head + "def f(tmp):\n    src = tmp / 'a'\n    src.write_text('x')\n"
            "    shutil.copy(src, tmp / 'b')\n"
        ),
        "a fixture": (
            head + "DATA = BELT / 'testdata' / 'x'\nshutil.copy(DATA / 'a', 'y')\n"
        ),
        "a tool": head
        + "from tests import support\nPath('x').symlink_to(support.tool('git'))\n",
        "a local of the same name": (
            head + "def f(tmp):\n    BELT = tmp\n    shutil.copy(BELT / 'a', 'x')\n"
        ),
    }
    for source in allowed.values():
        assert list[int]() == plants_from_tree(source)


def test_no_test_file_asks_git_for_a_plain_listing() -> None:
    """Every listing of what a tree tracks goes through tracked (#1618)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        for line in plain_listings(source_text(path))
    ]
    assert offenders == NOTHING


def test_each_plain_listing_is_refused_whatever_the_root() -> None:
    """Planted: the parameter that leaked, cwd=, -C, a scratch tree, a wrapper."""
    refused = {
        "a parameter": (
            "def judge(root):\n"
            '    run([GIT, "-C", str(root), "ls-files", "--", "*.py"])\n'
        ),
        "cwd": 'run([GIT, "ls-files"], cwd=CANON)\n',
        "-C": 'run([GIT, "-C", str(CANON), "ls-files", "-z", "*.sh"])\n',
        "a scratch tree": 'tree = make()\nrun([GIT, "ls-files"], cwd=tree)\n',
        "a wrapper": 'files = git(["ls-files"], linked, home)\n',
        "a name": 'argv = (GIT, "ls-files", "--full-name")\nrun(argv)\n',
    }
    lines = {"a parameter": [2], "a scratch tree": [2]}
    for name, source in refused.items():
        assert lines.get(name, [1]) == plain_listings(source)
    allowed = {
        "another question": (
            'run([GIT, "ls-files", "--others", "--modified", "--exclude-standard"])\n'
        ),
        "the index": 'run([GIT, "ls-files", "--stage", "a"])\n',
        "tracked": 'support.tracked(tree, "*.py")\n',
        "text": 'X = "git ls-files"\n',
    }
    for source in allowed.values():
        assert list[int]() == plain_listings(source)
