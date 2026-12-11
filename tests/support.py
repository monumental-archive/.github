"""The suite's utilities, one module (#1508, #1514, #1684, #1714, #2177).

The rule that holds every test, its process environment cleared and its
directory held, is tests/conftest.py's hooks. What is here is what a
test asks for: the environment a process it starts is given, the tools
it runs, the trees it plants, and a task body run as mise runs it.

THE ENVIRONMENT A STARTED PROCESS IS GIVEN. A fixture's process inherits
from the suite's only what INHERITED names, plus what a named tool
extension in TOOLS adds, then HOME, a git identity and the row's own
overrides. Nothing else reaches it, so no script input arrives from the
job the suite happens to run in: the release job exports `VERSION`, and
a row asserting "VERSION must be set" inherited it and the canon could
not tag (#1508). git's own variables are never inherited either (#857):
under a hook git exports `GIT_DIR`, and a fixture that inherits it
writes into the real repository.

    def test_x(env: support.Env) -> None:
        environ = env(home)                       # a fixture HOME
        environ = env(tools=("mise",), FOO="1")   # the caller's HOME

An ALLOW-list on purpose. The deny-lists it replaced (drop `GIT_*`,
drop the forge's and the runner's) kept everything else, and missed
the next variable a job exported. A row that needs a variable states
it in its overrides; a tool that needs one gets it in its extension,
with why. tests/conftest.py's hooks clear every test's own process to
this same environment, unasked; the `env` fixture (conftest.py, built
by `environment` here) is for the processes a test starts: git, stele,
a shell body, a tool.

The files a tree tracks are read here too, through the same
environment (#1618):

    names = support.tracked(CANON, "*.py")        # relative to CANON
    support.track(tree)                           # plant, then track it all

A test that lists the canon's own tree calls `tracked`, never `git
ls-files` itself, so every listing runs under the same environment and
an empty one is red by name.

A row that reads a source file as text, not by importing it, reads it
through `source`: the canon's index for a file of the canon, so under
mutmut it reads the text as written, not the copy's rewrite (#2696).

    text = support.source(support.PACKAGE / "decoded.py")

A law that reads a task's guard reads a command's guard here
(#2706): a belt task's file is one command, and `python_guard` names
the pathspecs its `main` tests before its first `skipped`:

    paths = support.python_guard(support.source(module))

A row that runs a belt task runs its file as mise does (#1934,
#2189), through the conftest fixture `task_run`:

    run = task_run("lint:dco")                    # mise/tasks/lint/dco
    subprocess.run(run.argv, env=env(home) | run.env, ...)

`support.task_file` names the file, for a row that reads or edits it;
`task_run(name, source)` runs edited text in its place.

A test starts a tool by its bare name, as the belt does
(`subprocess.run(["git", ...])`): the child's PATH finds it, and a
missing one fails by its own name. A tool's path is looked up here only
where the path is itself a value (#1684):

    bash = support.tool("bash")                  # absolute, or raises
    DASH = support.optional_tool("dash")         # None when absent

`tool` is for a path the row needs: a shell run under a child PATH of
stubs alone, a path compared, linked or planted; a missing one is red by
name at the lookup. `optional_tool` is for a lookup whose absence is a
decision the row makes: a skip, or a planted "tool missing".

A test that needs a belt or a canon tree of its own gets the whole one
(#1714) from the conftest fixtures `belt` and `canon`, every tracked file
a link, with only what it stubs replaced (`track` makes a planted tree a
repository, `plant` links any tracked names, `rustc` writes the stand-in
compiler; each typed here):

    belt_dir = belt(tmp / "tree", stubs={"mutants-go.sh": STUB})
    canon(work / ".org-canon")

A belt is planted as the tree it is delivered in: `mise/`, the `belt/`
package beside it (#2177) and the launcher at the top, `__main__.py`
(#2743), so a task that starts the tree, or a script that finds the
package beside its own directory, finds the planted one. `belt` returns the
`mise/` directory, ORG_BELT_DIR; its parent is ORG_CANON_DIR. A stub
named `belt/<module>.py` replaces a module of the planted package.

A hand-kept list of the files a helper reads goes stale the day it
gains an import or starts a sibling. No test links or copies a path
from the belt or the canon itself; `test_support.py` holds them to it.

A row that runs a coverage script gets a stand-in compiler (#1877):

    rustc(stubs)                                  # stubs/rustc
    support.rustc_verbose("nightly-2026-07-20")   # what it prints

Every coverage directory ends in a digest of `rustc -vV`, so the name is
the row's own fact only if the compiler is: the suite's own, or none on
a machine without Rust, would make it the machine's. The stand-in
answers for RUSTUP_TOOLCHAIN, `stable` when unset, as the rustup proxy
selects, so a leg's per-command toolchain reaches it.

A row whose helper asks mise for the task list, or runs a task by name,
gets a stand-in mise (#2191), first on the child's PATH:

    bin_dir = support.mise_stub(tmp / "bin", '[{"name": "audit:x"}]')
    environ = env(PATH=f"{bin_dir}:{os.environ['PATH']}")

`tasks ls --hidden --json`, belt/mise_tasks.py's one query (#2360),
prints the listing as given (and exits `status`);
`run <task>` writes the task's name to `<bin_dir>/ran`, one per line,
and fails a task `red` names.

A row that holds a line to being flushed as it is printed stands a
`Flushed` in for standard output, through the conftest fixture
`flushed` (#1872): no capture tells `print(..., flush=True)` from a
bare `print`, since pytest's captures write through.

    out = flushed()                               # sys.stdout, until teardown
    assert out.at[-1] == out.getvalue()           # all of it flushed
"""

