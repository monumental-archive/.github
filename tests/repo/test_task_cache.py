"""A cached lint is skipped only while nothing it reads has changed (#3462).

Each row runs lints under the real mise, in a scratch repository that
includes their tree as a repository includes the belt, by a local path
(the canon's own case) or by a `git::` URL at a commit. A lint carries
the `#MISE` lines of the belt's lint of its name, and each repository the
files that fill the template it extends, the canon's own in the canon and
the scaffold's in the other. So a header that drops its sources, or a
template its sandbox or its key, is red here. A lint's body reads what the
row says, and the file beside it stands for the belt's Python. The rows
run lint:toml, and the row about the canon's ref every cached lint.

mise prints a skipped task's log again, so what tells a skip from a run
is mise's own word, never what the lint printed.

The sandbox is Linux's, and so is the cache: every row runs there but the
one that holds a Mac to neither. One traces the belt's own lints on the
canon's tree: a tool that swallows a refused read passes in the sandbox,
and only a trace of what it opened says so.
"""

import re
import subprocess
import sys
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, mise_config, scratch, tracked_copy
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

LINTS = "mise/tasks/lint/"
LINT = f"{LINTS}toml"
# The one file of the belt the planted body reads, from the tree its task
# file sits in, as the belt's own body finds the package.
BESIDE = "belt/package.py"
SKIPPED = "sources up-to-date, skipping"
RAN = "cache miss: "
# A canon no network answers for: git reads it from the scratch clone.
CANON_URL = "https://canon.invalid/canon"
# What a repository states beside its includes: which template a cached lint
# extends, and the file that fills it on Linux.
MISERC = ".miserc.toml"
PLATFORM = mise_config.PLATFORM_CONFIG
# What the template has a lint read beside its sources, in a main checkout.
GIT_FILES = (".git/HEAD", ".git/config", ".git/index")
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="mise sandboxes, and the belt caches, on Linux only"
)
MACOS = pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own rule")


class Said(NamedTuple):
    """How a run of the lint ended, and what mise and the lint printed."""

    status: int
    text: str


