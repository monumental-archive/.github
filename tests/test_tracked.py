"""Rows for the one producer of the tracked-file list (#1986).

`mise/tracked.sh` (`org_tracked`) and `belt/tracked.py` (`tracked`) list
exactly the files git tracks, NUL-separated and unquoted, and the belt's
linters read that list and nothing else. Two defects came from building
the list by hand, one way per task, and both are planted here:

- `lint:typos` walked the directory, so an untracked file (a local
  `cargo mutants` run's `mutants.out/log.txt`) reddened the gate;
- a newline-split, C-quoted list broke on a tracked name holding a space
  (`a b.md` became `a` and `b.md`) or a non-ASCII letter (git quoted
  `é.md` as its octal escapes), and the linter blamed a missing file.

Each row plants one repository, runs the task's file as mise does
(the `task_run` fixture), and asserts its message, not only its status
(#650). The misspellings are assembled at runtime: written out here,
they would red this repository's own `lint:typos`.
"""

import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TypedDict, Unpack

import pytest

from belt import tracked
from belt.testing.typed_pytest import fixture
from tests import support

BELT = support.MISE
# The machine's own bash as well (#1986): on a Mac it is 3.2, which has
# no `declare -n` and no `printf -v` into an array element, and the
# helper fills its array by name.
SYSTEM_BASH = support.optional_tool("bash", path="/bin")
SHELLS = (
    ("bash",)
    if SYSTEM_BASH in {None, support.optional_tool("bash")}
    else ("bash", str(SYSTEM_BASH))
)

# The three tracked names, and the untracked tool output beside them.
SPACED = "a b.md"
ACCENTED = "é.md"
PLAIN = "plain.md"
NAMES = (SPACED, ACCENTED, PLAIN)
WANT: list[str] = sorted(NAMES)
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