import ast
import io
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, TypeGuard, Unpack, override

from belt import decoded, identity, launcher, selections

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    import pytest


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
        msg = f"support.CANON: {here} is in no git repository: {asked.stderr.strip()}"
        raise RuntimeError(msg)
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

# The one stand-in a row hands a step for a credential: no service is
# ever asked with it, and nothing real is in the tree to leak.
FAKE_CREDENTIAL = "planted-stand-in"

# The exit statuses rows read that are a tool's, named by whose they are.
USAGE = 2  # a usage error's: argparse's, and the belt's shell scripts'
CARGO_FAILED = 101  # cargo's, for a build, check or lint that failed
NOT_FOUND = 127  # the shell's, for a command it could not find
GIT_FATAL = 128  # git's, for a fatal error

# cargo's account of the workspace as belt/cargo_workspace.py asks for
# it: a failed read is refused as `<this> <where> exited <status>`.
METADATA = "cargo metadata --no-deps --format-version 1 --locked"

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


# The calls a command's guard reads the tracked files through (#2706):
# `tracked.tracked`, `tracked.has`, `selections.selected` and
# `identity.is_canon`.
TRACKED_READS = frozenset({"tracked", "has", "selected", "is_canon"})
# The calls a command may make before its guard that start nothing.
BEFORE_GUARD = frozenset({
    *TRACKED_READS,
    "ArgumentParser",
    "add_argument",
    "parse_args",
    "Path",
    "cwd",
})


def python_guard(source: str) -> frozenset[str] | None:
    """Read the pathspecs a command tests before it may skip (#2706).

    A belt task's file is one command, so its guard is the command's:
    in `main`, the first statement `if ...: return skipped(...)`. Its
    pathspecs are the ones `main` hands `tracked`, `has` and `selected`
    up to and including that statement, a selection's as
    belt/selections.py names them, `is_canon`'s the identity's
    declaration (#738), exclusions left out as the shell
    reading leaves them. A reading can only widen: a pathspec computed
    at run time reads as every file, `*`, as does a read with none.

    Returns:
        The pathspecs; None when `main` has no skip, or calls anything
        before it but argument parsing (a statement whose call is
        `parse_args`, whatever it computes for the parser) and those
        reads, which might start a tool before the guard.

    """
    module = ast.parse(source)
    main = next(
        (n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == "main"),
        None,
    )
    if main is None:
        return None
    constants = _constants(module)
    paths: set[str] = set()
    for statement in main.body:
        if _parses(statement):
            continue
        guard = statement.test if _skips(statement) else statement
        for call in (n for n in ast.walk(guard) if isinstance(n, ast.Call)):
            name = _called(call)
            if name not in BEFORE_GUARD:
                return None
            if name in TRACKED_READS:
                paths |= _pathspecs(call, name, constants)
        if guard is not statement:
            return frozenset(paths)
    return None


