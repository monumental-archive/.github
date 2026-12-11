"""support's helpers, shared by both suites (#2706).

tests/unit/test_support.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

import ast
import subprocess
from typing import TYPE_CHECKING, Literal

from belt import call_names

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support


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
    raise TypeError(f"{type(node).__name__} carries no line")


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


# The two builders of a child's environment (#2706): the root's, and the
# repository suite's, which adds the tree a started belt runs as.
ENVIRONMENTS = frozenset({"support.environment", "repo_support.environment"})


class Environments:
    """Where each child environment in one test file comes from (#1542).

    An environment read from an attribute (`self.env`, `planted.env`)
    is followed to where the attribute is bound (#2706): an assignment
    to `self.<attr>` in a class, or a dataclass field, judged by the
    argument each construction hands it. The classes are this file's
    and those it imports from a tests/support module, which `sources`
    reads by module name.
    """

    def __init__(
        self, source: str, sources: Callable[[str], str | None] = lambda _: None
    ) -> None:
        """Read the file's assignments, returns and parameters by scope."""
        self.sources = sources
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
        return self.held(node, seen)

    def held(self, node: ast.AST, seen: frozenset[str]) -> bool | None:
        """Say whether a name or an attribute holds a hermetic environment.

        Returns:
            True when everything it holds is; False for `os.environ`, for
            anything else that is no name, and for an attribute bound
            nowhere; None for a parameter, judged where it is passed.

        """
        name = traced(node)
        if name is None or dotted(node) == "os.environ":
            return False
        if name in seen:
            return True
        found = self.values(name, node)
        if found is not None:
            return all(self.hermetic(v, seen | {name}) for v in found)
        if "." not in name:
            return None
        return self.attribute(name.rpartition(".")[2], seen | {name})

    def attribute(self, attr: str, seen: frozenset[str]) -> bool:
        """Say whether every binding of an attribute is hermetic.

        Returns:
            True when the attribute is bound somewhere, in this file or a
            support module it imports, and every binding starts from an
            environment's builder; False when it is bound nowhere, or any
            binding is built otherwise.

        """
        readers = [self, *self.imported()]
        bindings = [b for reader in readers for b in reader.bindings(attr)]
        return bool(bindings) and all(
            reader.hermetic(value, seen) is True for reader, value in bindings
        )

    def imported(self) -> list[Environments]:
        """Read the tests/support modules this file imports from.

        Returns:
            One reader per module `sources` can read.

        """
        out: list[Environments] = []
        for node in self.module.body:
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "tests.support."
            ):
                text = self.sources(node.module or "")
                if text is not None:
                    out.append(Environments(text))
        return out

    def bindings(self, attr: str) -> list[tuple[Environments, ast.AST]]:
        """Find what binds an attribute in this file's classes.

        Returns:
            Each value assigned to the attribute (`traced` spells it
            `.<attr>`, whatever holds it), and each argument a
            construction of a dataclass hands its `<attr>` field.

        """
        out: list[tuple[Environments, ast.AST]] = [
            (self, value) for value in self.assigned.get((self.module, f".{attr}"), [])
        ]
        for cls in (n for n in ast.walk(self.module) if isinstance(n, ast.ClassDef)):
            fields = [
                f.target.id
                for f in cls.body
                if isinstance(f, ast.AnnAssign) and isinstance(f.target, ast.Name)
            ]
            dataclass = any("dataclass" in ast.unparse(d) for d in cls.decorator_list)
            if not dataclass or attr not in fields:
                continue
            index = fields.index(attr)
            for call in (n for n in ast.walk(self.module) if isinstance(n, ast.Call)):
                if dotted(call.func) != cls.name:
                    continue
                given = [k.value for k in call.keywords if k.arg == attr]
                if not given and index < len(call.args):
                    given = [call.args[index]]
                out += [(self, value) for value in given]
        return out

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
        return bool(aliases) and all(dotted(a) in ENVIRONMENTS for a in aliases or [])

    def builder(self, call: ast.Call, name: str) -> bool:
        """Say whether a call is itself one of the environment's builders.

        Returns:
            True for `support.environment(...)`, a state's `make_env`, and
            the `env` fixture where an enclosing function takes it.

        """
        if name in ENVIRONMENTS:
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


# What `ls-files` may carry and still be a plain listing of what a tree
# tracks (#1618): `repo_support.tracked`'s own question. Any other option
# asks git something else (`--others`, `--modified`, `--stage`, ...).
PLAIN_LISTING = frozenset({"-z", "--full-name", "--"})


def plain_listings(source: str) -> list[int]:
    """Find every line where a test asks git for the files a tree tracks.

    The law asks what the listing is, not whose tree it is (#1618's
    amendment): an argument list holding `ls-files` whose later words
    are all pathspecs, `-z`, `--full-name` or `--` is a plain listing,
    and a test makes it through `repo_support.tracked(root, ...)` whatever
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
# What names the canon's own tree in a test: `__file__`, and the
# repository suite's paths into it.
TREE_ROOTS = frozenset({
    "__file__",
    "repo_support.CANON",
    "repo_support.MISE",
    "repo_support.RELEASE",
    "repo_support.PACKAGE",
})


def from_tree(value: ast.AST, rooted: set[str]) -> bool:
    """Say whether an expression is a path in the canon's own tree.

    Returns:
        True when it reads `__file__` or a rooted name, and names no
        fixture directory on the way.

    """
    names = {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}
    names |= {
        f"repo_support.{n.attr}"
        for n in ast.walk(value)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == "repo_support"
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


def git(cwd: Path, *args: str, env: support.Env) -> None:
    """Run git in a scratch canon."""
    subprocess.run(["git", *args], cwd=cwd, env=env(), check=True)
