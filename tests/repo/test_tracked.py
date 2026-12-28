"""The belt's linters read the tracked-file list, and nothing else (#1986).

Two defects came from building the list by hand, one way per task, and
both are planted here:

- `lint:typos` walked the directory, so an untracked file (a local
  `cargo mutants` run's `mutants.out/log.txt`) reddened the gate;
- a newline-split, C-quoted list broke on a tracked name holding a space
  (`a b.md` became `a` and `b.md`) or a non-ASCII letter (git quoted
  `é.md` as its octal escapes), and the linter blamed a missing file.

Each row plants one repository, runs a task's file as mise does (the
`task_run` fixture), and asserts its message, not only its status
(#650). The misspellings are assembled at runtime: written out here,
they would red this repository's own `lint:typos`. The producer,
`belt/tracked.py`, is tests/unit/test_tracked.py's.
"""

import subprocess
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support
    from tests.support import standins

# The three tracked names, and the untracked tool output beside them.
SPACED = "a b.md"
ACCENTED = "é.md"
PLAIN = "plain.md"
NAMES = (SPACED, ACCENTED, PLAIN)
UNTRACKED = "mutants.out/log.txt"

# A misspelling typos knows, and what it asks for.
TYPO = "t" + "eh"
TYPO_MESSAGE = f"`{TYPO}` should be `the`"

CLEAN_MARKDOWN = "# Title\n\nSome text.\n"

# A git that fails every call, as git does outside a repository.
FAILING_GIT = "#!/bin/sh\necho 'git: planted failure' >&2\nexit 128\n"
FAILING_STUBS = {"git": FAILING_GIT}
# A cargo that answers locate-project with the tree's root manifest.
LOCATING_CARGO = (
    '#!/bin/sh\n[ "$1" = locate-project ] && echo "${PWD}/Cargo.toml"\nexit 0\n'
)


def plant(
    tree: Path, files: dict[str, str], untracked: dict[str, str], *, env: support.Env
) -> None:
    """Make `tree` a repository tracking `files`, with `untracked` beside them."""
    environ = env(tree.parent / "home")
    for name, text in {**files, **untracked}.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
    subprocess.run(["git", "add", "--", *files], cwd=tree, env=environ, check=True)


class Tasking(TypedDict, total=False):
    """What a row plants beside its files, each with its default."""

    untracked: dict[str, str] | None
    stubs: dict[str, str] | None


class TaskIn(Protocol):
    """The `run_task` fixture: one task's body in the row's planted repository."""

    def __call__(
        self, task: str, files: dict[str, str], **options: Unpack[Tasking]
    ) -> subprocess.CompletedProcess[str]:
        """Plant `files` and run the task's body on them."""
        ...