def _constants(module: ast.Module) -> dict[str, object]:
    """Read a module's top-level names bound to a literal.

    Returns:
        Each name and its value; a name bound to anything else is left out.

    """
    out: dict[str, object] = {}
    for node in module.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            [target] = node.targets
            if isinstance(target, ast.Name):
                try:
                    out[target.id] = ast.literal_eval(node.value)
                except ValueError:
                    continue
    return out


def _called(call: ast.Call) -> str:
    """Name a call by its last word: `tracked.has(...)` is `has`.

    Returns:
        The word, or empty for a call of anything but a name.

    """
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _parses(statement: ast.stmt) -> bool:
    """Say whether a statement parses the arguments: its call is `parse_args`.

    Returns:
        True for `parser.parse_args(...)`, bare or assigned.

    """
    value = statement.value if isinstance(statement, ast.Expr | ast.Assign) else None
    return isinstance(value, ast.Call) and _called(value) == "parse_args"


def _skips(statement: ast.stmt) -> TypeGuard[ast.If]:
    """Say whether a statement is a guard: `if ...: return skipped(...)`.

    Returns:
        True for an `if` whose whole body returns a `skipped` call.

    """
    if not isinstance(statement, ast.If) or len(statement.body) != 1:
        return False
    [body] = statement.body
    return (
        isinstance(body, ast.Return)
        and isinstance(body.value, ast.Call)
        and _called(body.value) == "skipped"
    )


def _pathspecs(call: ast.Call, name: str, constants: dict[str, object]) -> set[str]:
    """Read the pathspecs one tracked-file read names.

    Returns:
        Each literal pathspec, exclusions left out; `*` for a read with
        none, or with one computed at run time.

    """
    if name == "is_canon":
        return {identity.DECLARATION}
    if name == "selected":
        first = call.args[0] if call.args else None
        if isinstance(first, ast.Constant) and first.value in selections.SELECTIONS:
            named = selections.SELECTIONS[first.value]
            return {p for p in named if not p.startswith(":!")}
        return {"*"}
    words: list[object] = []
    for arg in call.args:
        node = arg.value if isinstance(arg, ast.Starred) else arg
        if isinstance(node, ast.Constant):
            value: object = node.value
        elif isinstance(node, ast.Name) and node.id in constants:
            value = constants[node.id]
        elif isinstance(node, ast.Attribute) and node.attr == "VENDOR":
            value = selections.VENDOR
        else:
            return {"*"}
        words += value if isinstance(value, tuple | list) else [value]
    kept = {w for w in words if isinstance(w, str) and not w.startswith(":!")}
    return kept or {"*"}


# What every fixture inherits, by name, and why.
INHERITED: dict[str, str] = {
    # Finding bash, git, jq and the belt's tools at all.
    "PATH": "the commands a script runs",
    # mktemp and every tool that writes scratch.
    "TMPDIR": "where scratch files go",
    # The scripts print and match UTF-8 (em-dashes in their messages);
    # under the C locale bash and grep treat them byte-wise.
    "LANG": "the character set messages are read in",
    "LC_ALL": "the character set messages are read in",
    "LC_CTYPE": "the character set messages are read in",
    # The Rust toolchain's own homes: cargo and rustup find their
    # installed toolchains here, and a fixture HOME would hide them.
    "CARGO_HOME": "where cargo's toolchain lives",
    "RUSTUP_HOME": "where rustup's toolchains live",
    "RUSTUP_TOOLCHAIN": "the toolchain mise selected for this run",
    # The belt's Python, which every script that starts a helper runs it
    # under and refuses to run without (#1543): the canon action exports
    # it in CI, the belt's [env] locally.
    "ORG_PYTHON": "the interpreter a script starts its helpers under",
}

# What a tool needs beyond INHERITED, per tool, each with why. A row
# names the tools its fixture runs; nothing here reaches a row that
# does not.
TOOLS: dict[str, dict[str, str]] = {
    # The PL/pgSQL leg's real database (#2163) runs in a container: the
    # client finds its daemon through these, where they are set.
    "docker": {
        "DOCKER_HOST": "the daemon the client talks to",
        "DOCKER_CONTEXT": "the context that names the daemon",
        "DOCKER_CONFIG": "where the client's configuration lives",
    },
}

