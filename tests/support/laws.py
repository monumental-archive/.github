"""The readers behind the suite's laws, shared by both suites (#2706).

Each reads one test file's source and names the lines a law refuses: a
plain listing of what a tree tracks (#1618), and the belt or the canon
planted by hand (#1714). tests/repo/test_support.py holds the tracked
test files to them, and tests/unit/test_support.py judges each on
planted source. PLANTED and `git` serve rows of the same two files.
"""

import ast
import subprocess
from typing import TYPE_CHECKING

from belt import call_names

if TYPE_CHECKING:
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
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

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