@pytest.fixture
def run_task(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> TaskIn:
    """Give a row its runner: a repository planted, one task's body run in it.

    `stubs` are commands first on PATH, name to script text: with
    `FAILING_STUBS`, the body meets a `git` that says so on stderr and
    exits 128, as git does outside a repository.

    Returns:
        The runner: the finished run, both streams captured.

    """

    def run(
        task: str, files: dict[str, str], **options: Unpack[Tasking]
    ) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "repo"
        tree.mkdir()
        plant(tree, files, options.get("untracked") or {}, env=env)
        environ = env(tmp_path / "home")
        commands = options.get("stubs")
        if commands:
            where = tmp_path / "stubs"
            for name, text in commands.items():
                store.toolchain(where / name, text)
            environ["PATH"] = f"{where}:{environ.get('PATH', '')}"
        as_mise = task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


# lint:typos reads the tracked list, never the directory.
def test_a_misspelling_in_untracked_tool_output_is_not_read(run_task: TaskIn) -> None:
    """mutants.out/log.txt is untracked: green, and typos never names it."""
    done = run_task(
        "lint:typos",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
        untracked={UNTRACKED: f"rustc: {TYPO} value\n"},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "mutants.out" not in done.stdout + done.stderr
    assert TYPO_MESSAGE not in done.stdout


def test_a_misspelling_in_a_spaced_name_is_red_by_name(run_task: TaskIn) -> None:
    """`a b.md` is one file to typos, named whole in the finding."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[SPACED] = f"# Title\n\nSome {TYPO} text.\n"
    done = run_task("lint:typos", files)
    assert done.returncode != 0
    assert TYPO_MESSAGE in done.stdout
    assert f"╭▸ {SPACED}:3:6" in done.stdout


def test_a_misspelt_file_name_is_red(run_task: TaskIn) -> None:
    """A named file's NAME is still checked."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[f"{TYPO}.md"] = CLEAN_MARKDOWN
    done = run_task("lint:typos", files)
    assert done.returncode != 0
    assert TYPO_MESSAGE in done.stdout
    assert f"{TYPO}.md" in done.stdout


# lint:markdown hands rumdl one argument per tracked name.
def test_spaced_and_accented_names_pass_clean(run_task: TaskIn) -> None:
    """Red at 1c4fbe22 with `File not found: a`; green now."""
    done = run_task(
        "lint:markdown",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Success: No issues found in 3 files" in done.stdout


def test_a_violation_in_the_accented_name_is_red_by_name(run_task: TaskIn) -> None:
    """The finding names `é.md` as written, never git's octal escapes."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[ACCENTED] = "# Title\n\nSome text. \n"
    done = run_task("lint:markdown", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{ACCENTED}:3:11: [MD009] Trailing space found" in done.stdout
    assert (
        "lint:markdown: findings above — run fix:markdown for the fixable"
        " ones; the rest by hand"
    ) in done.stderr


# A listing that fails is red, never "no files, skipped".
def test_a_listing_task_fails_when_git_fails(run_task: TaskIn) -> None:
    """lint:markdown, with git exiting 128: nonzero, git's words, no skip."""
    done = run_task(
        "lint:markdown",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
        stubs=FAILING_STUBS,
    )
    assert done.returncode != 0
    assert "git: planted failure" in done.stderr
    assert "skipped" not in done.stdout + done.stderr


# lint:shell: shfmt --find and shellcheck over spaced and accented names.
CLEAN = '#!/usr/bin/env bash\necho "ok"\n'
SCRIPTS = ("a b.sh", "é.sh")


def test_spaced_and_accented_scripts_pass_clean(run_task: TaskIn) -> None:
    """Both found, both linted, the count says two."""
    done = run_task("lint:shell", dict.fromkeys(SCRIPTS, CLEAN))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "lint:shell: 2 script(s) formatted and linted" in done.stdout


def test_a_finding_in_the_accented_script_is_red_by_name(run_task: TaskIn) -> None:
    """An unbraced variable: shellcheck names `é.sh`."""
    files = dict.fromkeys(SCRIPTS, CLEAN)
    files["é.sh"] = '#!/usr/bin/env bash\nx=1\necho "$x"\n'
    done = run_task("lint:shell", files)
    assert done.returncode != 0
    assert "In é.sh line 3:" in done.stdout
    assert "SC2250" in done.stdout


# A mise task file is a shell file (#2189): `shfmt --find` names it by
# its shebang, so lint:shell holds it at the org's shellcheckrc.
def test_a_task_file_is_linted_as_shell(run_task: TaskIn) -> None:
    """An unquoted `$x` planted in mise/tasks/: SC2086, by the file's name."""
    files = {
        "mise/tasks/lint/probe": (
            '#!/usr/bin/env bash\nset -euo pipefail\nx="a b"\necho $x\n'
        )
    }
    done = run_task("lint:shell", files)
    assert done.returncode != 0
    assert "In mise/tasks/lint/probe line 4:" in done.stdout
    assert "SC2086" in done.stdout


# lint:python hands ruff one argument per tracked name.
PYTHON_CLEAN = '"""A module."""\n'
MODULES = ("a b.py", "é.py")


def test_spaced_and_accented_modules_pass_clean(run_task: TaskIn) -> None:
    """Both checked and formatted; ruff finds neither missing."""
    done = run_task("lint:python", dict.fromkeys(MODULES, PYTHON_CLEAN))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 files already formatted" in done.stdout


def test_a_finding_in_the_spaced_module_is_red_by_name(run_task: TaskIn) -> None:
    """An unused import (F401): ruff names `a b.py` whole."""
    files = dict.fromkeys(MODULES, PYTHON_CLEAN)
    files["a b.py"] = '"""A module."""\n\nimport os\n'
    done = run_task("lint:python", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "unused-import: [*] `os` imported but unused\n --> a b.py:3:8" in done.stdout
    assert (
        "lint:python: findings above — run fix:python for ruff's safe"
        " fixes; the rest by hand"
    ) in done.stderr


def test_deny_finds_no_deny_toml_where_it_is_untracked(run_task: TaskIn) -> None:
    """Cargo.lock tracked, deny.toml beside it untracked: refused."""
    done = run_task(
        "lint:deny",
        {"Cargo.toml": "[workspace]\n", "Cargo.lock": "version = 4\n"},
        untracked={"deny.toml": "[graph]\n"},
        # cargo names the root workspace, and does nothing else.
        stubs={"cargo": LOCATING_CARGO},
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "lint:deny: Cargo.lock present but no deny.toml" in done.stderr