def read_into(
    shell: str, cwd: Path, pathspecs: str, tmpdir: Path, *, env: support.Env
) -> subprocess.CompletedProcess[bytes]:
    """Run `org_tracked_read` in `cwd` and print what it filled, NUL-separated.

    `shell` is the bash it runs under; `tmpdir` is the run's TMPDIR, so
    a row can see the file it leaves.

    Returns:
        The finished run.

    """
    script = (
        f"listed=() && org_tracked_read listed {pathspecs}\n"
        '[[ -z ${listed[0]+set} ]] || printf "%s\\0" "${listed[@]}"\n'
    )
    return subprocess.run(
        [shell, "--norc", "-euo", "pipefail", "-c", script],
        cwd=cwd,
        env=env(cwd.parent / "home", TMPDIR=str(tmpdir))
        | {"BASH_ENV": str(BELT / "findings.sh")},
        capture_output=True,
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
    shell: str
    stubs: dict[str, str] | None


def run_task(
    task: str,
    files: dict[str, str],
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **options: Unpack[Tasking],
) -> subprocess.CompletedProcess[str]:
    """Plant a repository and run one task's body in it.

    `stubs` are commands first on PATH, name to script text: with
    `FAILING_STUBS`, the body meets a `git` that says so on stderr and
    exits 128, as git does outside a repository.
    `shell` replaces the belt's bash, with mise's flags kept.

    Returns:
        The finished run, both streams captured.

    """
    untracked = options.get("untracked")
    shell = options.get("shell", "bash")
    stubs = options.get("stubs")
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "repo"
        tree.mkdir()
        plant(tree, files, untracked or {}, env=env)
        environ = env(Path(tmp) / "home", ORG_BELT_DIR=str(BELT))
        commands = dict(stubs or {})
        if commands:
            where = Path(tmp) / "stubs"
            where.mkdir()
            for name, text in commands.items():
                (where / name).write_text(text)
                (where / name).chmod(0o755)
            environ["PATH"] = f"{where}:{environ.get('PATH', '')}"
        as_mise = task_run(task)
        return subprocess.run(
            [shell, *as_mise.argv[1:]],
            cwd=tree,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )


class Producers:
    """org_tracked and tracked.tracked list exactly what git tracks."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def planted(self) -> Path:
        """Plant the three names and the untracked log in a fresh tree.

        Returns:
            The tree.

        """
        scratch = tempfile.mkdtemp(dir=self.tmp)
        tree = Path(scratch) / "repo"
        tree.mkdir()
        plant(tree, dict.fromkeys(NAMES, "x\n"), {UNTRACKED: "x\n"}, env=self.make_env)
        return tree


@fixture
def producers(tmp_path: Path, env: support.Env) -> Producers:
    """Give each row its own Producers.

    Returns:
        The row's Producers.

    """
    return Producers(tmp_path, env=env)


def test_org_tracked_prints_the_three_names_unquoted(
    producers: Producers, env: support.Env
) -> None:
    """NUL-separated, a space and a non-ASCII letter kept as on disk."""
    tree = producers.planted()
    done = subprocess.run(
        ["bash", "--norc", "-euo", "pipefail", "-c", "org_tracked"],
        cwd=tree,
        env=env(tree.parent / "home") | {"BASH_ENV": str(BELT / "findings.sh")},
        capture_output=True,
    )
    assert (done.returncode, done.stderr) == (0, b"")
    listed = [n.decode() for n in done.stdout.split(b"\0") if n]
    got: list[str] = sorted(listed)
    assert got == WANT
    assert UNTRACKED not in listed


@pytest.mark.parametrize("shell", SHELLS)
def test_org_tracked_read_fills_the_array_with_the_three_names(
    producers: Producers, shell: str, env: support.Env
) -> None:
    """One element per name, unquoted; no empty last element; no file left."""
    tree = producers.planted()
    with tempfile.TemporaryDirectory() as tmp:
        done = read_into(shell, tree, "", Path(tmp), env=env)
        left: list[Path] = list(Path(tmp).iterdir())
    assert (done.returncode, done.stderr) == (0, b"")
    got: list[str] = sorted(n.decode() for n in done.stdout.split(b"\0")[:-1])
    assert got == WANT
    assert list[Path]() == left


@pytest.mark.parametrize("shell", SHELLS)
def test_org_tracked_read_of_nothing_is_an_empty_array(
    producers: Producers, shell: str, env: support.Env
) -> None:
    """A pathspec matching nothing: exit 0 and no element at all."""
    tree = producers.planted()
    with tempfile.TemporaryDirectory() as tmp:
        done = read_into(shell, tree, "'*.zz'", Path(tmp), env=env)
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")


@pytest.mark.usefixtures("producers")
@pytest.mark.parametrize("shell", SHELLS)
def test_org_tracked_read_fails_when_git_fails_and_leaves_no_file(
    shell: str, env: support.Env
) -> None:
    """Outside a repository: git's error, exit 1 under errexit, no file."""
    with tempfile.TemporaryDirectory() as tmp:
        outside = Path(tmp) / "plain"
        outside.mkdir()
        scratch = Path(tmp) / "tmp"
        scratch.mkdir()
        done = read_into(shell, outside, "", scratch, env=env)
        left: list[Path] = list(scratch.iterdir())
    assert done.returncode == 1
    assert done.stdout == b""
    assert b"fatal: not a git repository" in done.stderr
    assert list[Path]() == left


def nul_read(
    shell: str, command: str, tmpdir: Path, *, env: support.Env
) -> subprocess.CompletedProcess[bytes]:
    """Run `org_nul_read` over `command` and print what it filled, NUL-separated.

    `tmpdir` is the run's TMPDIR, so a row can see the file it leaves;
    the run's home sits beside it.

    Returns:
        The finished run.

    """
    script = (
        f"got=() && org_nul_read got {command}\n"
        '[[ -z ${got[0]+set} ]] || printf "%s\\0" "${got[@]}"\n'
    )
    return subprocess.run(
        [shell, "--norc", "-euo", "pipefail", "-c", script],
        cwd=tmpdir.parent,
        env=env(tmpdir.parent / "home", TMPDIR=str(tmpdir))
        | {"BASH_ENV": str(BELT / "findings.sh")},
        capture_output=True,
    )


@pytest.mark.parametrize("shell", SHELLS)
def test_org_nul_read_fills_the_array_from_any_command(
    shell: str, env: support.Env
) -> None:
    """A newline and a space inside an entry stay one element; no file left."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "tmp"
        scratch.mkdir()
        done = nul_read(shell, "printf 'a\\nb\\0c d\\0'", scratch, env=env)
        left: list[Path] = list(scratch.iterdir())
    assert (done.returncode, done.stderr) == (0, b"")
    assert done.stdout == b"a\nb\0c d\0"
    assert list[Path]() == left


@pytest.mark.parametrize("shell", SHELLS)
def test_org_nul_read_of_no_output_is_an_empty_array(
    shell: str, env: support.Env
) -> None:
    """A command that prints nothing: exit 0 and no element at all."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "tmp"
        scratch.mkdir()
        done = nul_read(shell, "true", scratch, env=env)
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")


@pytest.mark.parametrize("shell", SHELLS)
def test_org_nul_read_fails_when_its_command_fails_and_leaves_no_file(
    shell: str, env: support.Env
) -> None:
    """A failed command: its status ends the run under errexit, no file left."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "tmp"
        scratch.mkdir()
        done = nul_read(shell, "sh -c 'printf \"x\\\\0\"; exit 3'", scratch, env=env)
        left: list[Path] = list(scratch.iterdir())
    assert (done.returncode, done.stdout, done.stderr) == (1, b"", b"")
    assert list[Path]() == left


def test_tracked_lists_the_three_names_from_a_root(producers: Producers) -> None:
    """The Python producer, the same list, the untracked log absent."""
    tree = producers.planted()
    got: list[str] = sorted(tracked.tracked(root=tree))
    assert got == WANT


def test_tracked_lists_the_working_directory_by_pathspec(
    producers: Producers, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No root: the working directory's tree; a pathspec narrows it.

    The call inherits the environment, so it gets the fixture's: the
    suite runs under belt/git_decoy.py (#1463), which sets GIT_DIR
    and GIT_INDEX_FILE at an empty decoy repository, and an
    inheriting call would list the decoy's index. Production carries
    those two only in a git hook (pre-commit runs lint:typos,
    pre-push runs ci), where they name the repository the task runs
    in, so the list is that repository's own.
    """
    tree = producers.planted()
    # Built before the old environment is cleared: it reads from it.
    planted = env(tree.parent / "home")
    monkeypatch.chdir(tree)
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    narrowed: list[str] = tracked.tracked("é*")
    every: list[str] = sorted(tracked.tracked())
    assert list[str]([ACCENTED]) == narrowed
    assert every == WANT


def test_stdin_paths_reads_a_nul_separated_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name with a space or a newline is one path; empties dropped."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{SPACED}\0\0a\nb.md\0{ACCENTED}\0"))
    want: list[str] = [SPACED, "a\nb.md", ACCENTED]
    assert want == tracked.stdin_paths()