IDENTITY_NAME = "hermetic harness"
IDENTITY_EMAIL = "harness@example.invalid"


def not_help(word: str) -> bool:
    """Say whether a drawn argument is no spelling of argparse's `-h`.

    Every belt parser has `-h`, which prints the help and exits 0: a
    property drawing any argument list draws its own help otherwise.
    `-h` leads a bundle of short flags, and `--help` takes any prefix
    of two dashes and an `h`.

    Returns:
        True when argparse reads the word as anything but the help.

    """
    return not (
        word.startswith("-h") or (word.startswith("--h") and "--help".startswith(word))
    )


class MissingToolError(RuntimeError):
    """A tool a test needs is not on the search path (#1684)."""


def optional_tool(name: str, *, path: str | None = None) -> str | None:
    """Find a tool whose absence the row decides on.

    `path` is the search path; without one, the suite's PATH.

    Returns:
        The tool's absolute path, or None when it is not found.

    """
    found = shutil.which(name, path=path)
    return None if found is None else os.path.normpath(Path(found).absolute())


def tool(name: str, *, path: str | None = None) -> str:
    """Find a tool the row needs, or say which one is missing.

    `path` is the search path; without one, the suite's PATH. The path
    is absolute, not resolved: a mise shim is a link that dispatches on
    its own name.

    Returns:
        The tool's absolute path.

    Raises:
        MissingToolError: the tool is not on the search path.

    """
    found = optional_tool(name, path=path)
    if found is None:
        where = "PATH" if path is None else f"the search path {path!r}"
        msg = (
            f"support.tool: {name} is not on {where};"
            " the belt provides it: run mise install"
        )
        raise MissingToolError(msg)
    return found


def git_only(directory: Path) -> str:
    """Make `directory` a PATH that holds git and what the row puts there.

    A row that takes a tool away narrows PATH to one directory; the
    belt still starts "git" by its bare name for the tracked list, so
    the directory holds a link to the suite's git. Made when absent.

    Returns:
        The directory, as a PATH.

    """
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "git").symlink_to(tool("git"))
    return str(directory)


def environment(
    home: Path | str | None = None,
    *,
    tools: Iterable[str] = (),
    **overrides: str,
) -> dict[str, str]:
    """Build a fixture's environment from the allow-list.

    `home` is the fixture's HOME. Without one the fixture keeps the
    suite's HOME, which is where mise, cargo and go keep what they have
    installed; a row that needs a home of its own passes one.

    Returns:
        INHERITED's variables and each named tool's, HOME, a git
        identity, and the overrides applied last; an ORG_BELT_DIR among
        them brings its ORG_CANON_DIR, unless they name one.

    A tool no extension names is a KeyError: an unmeasured tool has
    nothing to borrow.

    """
    names = dict(INHERITED)
    for tool in tools:
        names |= TOOLS[tool]
    out = {name: os.environ[name] for name in names if name in os.environ}
    if home is not None:
        out["HOME"] = str(home)
    elif "HOME" in os.environ:
        out["HOME"] = os.environ["HOME"]
    out |= {
        "GIT_EDITOR": "true",
        "GIT_AUTHOR_NAME": IDENTITY_NAME,
        "GIT_AUTHOR_EMAIL": IDENTITY_EMAIL,
        "GIT_COMMITTER_NAME": IDENTITY_NAME,
        "GIT_COMMITTER_EMAIL": IDENTITY_EMAIL,
    }
    # The package sits beside the belt directory, as the belt's [env]
    # derives it (#2177): the canon's own, unless the row names a belt,
    # which brings its root with it.
    out["ORG_CANON_DIR"] = str(CANON)
    out |= overrides
    belt_dir = overrides.get("ORG_BELT_DIR")
    if belt_dir and "ORG_CANON_DIR" not in overrides:
        out["ORG_CANON_DIR"] = str(Path(belt_dir).parent)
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
            msg = f"{config.name} holds {len(hits)} `{key} = ` lines, not one"
            raise AssertionError(msg)
        if decoded.load_toml(hits[0])[key] != parsed[key]:
            msg = f"the `{key} = ` line of {config.name} is not the whole value"
            raise AssertionError(msg)
        found[key] = hits[0].decode()
    return found