class Trees:
    """A scratch canon that holds the lint, and a repository that runs it."""

    def __init__(self, top: Path, env: support.Env) -> None:
        """Make both repositories, and git's word for where the canon is."""
        self.canon = top / "canon"
        self.repo = top / "repo"
        config = top / "gitconfig"
        config.write_text(f'[url "{self.canon}"]\n\tinsteadOf = {CANON_URL}.git\n')
        self.env = env(
            home=str(top / "home"),
            GIT_CONFIG_GLOBAL=str(config),
            MISE_CEILING_PATHS=str(top),
            MISE_TRUSTED_CONFIG_PATHS=str(top),
            MISE_GIX="false",
            MISE_LIBGIT2="false",
            MISE_YES="1",
        )
        for tree in (self.canon, self.repo):
            tree.mkdir()
            self.git(tree, "init", "-q")

    def git(self, tree: Path, *args: str) -> str:
        """Run git in one of the trees.

        Returns:
            What it printed.

        """
        done = subprocess.run(
            ["git", *args],
            cwd=tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def write(self, tree: Path, files: dict[str, str]) -> str:
        """Write files in a tree and commit it.

        Returns:
            The commit.

        """
        for name, text in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755 if name.startswith(LINTS) else 0o644)
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-q", "-m", "plant")
        return self.git(tree, "rev-parse", "HEAD")

    def lint(self, tree: Path, task: str = "lint:toml") -> Said:
        """Run a lint in a tree, or every lint a pattern names.

        Returns:
            How it ended.

        """
        done = subprocess.run(
            ["mise", "run", task],
            cwd=tree,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return Said(done.returncode, re.sub(r"\x1b\[[0-9;]*m", "", done.stdout))


def cached_lints() -> dict[str, dict[str, object]]:
    """Read which of the belt's lints are cached: those that extend the template.

    Returns:
        Each one's header, by its task's name.

    """
    return {
        name: task
        for name, task in mise_config.belt_tasks().items()
        if task.get("extends") == "cached"
    }


def include(tasks: str, stated: Path) -> dict[str, str]:
    """Write the configs of a repository that takes the tasks from there.

    `stated` is the directory whose template files it carries.

    Returns:
        Each config, by its name.

    """
    return {
        "mise.toml": "[settings]\nexperimental = true\n"
        f'[task_config]\nincludes = ["{tasks}"]\n'
        f"{repo_support.TEMPLATE}",
        **{name: (stated / name).read_text() for name in (MISERC, PLATFORM)},
    }


def lint_reading(*names: str, lint: str = LINT) -> str:
    """Write a lint with a belt lint's own header, which reads the named files.

    Returns:
        The task file's text.

    """
    text = (repo_support.CANON / lint).read_text()
    header = [line for line in text.splitlines() if line.startswith("#MISE ")]
    return "\n".join([
        "#!/usr/bin/env bash",
        *header,
        "set -euo pipefail",
        # cat, whose status ends the lint: a read inside `echo` would not.
        'cat "${MISE_TASK_DIR:?}/../../../' + BESIDE + '"',
        *(f'cat "{name}"' for name in names),
        "git ls-files",
        "",
    ])


@pytest.fixture
def trees(tmp_path: Path, env: support.Env) -> Trees:
    """Give the row an empty canon and an empty repository.

    Returns:
        The two trees.

    """
    return Trees(tmp_path, env)


@pytest.fixture
def own(trees: Trees) -> Trees:
    """Give the row a canon that lints itself, its lint run once.

    Returns:
        The two trees.

    """
    trees.write(
        trees.canon,
        {
            LINT: lint_reading("a.toml"),
            BESIDE: "beside one\n",
            "a.toml": "a = 1\n",
            "notes.md": "one\n",
            **include("mise/tasks", repo_support.CANON),
        },
    )
    first = trees.lint(trees.canon)
    assert first.status == 0, first.text
    assert "a = 1" in first.text
    return trees


@MACOS
def test_on_macos_no_lint_is_cached(own: Trees) -> None:
    """Nothing changed, and the lint runs in full, saying nothing of a cache."""
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert "a = 1" in again.text
    assert SKIPPED not in again.text
    assert RAN not in again.text


@LINUX
def test_a_cached_lint_is_skipped_when_nothing_it_reads_changed(own: Trees) -> None:
    """A file the lint does not declare changes: the lint does not run."""
    own.write(own.canon, {"notes.md": "two\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert SKIPPED in again.text
    assert RAN not in again.text


@LINUX
def test_it_runs_again_when_a_source_changes(own: Trees) -> None:
    """The lint runs, and reports what is there now."""
    own.write(own.canon, {"a.toml": "a = 2\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "a = 2" in again.text


@LINUX
def test_in_the_canons_own_tree_a_change_under_belt_runs_it_again(own: Trees) -> None:
    """The task file is as it was; the belt beside it is not."""
    own.write(own.canon, {BESIDE: "beside two\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "beside two" in again.text


@LINUX
def test_a_file_newly_tracked_its_content_as_before_runs_it_again(own: Trees) -> None:
    """No source changes, but the list of tracked files a lint asks git for does."""
    (own.canon / "new.md").write_text("as before\n")
    assert SKIPPED in own.lint(own.canon).text
    own.git(own.canon, "add", "new.md")
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "new.md" in again.text


@LINUX
def test_a_belt_run_file_is_no_source_of_a_cached_lint(
    own: Trees, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A task beside the lint writes a file for its run, and the lint is skipped.

    lint:typos declares every file git does not ignore (#3584). A file at
    the tree's top is one: with it there the lint runs again.
    """
    typos = f"{LINTS}typos"
    own.write(own.canon, {typos: lint_reading("a.toml", lint=typos)})
    first = own.lint(own.canon, "lint:typos")
    assert first.status == 0, first.text
    assert RAN in first.text
    monkeypatch.chdir(own.canon)
    with scratch.folder() as run:
        (run / "config.json").write_text("{}\n")
        assert not own.git(own.canon, "status", "--porcelain")
        again = own.lint(own.canon, "lint:typos")
    assert again.status == 0, again.text
    assert SKIPPED in again.text
    (own.canon / "config.json").write_text("{}\n")
    assert RAN in own.lint(own.canon, "lint:typos").text


@LINUX
@pytest.mark.parametrize("named", ["--no-relative-paths", "--relative-paths"])
def test_a_cached_lint_runs_in_a_linked_worktree(own: Trees, named: str) -> None:
    """`.git` is a file there, and what git reads of its own is outside the tree.

    The file names that place whole or from where it stands. The worktree
    has settings of its own, a file more that git opens.
    """
    linked = own.canon.parent / "linked"
    own.git(own.canon, "worktree", "add", "-q", named, str(linked))
    own.git(own.canon, "config", "extensions.worktreeConfig", "true")
    own.git(linked, "config", "--worktree", "advice.detachedHead", "false")
    first = own.lint(linked)
    assert first.status == 0, first.text
    assert RAN in first.text
    assert "notes.md" in first.text
    assert "WARN" not in first.text
    assert SKIPPED in own.lint(linked).text


@LINUX
def test_a_cached_lint_opens_no_git_settings_of_the_user(own: Trees) -> None:
    """Git ends where it cannot open them, and a lint's verdict is not theirs."""
    home = own.canon.parent / "home"
    home.mkdir(exist_ok=True)
    (home / ".gitconfig").write_text("[core]\n\tquotePath = false\n")
    own.write(own.canon, {"a.toml": "a = 2\n"})
    said = own.lint(own.canon)
    assert said.status == 0, said.text
    assert RAN in said.text


@LINUX
def test_every_cached_lint_runs_again_at_another_ref_of_the_canon(trees: Trees) -> None:
    """Only the file beside the tasks differs between the two canon commits."""
    cached = cached_lints()
    files = [f"mise/tasks/{name.replace(':', '/')}" for name in cached]
    lints = {file: lint_reading(lint=file) for file in files}
    before = trees.write(trees.canon, {**lints, BESIDE: "beside one\n"})
    after = trees.write(trees.canon, {BESIDE: "beside two\n"})
    trees.write(trees.repo, {"a.toml": "a = 1\n"})

    def pin(sha: str) -> None:
        tasks = f"git::{CANON_URL}.git//mise/tasks?ref={sha}"
        trees.write(trees.repo, include(tasks, repo_support.CANON / "scaffold"))

    def ends() -> list[tuple[str, str]]:
        said = trees.lint(trees.repo, "lint:*")
        assert said.status == 0, said.text
        words = rf"^\[(lint:[\w-]+)\] ({RAN}|{SKIPPED})"
        return sorted(re.findall(words, said.text, re.MULTILINE))

    pin(before)
    assert ends() == [(name, RAN) for name in sorted(cached)]
    assert ends() == [(name, SKIPPED) for name in sorted(cached)]
    pin(after)
    assert ends() == [(name, RAN) for name in sorted(cached)]


@LINUX
def test_a_lint_that_reads_a_file_it_does_not_declare_fails_and_is_not_cached(
    own: Trees,
) -> None:
    """The read is refused each time, so no result is kept to be wrong later."""
    own.write(own.canon, {LINT: lint_reading("notes.md")})
    for _ in range(2):
        said = own.lint(own.canon)
        assert said.status != 0, said.text
        assert "notes.md: Permission denied" in said.text
        assert RAN in said.text


@LINUX
def test_no_cached_lint_opens_a_file_it_does_not_declare(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Trace each cached lint with mise's audit, on a copy of the canon's tree.

    mise cannot trace a task inside its sandbox, so the copy's template asks
    for the trace in the sandbox's place, and has no allow list, which would
    start a sandbox too. A lint declares its sources and the template's list,
    and Python's bytecode is a tracked module's, whose text is a source.
    """
    tree = tmp_path / "canon"
    tree.mkdir()
    monkeypatch.chdir(repo_support.CANON)
    assert tracked_copy.copied(tree) == 0
    template = tree / PLATFORM
    traced = template.read_text().replace("sandbox = true", "audit = true")
    unlisted = re.sub(r"(?ms)^allow_read = \[$.*?^\]$", "", traced)
    template.write_text(re.sub(r"(?m)^allow_write = .*$", "", unlisted))
    report = tmp_path / "audit.jsonl"
    environ = env(
        MISE_TRUSTED_CONFIG_PATHS=str(tree),
        MISE_TASK_CACHE_DIR=str(tmp_path / "results"),
        MISE_TASK_CACHE_AUDIT_REPORT=str(report),
        MISE_YES="1",
    )
    for git in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *git], cwd=tree, env=environ, check=True)
    every = [arg for name in cached_lints() for arg in (":::", name)][1:]
    # A lint may be red on the tree: what it opened is the question here.
    ran = subprocess.run(
        ["mise", "run", "--force", "--continue-on-error", *every],
        cwd=tree,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    assert report.exists(), ran.stderr[-4000:]
    lines = [
        decoded.as_object(decoded.load_json(line), "an audit line")
        for line in report.read_bytes().splitlines()
    ]
    seen = [
        (decoded.as_str(line["task"], "task"), decoded.as_str(line["path"], "path"))
        for line in lines
    ]
    assert {task for task, _ in seen} == set(cached_lints()), ran.stderr[-4000:]
    assert [
        (task, path)
        for task, path in seen
        if (tree / path).is_file()
        and path not in GIT_FILES
        and "__pycache__" not in path.split("/")
    ] == []
