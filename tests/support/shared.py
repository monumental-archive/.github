"""The utilities both suites share (#1508, #1514, #1684, #2177, #2706).

The rule that holds every test, its process environment cleared and its
directory held, is tests/conftest.py's hooks. What is here is what a
test of either suite asks for and needs no canon tree for: the
environment a process it starts is given, the tools it runs, the
stand-ins it plants, and their protocols. What reads the canon as a
tree (its directories, its tracked files, its task files, a planted
belt or canon, a command's guard) is tests/repo/support.py's, the
repository suite's alone, so a unit row cannot reach it.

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
a shell body, a tool. It names no tree to start the belt as: a unit
row that needs ORG_CANON_DIR in its own process sets it with
`monkeypatch.setenv`, and the repository suite's `env` adds it.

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

A row that runs a coverage script gets a stand-in compiler (#1877):

    rustc(stubs)                                  # stubs/rustc
    support.rustc_verbose("nightly-2026-07-20")   # what it prints
    support.stand_in_digest("nightly-2026-07-20") # its directory digest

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

import io
import json
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack, override

from belt import gate_cache_key

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    import pytest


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
        raise MissingToolError(
            f"support.tool: {name} is not on {where};"
            " the belt provides it: run mise install"
        )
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
        identity, and the overrides applied last.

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
    out |= overrides
    return out


def rustc_verbose(toolchain: str = "stable") -> str:
    """Render what the stand-in `rustc -vV` prints for a toolchain (#1877).

    Returns:
        The text: only its release line names the toolchain.

    """
    return (
        "rustc (hermetic stand-in)\nbinary: rustc\nhost: x86_64-unknown-linux-gnu\n"
        f"release: {toolchain}\nLLVM version: 21.1.2\n"
    )


def stand_in_digest(toolchain: str = "stable") -> str:
    """Name the stand-in `rustc` under a toolchain, as a directory does (#1877).

    Returns:
        The directory digest of what the stand-in prints when
        RUSTUP_TOOLCHAIN is `toolchain`.

    """
    return gate_cache_key.directory_digest(rustc_verbose(toolchain))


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