def test_stdin_paths_decodes_the_descriptor_s_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A piped name that is not UTF-8 is the name os.fsdecode makes."""
    given = tmp_path / "stdin"
    given.write_bytes(ACCENTED.encode() + b"\0\xff.md\0")
    with given.open("rb") as raw, io.TextIOWrapper(raw) as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        got = tracked.stdin_paths()
    want: list[str] = [ACCENTED, "\udcff.md"]
    assert want == got


def test_a_root_outranks_the_git_variables_inherited(
    producers: Producers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GIT_DIR and GIT_INDEX_FILE at another repository: the root's answer.

    git exports both to a hook in a linked worktree (#857), and `-C`
    does not outrank them, so a root's call drops every `GIT_*`.
    """
    tree = producers.planted()
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere.git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "elsewhere.index"))
    listed: list[str] = sorted(tracked.tracked(root=tree))
    answered = (tracked.has(SPACED, root=tree), tracked.has(UNTRACKED, root=tree))
    assert (listed, answered) == (WANT, (True, False))


@pytest.mark.usefixtures("producers")
def test_split_decodes_each_entry_as_a_file_name() -> None:
    """Bytes that are not UTF-8 survive as the name os.fsdecode makes."""
    want: list[str] = [SPACED, ACCENTED, "\udcff"]
    assert want == tracked.split(
        SPACED.encode() + b"\0" + ACCENTED.encode() + b"\0\xff\0"
    )