def belt_statement(tree: Path | str, sha: str) -> str:
    """Name what the hooks' `belt` job states for a cache tree (#2190).

    `.config/mise/conf.d/belt-dir.toml`, beside the clone's links: the
    belt's path in `tree`, unless MISE_GLOBAL_CONFIG_FILE names one, and
    the pin's sha. tests/test_belt_link_hook.py asserts the job writes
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
        msg = (
            f"support.tracked: git lists no tracked file under {root}"
            f" for {list(pathspecs) or ['(every file)']}"
        )
        raise RuntimeError(msg)
    return names


def source(path: Path) -> str:
    """Read a source file's text as the canon tracks it (#2696).

    Under mutmut the canon is its copy, and every belt module on disk
    there is mutmut's rewrite; git's index holds the text as written,
    and in the gate the two are the same. A file of the canon, or a
    planted link to one, is read from the canon's index; a file a row
    wrote is read as written.

    Returns:
        The file's text.

    """
    real = path.resolve()
    if not real.is_relative_to(CANON):
        return real.read_text()
    return subprocess.run(
        ["git", "-C", str(CANON), "show", f":{real.relative_to(CANON).as_posix()}"],
        env=environment(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def rustc_verbose(toolchain: str = "stable") -> str:
    """Render what the stand-in `rustc -vV` prints for a toolchain (#1877).

    Returns:
        The text: only its release line names the toolchain.

    """
    return (
        "rustc (hermetic stand-in)\nbinary: rustc\nhost: x86_64-unknown-linux-gnu\n"
        f"release: {toolchain}\nLLVM version: 21.1.2\n"
    )


# The stand-in's script: rustc_verbose's text, for RUSTUP_TOOLCHAIN.
RUSTC_STUB = """#!/bin/sh
t=${RUSTUP_TOOLCHAIN:-stable}
printf 'rustc (hermetic stand-in)\\nbinary: rustc\\nhost: x86_64-unknown-linux-gnu\\n'
printf 'release: %s\\nLLVM version: 21.1.2\\n' "$t"
"""


# The stand-in mise's script: its listing and red tasks beside it.
MISE_STUB = """\
import pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
if args == ["tasks", "ls", "--hidden", "--json"]:
    print((here / "listing").read_text())
    sys.exit(int((here / "status").read_text()))
if args[:1] == ["run"] and len(args) == 2:
    with (here / "ran").open("a") as ran:
        ran.write(args[1] + "\\n")
    sys.exit(args[1] in (here / "red").read_text().split())
sys.exit(f"stand-in mise: no answer for {args}")
"""


def mise_stub(
    dest: Path, listing: str, *, status: int = 0, red: Iterable[str] = ()
) -> Path:
    """Plant a stand-in mise in `dest` (see the module's text).

    Returns:
        `dest`, the directory to put first on a PATH.

    """
    dest.mkdir(parents=True, exist_ok=True)
    mise = dest / "mise"
    mise.write_text(f"#!{sys.executable}\n{MISE_STUB}")
    mise.chmod(0o755)
    (dest / "listing").write_text(listing)
    (dest / "status").write_text(str(status))
    (dest / "red").write_text(" ".join(red))
    return dest


def listing(*names: str) -> str:
    """Render what `mise tasks ls --hidden --json` prints for these tasks.

    Returns:
        The JSON text.

    """
    entries: list[dict[str, str]] = [{"name": n} for n in names]
    return json.dumps(entries)


class Env(Protocol):
    """The `env` fixture: `environment`, the one a started process gets."""

    def __call__(
        self,
        home: Path | str | None = None,
        *,
        tools: Iterable[str] = (),
        **overrides: str,
    ) -> dict[str, str]:
        """Build an environment; see `environment`."""
        ...


class Flushed(io.StringIO):
    """Standard output that keeps what had been written at each flush.

    A line printed with `flush=True` is in the last entry of `at`; the
    same line printed bare is written and never flushed.
    """

    def __init__(self) -> None:
        """Start empty, with no flush seen."""
        super().__init__()
        self.at: list[str] = []

    @override
    def flush(self) -> None:
        """Keep everything written so far, then flush."""
        self.at.append(self.getvalue())
        super().flush()


def answers_none(*_args: object, **_kwargs: object) -> None:
    """Stand in for a call whose answer is None: no tool found, nothing opened."""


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


class Track(Protocol):
    """The `track` fixture: make a tree a repository tracking its files."""

    def __call__(self, tree: Path | str) -> None:
        """Track every file under `tree`."""
        ...


class Rustc(Protocol):
    """The `rustc` fixture: write the stand-in compiler into a directory."""

    def __call__(self, bin_dir: Path) -> Path:
        """Write `bin_dir/rustc`."""
        ...


class Plant(Protocol):
    """The `plant` fixture: link tracked names into a tree, then the stubs."""

    def __call__(self, dest: Path, names: list[str], stubs: Mapping[str, str]) -> Path:
        """Plant `names` and `stubs` at `dest`."""
        ...


# A planted repository for `audit:mutants`' Python leg (#2177): a
# package, its tests and mutmut's own section. Both suites plant it:
# the unit rows run the leg with mutmut stood in, the repository rows
# with the real one (#2706).
MUTMUT_SETUP = (
    "[mutmut]\nsource_paths = pkg/\npytest_add_cli_args_test_selection = tests/\n"
)
CALC = '''"""A fixture module."""


def add(a: int, b: int) -> int:
    """Add."""
    return a + b


def untested(a: int) -> int:
    """Nothing calls this in process."""
    return a * 2


def weak(a: int) -> bool:
    """Called, and its answer never checked."""
    return a > 0
'''
CALC_TESTS = """from pkg import calc


def test_add() -> None:
    assert calc.add(2, 3) == 5


def test_weak() -> None:
    calc.weak(5)
"""
ADD = '''"""Addition."""


def add(a: int, b: int) -> int:
    """Add."""
    return a + b
'''
SUB = '''"""Subtraction."""


def sub(a: int, b: int) -> int:
    """Subtract, and one more."""
    return a - b - 1
'''
SHARED_TESTS = """from pkg import add, sub


def test_add() -> None:
    assert add.add(2, 3) == 5


def test_sub() -> None:
    assert sub.sub(3, 2) == 0
"""
# The ledger's verifier's shape (#2405): a docstring `__init__.py`, a
# function-free `__main__.py` and one module with a function, so the
# modules pkg, pkg.__main__ and pkg.chain hold mutants in pkg.chain only.
MAIN = '''"""Run the package: statements, no function."""

import sys

from pkg import chain

sys.exit(chain.total(1, 2) - 3)
'''
CHAIN = '''"""A chain."""


def total(a: int, b: int) -> int:
    """Add."""
    return a + b
'''
CHAIN_TESTS = """from pkg import chain


def test_total() -> None:
    assert chain.total(2, 3) == 5
"""


class Planting(TypedDict, total=False):
    """What a row plants beside its module, each with its default."""

    setup: str
    package: str


def package_tree(
    root: Path,
    module: str,
    source: str,
    tests: str,
    *,
    track: Track,
    **options: Unpack[Planting],
) -> Path:
    """Plant a repository: a package, its tests and its mutmut section.

    Returns:
        The repository's root.

    """
    setup = options.get("setup", MUTMUT_SETUP)
    package = root / options.get("package", "pkg")
    package.mkdir(parents=True)
    (root / "tests").mkdir()
    (package / "__init__.py").write_text('"""A package."""\n')
    (package / f"{module}.py").write_text(source)
    (root / "tests" / f"test_{module}.py").write_text(tests)
    if setup:
        (root / "setup.cfg").write_text(setup)
    track(root)
    return root


def chain_tree(root: Path, tests: str, track: Track) -> Path:
    """Plant the verifier's shape, with these tests.

    Returns:
        The repository's root.

    """
    package_tree(root, "chain", CHAIN, tests, track=track)
    (root / "pkg" / "__main__.py").write_text(MAIN)
    track(root)
    return root


class Enter(Protocol):
    """Step into a planted repository, as one shard of the matrix if named."""

    def __call__(self, root: Path, shard: str = "") -> None:
        """Step in; a shard is MUTANTS_SHARD, its counts beside the root."""


def mutants_leg(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> Enter:
    """Name the task audit:mutants, and step into a planted repository.

    Given a shard, the leg runs as repo-mutants.yml's matrix runs it:
    MUTANTS_SHARD names it, and MUTANTS_SUMMARY_DIR is `summary`
    beside the root.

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
