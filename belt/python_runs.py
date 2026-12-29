"""Read what a Python helper runs, exactly, from its syntax tree (#2037).

The release job installs (tests/repo/release/test_job_installs.py,
#1333) ask what a belt or release helper runs, to hold a job's list to
cover its calls. They read a helper here, and nothing here guesses: a
helper names what it runs in shapes that say so, and only those shapes
are read.

- A TOOL is called when its command is the literal first element (one
  word) of a list or tuple, wherever it stands: an argv, the one way a
  helper starts a tool; a module constant splatted later
  (`[*SHFMT, "-"]`); a list a wrapper runs (`rust_task.run([…])`). It
  is also called when it is looked up (`shutil.which("x")`,
  `pinned.tool("x")`, `pinned.toolchain("x")`, `pinned.missing("x")`),
  and when it is the first word of a string a subprocess call runs. A
  list headed by cargo, as a word or a lookup, whose second element is a
  literal word also calls `cargo-<word>`: `[pinned.toolchain("cargo"),
  "llvm-cov", …]` runs the cargo-llvm-cov plugin. In each, a module name
  bound to a string constant reads as that string.
- A TASK or a SCRIPT runs when a string inside a subprocess call's
  arguments names it (`mise run audit:deny`, #1903).
- An IMPORT is every `import` and `from ... import`, at any depth.

A tool named only in a message string, a docstring, a comment, a
variable or a function name is no call. A command computed at run
time is not read at all: a tool only such a command starts, and the
job's list omits, is not installed, so the job fails by name.

Stdlib plus belt/call_names.py, and belt/decoded.py's refusal.
"""

import ast
import re
from typing import NamedTuple

from belt import call_names, decoded

# What `ast.parse` raises of source it cannot read: one nested deeper than
# its stacks is no SyntaxError.
UNPARSED = (SyntaxError, RecursionError, MemoryError)

# The subprocess calls whose first argument is the command (#1499).
SUBPROCESS = frozenset(
    f"subprocess.{name}" for name in ("run", "check_output", "check_call", "Popen")
)

# The calls that find a tool by its command name.
LOOKUPS = frozenset({
    "shutil.which",
    "belt.pinned.tool",
    "belt.pinned.toolchain",
    "belt.pinned.missing",
})

# The command whose literal second word names a plugin it runs, and
# the shape of that word.
CARGO = "cargo"
SUBCOMMAND = re.compile(r"[a-z][a-z0-9-]*")


class Runs(NamedTuple):
    """What a helper runs: commands (tools and imports) and tasks."""

    commands: set[str]
    tasks: list[str]


def parsed(text: str, name: str) -> ast.Module:
    """Parse a helper, or refuse it by name.

    Returns:
        The helper's syntax tree.

    Raises:
        decoded.UndecodableError: the parser cannot read the helper. Read
            as "calls nothing", it would hide a real call.

    """
    try:
        return ast.parse(text)
    except UNPARSED as error:
        raise decoded.UndecodableError(
            f"{name}: the parser cannot read it ({error})"
        ) from error


def constants(tree: ast.Module) -> dict[str, str]:
    """Read the module-level names bound to a string constant.

    Returns:
        Each such name, with its string.

    """
    out = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            out[node.targets[0].id] = node.value.value
    return out


def literal(node: ast.expr, names: dict[str, str]) -> str | None:
    """Read a string literal, or a module name bound to one.

    Returns:
        The string, or None for anything else.

    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    return None


def command(node: ast.expr, names: dict[str, str]) -> set[str]:
    """Read a command, which is one word: a sentence is prose.

    Returns:
        The word alone, or nothing for anything else.

    """
    text = literal(node, names)
    return {text} if text is not None and text.split() == [text] else set()


def calls(tree: ast.Module) -> set[str]:
    """Name the tools a helper calls (see the module docstring).

    Returns:
        Each command named by a lookup or heading a list or tuple, and
        the first word of a string a subprocess call runs.

    """
    qualify = call_names.qualifier(tree)
    names = constants(tree)

    def named(node: ast.expr) -> set[str]:
        """Read the command a lookup names, or a word itself.

        Returns:
            The command alone, or nothing for anything else.

        """
        if isinstance(node, ast.Call) and node.args and qualify(node.func) in LOOKUPS:
            node = node.args[0]
        return command(node, names)

    out: set[str] = set()
    for node in ast.walk(tree):
        match node:
            case ast.List(elts=[head, *rest]) | ast.Tuple(elts=[head, *rest]):
                started = named(head)
                out |= started
                sub = literal(rest[0], names) if rest else None
                if started == {CARGO} and sub and SUBCOMMAND.fullmatch(sub):
                    out.add(f"{CARGO}-{sub}")
            case ast.Call(func=func) if qualify(func) in LOOKUPS:
                out |= named(node)
            case ast.Call(func=func, args=[first, *_]) if qualify(func) in SUBPROCESS:
                out.update((literal(first, names) or "").split()[:1])
    return out


def imports(tree: ast.Module) -> set[str]:
    """Name the top-level module of every absolute import (#1903).

    A helper that imports a belt tool's module needs that tool
    installed, as `hypothesis` is.

    Returns:
        The first dotted part of each `import x.y` and `from x.y import`.

    """
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


def tasks(tree: ast.Module) -> list[str]:
    """Name every string inside a subprocess call's arguments (#1903).

    A task a subprocess call runs (`["mise", "run", "audit:deny"]`) is
    among them; a follower keeps the ones that are tasks.

    Returns:
        The strings, in tree order.

    """
    qualify = call_names.qualifier(tree)
    return [
        c.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and qualify(node.func) in SUBPROCESS
        for arg in [*node.args, *(k.value for k in node.keywords)]
        for c in ast.walk(arg)
        if isinstance(c, ast.Constant) and isinstance(c.value, str)
    ]


def python_code(text: str, name: str) -> Runs:
    """Read what a Python helper runs from its syntax tree alone.

    Returns:
        Its commands (`calls` and `imports`) and the strings its
        subprocess calls are handed.

    """
    tree = parsed(text, name)
    return Runs(calls(tree) | imports(tree), tasks(tree))