# lint:typos reads the tracked list, never the directory.
def test_a_misspelling_in_untracked_tool_output_is_not_read(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """mutants.out/log.txt is untracked: green, and typos never names it."""
    done = run_task(
        "lint:typos",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
        untracked={UNTRACKED: f"rustc: {TYPO} value\n"},
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "mutants.out" not in done.stdout + done.stderr
    assert TYPO_MESSAGE not in done.stdout


def test_a_misspelling_in_a_spaced_name_is_red_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """`a b.md` is one file to typos, named whole in the finding."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[SPACED] = f"# Title\n\nSome {TYPO} text.\n"
    done = run_task("lint:typos", files, env=env, task_run=task_run)
    assert done.returncode != 0
    assert TYPO_MESSAGE in done.stdout
    assert f"╭▸ {SPACED}:3:6" in done.stdout


def test_a_misspelt_file_name_is_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A named file's NAME is still checked."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[f"{TYPO}.md"] = CLEAN_MARKDOWN
    done = run_task("lint:typos", files, env=env, task_run=task_run)
    assert done.returncode != 0
    assert TYPO_MESSAGE in done.stdout
    assert f"{TYPO}.md" in done.stdout


# lint:markdown hands rumdl one argument per tracked name.
@pytest.mark.belt_child
@pytest.mark.parametrize("shell", SHELLS)
def test_spaced_and_accented_names_pass_clean(
    shell: str, env: support.Env, task_run: support.TaskRunner
) -> None:
    """Red at 1c4fbe22 with `File not found: a`; green now, both shells."""
    done = run_task(
        "lint:markdown",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
        shell=shell,
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Success: No issues found in 3 files" in done.stdout


@pytest.mark.belt_child
def test_a_violation_in_the_accented_name_is_red_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The finding names `é.md` as written, never git's octal escapes."""
    files = dict.fromkeys(NAMES, CLEAN_MARKDOWN)
    files[ACCENTED] = "# Title\n\nSome text. \n"
    done = run_task("lint:markdown", files, env=env, task_run=task_run)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{ACCENTED}:3:11: [MD009] Trailing space found" in done.stdout
    assert (
        "lint:markdown: findings above — run fix:markdown for the fixable"
        " ones; the rest by hand"
    ) in done.stderr


def test_a_failed_listing_raises_the_one_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository: git's status and its own words, in the one error."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the tracked files \(exit 128\):"
            r" fatal: not a git repository"
        ),
    ):
        tracked.tracked()


def test_a_failed_listing_carries_gits_words_stripped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git that fails: the message ends at its words, the newline gone."""
    stub = tmp_path / "git"
    stub.write_text(FAILING_GIT)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the tracked files \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.tracked(root=tmp_path)


# A listing that fails is red, never "no files, skipped".
@pytest.mark.belt_child
@pytest.mark.parametrize("shell", SHELLS)
def test_a_listing_task_fails_when_git_fails(
    shell: str, env: support.Env, task_run: support.TaskRunner
) -> None:
    """lint:markdown, with git exiting 128: nonzero, git's words, no skip."""
    done = run_task(
        "lint:markdown",
        dict.fromkeys(NAMES, CLEAN_MARKDOWN),
        stubs=FAILING_STUBS,
        shell=shell,
        env=env,
        task_run=task_run,
    )
    assert done.returncode != 0
    assert "git: planted failure" in done.stderr
    assert "skipped" not in done.stdout + done.stderr


# lint:shell: shfmt --find and shellcheck over spaced and accented names.
CLEAN = '#!/usr/bin/env bash\necho "ok"\n'
SCRIPTS = ("a b.sh", "é.sh")


@pytest.mark.belt_child
def test_spaced_and_accented_scripts_pass_clean(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Both found, both linted, the count says two."""
    done = run_task(
        "lint:shell", dict.fromkeys(SCRIPTS, CLEAN), env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "lint:shell: 2 script(s) formatted and linted" in done.stdout


@pytest.mark.belt_child
def test_a_finding_in_the_accented_script_is_red_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """An unbraced variable: shellcheck names `é.sh`."""
    files = dict.fromkeys(SCRIPTS, CLEAN)
    files["é.sh"] = '#!/usr/bin/env bash\nx=1\necho "$x"\n'
    done = run_task("lint:shell", files, env=env, task_run=task_run)
    assert done.returncode != 0
    assert "In é.sh line 3:" in done.stdout
    assert "SC2250" in done.stdout


# A mise task file is a shell file (#2189): `shfmt --find` names it by
# its shebang, so lint:shell holds it at the org's shellcheckrc.
@pytest.mark.belt_child
def test_a_task_file_is_linted_as_shell(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """An unquoted `$x` planted in mise/tasks/: SC2086, by the file's name."""
    files = {
        "mise/tasks/lint/probe": (
            '#!/usr/bin/env bash\nset -euo pipefail\nx="a b"\necho $x\n'
        )
    }
    done = run_task("lint:shell", files, env=env, task_run=task_run)
    assert done.returncode != 0
    assert "In mise/tasks/lint/probe line 4:" in done.stdout
    assert "SC2086" in done.stdout


# lint:python hands ruff one argument per tracked name.
PYTHON_CLEAN = '"""A module."""\n'
MODULES = ("a b.py", "é.py")


@pytest.mark.belt_child
def test_spaced_and_accented_modules_pass_clean(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Both checked and formatted; ruff finds neither missing."""
    done = run_task(
        "lint:python", dict.fromkeys(MODULES, PYTHON_CLEAN), env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 files already formatted" in done.stdout


@pytest.mark.belt_child
def test_a_finding_in_the_spaced_module_is_red_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """An unused import (F401): ruff names `a b.py` whole."""
    files = dict.fromkeys(MODULES, PYTHON_CLEAN)
    files["a b.py"] = '"""A module."""\n\nimport os\n'
    done = run_task("lint:python", files, env=env, task_run=task_run)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "unused-import: [*] `os` imported but unused\n --> a b.py:3:8" in done.stdout
    assert (
        "lint:python: findings above — run fix:python for ruff's safe"
        " fixes; the rest by hand"
    ) in done.stderr


def has_status(
    tree: Path, path: str, *, failing_git: bool = False, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run `org_tracked_has <path>; echo "status $?"` in `tree`.

    Returns:
        The finished run, both streams captured.

    """
    environ = env(tree.parent / "home") | {
        "BASH_ENV": str(BELT / "findings.sh"),
        "MISE_TASK_NAME": "fix:test",
    }
    if failing_git:
        stubs = tree.parent / "stubs"
        stubs.mkdir(exist_ok=True)
        (stubs / "git").write_text(FAILING_GIT)
        (stubs / "git").chmod(0o755)
        environ["PATH"] = f"{stubs}:{environ.get('PATH', '')}"
    script = f'org_tracked_has {path} && s=0 || s=$?\necho "status ${{s}}"\n'
    return subprocess.run(
        ["bash", "--norc", "-euo", "pipefail", "-c", script],
        cwd=tree,
        env=environ,
        capture_output=True,
        text=True,
    )


class Has:
    """org_tracked_has and tracked.has answer from the index (#2013)."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def planted(self) -> Path:
        """Track `kept` and `gone`, delete `gone`, leave `loose` untracked.

        Returns:
            The tree.

        """
        scratch = tempfile.mkdtemp(dir=self.tmp)
        tree = Path(scratch) / "repo"
        tree.mkdir()
        plant(tree, {"kept": "x\n", "gone": "x\n"}, {"loose": "x\n"}, env=self.make_env)
        (tree / "gone").unlink()
        return tree


@fixture
def has_state(tmp_path: Path, env: support.Env) -> Has:
    """Give each row its own Has.

    Returns:
        The row's Has.

    """
    return Has(tmp_path, env=env)


@pytest.mark.parametrize(("path", "want"), [("kept", 0), ("loose", 1), ("gone", 0)])
def test_the_shell_answers_from_the_index(
    has_state: Has, path: str, want: int, env: support.Env
) -> None:
    """Tracked 0, untracked on disk 1, tracked and deleted 0."""
    tree = has_state.planted()
    done = has_status(tree, path, env=env)
    assert (f"status {want}\n", "") == (done.stdout, done.stderr)


def test_python_answers_from_the_index(has_state: Has) -> None:
    """True, False, True: the same three."""
    tree = has_state.planted()
    got: list[bool] = [tracked.has(p, root=tree) for p in ("kept", "loose", "gone")]
    want: list[bool] = [True, False, True]
    assert want == got


def test_the_shell_ends_on_a_git_that_cannot_answer(
    has_state: Has, env: support.Env
) -> None:
    """Exit 128: the finding, the shell gone, no status line."""
    tree = has_state.planted()
    done = has_status(tree, "kept", failing_git=True, env=env)
    assert done.returncode == 1
    assert not done.stdout
    assert (
        done.stderr
        == "fix:test: git could not say whether kept is tracked (exit 128)\n"
    )


def test_python_raises_on_a_git_that_cannot_answer(
    has_state: Has, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 128 is never False."""
    tree = has_state.planted()
    stub = tree.parent / "git"
    stub.write_text(FAILING_GIT)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether kept is tracked \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.has("kept", root=tree)


@pytest.mark.usefixtures("has_state")
def test_a_task_whose_git_fails_is_red_not_skipped(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """lint:fuzz-build, git exiting 128: the finding, nonzero, no skip."""
    done = run_task(
        "lint:fuzz-build",
        {"fuzz/Cargo.toml": "[package]\n"},
        stubs=FAILING_STUBS,
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 1
    assert (
        "lint:fuzz-build: git could not say whether fuzz/Cargo.toml is"
        " tracked (exit 128)"
    ) in done.stderr
    assert "skipped" not in done.stdout + done.stderr


# A file on disk that git does not track turns nothing on (#2013).
def test_fuzz_build_skips_an_untracked_fuzz_crate(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Red at 50c77201: "fuzz/Cargo.lock is not committed"."""
    done = run_task(
        "lint:fuzz-build",
        {PLAIN: "x\n"},
        untracked={"fuzz/Cargo.toml": "[package]\n"},
        env=env,
        task_run=task_run,
    )
    assert (done.returncode, done.stdout) == (
        0,
        "lint:fuzz-build: no fuzz/, skipped\n",
    )


@pytest.mark.belt_child
def test_deny_finds_no_deny_toml_where_it_is_untracked(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Cargo.lock tracked, deny.toml beside it untracked: refused."""
    done = run_task(
        "lint:deny",
        {"Cargo.toml": "[workspace]\n", "Cargo.lock": "version = 4\n"},
        untracked={"deny.toml": "[graph]\n"},
        # cargo names the root workspace, and does nothing else.
        stubs={"cargo": LOCATING_CARGO},
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "lint:deny: Cargo.lock present but no deny.toml" in done.stderr
