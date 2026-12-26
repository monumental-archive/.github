"""Table tests for the hook that gives a clone its pin's belt (#1686, #3288).

`lefthook/org-hooks.yml`'s `belt` job is one inline command, the first
job of every hook (#1988): read the tracked gate stub's pin, make the
canon tree of exactly that sha in the machine's cache once, copy its
config and lock to `.config/mise/conf.d/belt.toml` and
`.config/mise/mise.lock`, files of the clone's own (#3288), and then,
last, state it in `.config/mise/conf.d/belt-dir.toml` (#2190):
the tree's `mise/` and the pin's sha, which the belt reads.

The command under test is the job's own `run:`, read out of the canon's
REAL hook file and run by `sh` in a planted consumer, not a copy of it.
A local bare repository stands in for the canon: the consumer's HOME
carries a git `insteadOf` that sends the stub's GitHub URL to it, and
the cache is a directory of the row's own (XDG_CACHE_HOME).

Rows run the real lefthook, where it is installed: the command
survives lefthook's own templating, and pre-commit, commit-msg and
pre-push each give a nested worktree its own pin's belt before mise
runs, and stop when that fails (#1988). One row runs the remedy a refused
task names as a machine with no lefthook on its PATH runs it (#2928).
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, override

import pytest

from belt import decoded
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

CANON = repo_support.CANON
HOOKS = CANON / "lefthook" / "org-hooks.yml"
LEFTHOOK = support.optional_tool("lefthook")
# What the hook adds to .git/info/exclude, and the names it leaves there.
EXCLUDED = [".config/mise/"]
NAMES = ["belt-dir.toml", "belt.toml", "conf.d", "mise.lock"]
STATEMENT = ".config/mise/conf.d/belt-dir.toml"
# Each of the clone's two files, and the canon's file it is a copy of.
COPIES = {
    ".config/mise/conf.d/belt.toml": "mise/config.toml",
    ".config/mise/mise.lock": "mise/mise.lock",
}
# Where the job's last step, the statement, begins: a job cut here is
# one stopped after both copies and before the file.
LAST_STEP = 'stated="${dir}/conf.d/belt-dir.toml";'

OWNER_REPO = "example-org/.github"

# A git that fetches the canon's main whatever sha it is asked for: a
# remote answering with the wrong commit.
WRONG_FETCH = """#!/bin/sh
if [ "$3" = fetch ]; then
  dir="$2"; shift 3
  last=""; for a in "$@"; do last="$a"; done
  set -- $(printf '%s\\n' "$@" | sed '$d')
  exec "{git}" -C "$dir" fetch "$@" refs/heads/main
fi
exec "{git}" "$@"
"""


def hook_command() -> str:
    """Read the `belt` job's folded `run:` (the `&belt` anchor) as YAML folds it.

    Returns:
        The command: the scalar's lines joined by single spaces.

    Raises:
        AssertionError: the job is not where the hook file puts it.

    """
    lines = HOOKS.read_text().splitlines()
    start = lines.index("      run: &belt >-") + 1
    body = []
    for line in lines[start:]:
        if not line.startswith("        "):
            break
        body.append(line.strip())
    if not body:
        raise AssertionError("the belt job has no run: body")
    return " ".join(body)


def run(
    argv: list[str], cwd: Path, env: dict[str, str], *, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run one command, its output captured as text, within two minutes.

    Returns:
        The run.

    """
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=check,
        timeout=120,
    )


class HookFixture:
    """A bare canon with two commits, a consumer pinning the first, a cache."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant the canon with two commits, a consumer, HOME and cache."""
        self.make_env = env
        self.tmp = tmp_path
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.cache = self.tmp / "cache"
        self.bare = self.tmp / "canon.git"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.bare))
        self.git(self.bare, "config", "uploadpack.allowAnySHA1InWant", "true")
        (self.home / ".gitconfig").write_text(
            f'[url "file://{self.bare}"]\n'
            f"\tinsteadOf = https://github.com/{OWNER_REPO}\n",
        )
        self.canon = work = self.tmp / "canon"
        self.git(self.tmp, "init", "-q", "-b", "main", str(work))
        (work / "mise").mkdir()
        self.shas: list[str] = []
        for n in ("1", "2"):
            (work / "mise" / "config.toml").write_text(
                f"# belt {n}\n" + self.belt_tasks().replace("{n}", n)
            )
            (work / "mise" / "mise.lock").write_text(f"# lock {n}\n")
            self.git(work, "add", "-A")
            self.git(work, "commit", "-q", "-m", f"belt {n}")
            self.shas.append(self.git(work, "rev-parse", "HEAD").stdout.strip())
        self.git(work, "push", "-q", str(self.bare), "main")
        self.consumer = self.tmp / "consumer"
        self.git(self.tmp, "init", "-q", "-b", "main", str(self.consumer))
        self.pin(self.shas[0])

    @staticmethod
    def belt_tasks() -> str:
        """Name what each belt commit carries after its `# belt <n>` line.

        Returns:
            The text; `{n}` is the commit's number. Empty: the rows read
            the file's text.

        """
        return ""

    def env(self, **extra: str) -> dict[str, str]:
        """Build the row's environment: its own HOME and cache.

        Returns:
            The environment.

        """
        return self.make_env(
            self.home,
            XDG_CACHE_HOME=str(self.cache),
            MISE_CONFIG_DIR=str(self.tmp / "mise-config"),
            MISE_DATA_DIR=str(self.tmp / "mise-data"),
            MISE_CACHE_DIR=str(self.tmp / "mise-cache"),
            MISE_STATE_DIR=str(self.tmp / "mise-state"),
            MISE_TRUSTED_CONFIG_PATHS=str(self.tmp),
            MISE_OFFLINE="1",
            MISE_YES="1",
            **extra,
        )

    def git(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        """Run git in `cwd`, checked.

        Returns:
            The run.

        """
        return run(["git", *args], cwd, self.env(), check=True)

    def pin(
        self, sha: str, tree: Path | None = None, *, name: str = "gate.yml"
    ) -> None:
        """Write a gate stub (the consumer's by default) pinning `sha`.

        The stub is staged: the hook reads tracked workflows only
        (#2018). Any other `name` is a stray, left untracked.
        """
        where = tree or self.consumer
        wf = where / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        (wf / name).write_text(
            "jobs:\n  ci:\n"
            f"    uses: {OWNER_REPO}/.github/workflows/ci.yml@{sha} # v1.0.0\n",
        )
        if name == "gate.yml":
            self.git(where, "add", ".github/workflows/gate.yml")

    def hook(self, **extra: str) -> subprocess.CompletedProcess[str]:
        """Run the job's command in the consumer, as lefthook does.

        Returns:
            The run.

        """
        return run(
            ["sh", "-c", hook_command()],
            self.consumer,
            self.env(**extra),
        )

    def copies(self, tree: Path | None = None) -> dict[str, str | None]:
        """Read both copies in a tree, the consumer by default.

        Returns:
            Path (relative) to its text, None where no regular file is: a
            link is not a copy.

        """
        out: dict[str, str | None] = {}
        for rel in COPIES:
            path = (tree or self.consumer) / rel
            regular = path.is_file() and not path.is_symlink()
            out[rel] = path.read_text() if regular else None
        return out

    def copied(self, sha: str) -> dict[str, str | None]:
        """Name the copies a consumer pinned at `sha` should carry.

        Returns:
            The expected `copies()`: the canon's two files at that commit.

        """
        return {
            rel: self.git(self.canon, "show", f"{sha}:{source}").stdout
            for rel, source in COPIES.items()
        }

    def older_links(self, sha: str, tree: Path | None = None) -> None:
        """Link a tree into the cache tree of `sha`, as an older hook did."""
        for rel, source in COPIES.items():
            path = (tree or self.consumer) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)
            path.symlink_to(self.cache / "org-belt" / sha / source)

    def changed(self, sha: str) -> str:
        """Ask git what differs in the cache tree of `sha` from its commit.

        Returns:
            `git status --porcelain`: empty when nothing does.

        """
        tree = self.cache / "org-belt" / sha
        return self.git(tree, "status", "--porcelain").stdout

    def statement(self, tree: Path | None = None) -> str | None:
        """Read a tree's statement, the consumer's by default.

        Returns:
            Its text; None when absent.

        """
        path = (tree or self.consumer) / STATEMENT
        return path.read_text() if path.exists() else None

    def stated(self, sha: str) -> str:
        """Name the statement a consumer pinned at `sha` should carry.

        Returns:
            The expected `statement()`.

        """
        return repo_support.belt_statement(self.cache / "org-belt" / sha, sha)

    def cached(self) -> list[str]:
        """List the published trees: the cache's names, `.trees` aside.

        Returns:
            The names, sorted; empty when there is no cache yet.

        """
        root = self.cache / "org-belt"
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if p.name != ".trees")

    def trees(self) -> list[Path]:
        """List the fetched trees under `.trees`.

        Returns:
            Their paths, sorted; empty when none was kept.

        """
        root = self.cache / "org-belt" / ".trees"
        return sorted(root.iterdir()) if root.is_dir() else []

    def excluded(self) -> list[str]:
        """Read the clone's info/exclude lines that name the belt's directory.

        Returns:
            Every `.config/mise/` line.

        """
        exclude = self.consumer / ".git" / "info" / "exclude"
        text = exclude.read_text() if exclude.exists() else ""
        return [ln for ln in text.splitlines() if ln == ".config/mise/"]

    def commit_all(self) -> None:
        """Commit the consumer's tree, so its status starts clean."""
        self.git(self.consumer, "add", "-A")
        self.git(self.consumer, "commit", "-q", "-m", "gate stub")


@pytest.fixture
def hook_fixture(tmp_path: Path, env: support.Env) -> HookFixture:
    """Give each row its own HookFixture.

    Returns:
        The row's HookFixture.

    """
    return HookFixture(tmp_path, env=env)


def test_the_first_run_makes_the_tree_and_both_copies(
    hook_fixture: HookFixture,
) -> None:
    """Fetched once, HEAD at the pin, a regular file of each of its two, one line."""
    done = hook_fixture.hook()
    assert done.returncode == 0, done.stderr
    assert (
        done.stdout == "org-belt: .config/mise holds the belt of"
        f" {OWNER_REPO}@{hook_fixture.shas[0]}\n"
    )
    first = [hook_fixture.shas[0]]
    assert hook_fixture.cached() == first
    tree = hook_fixture.cache / "org-belt" / hook_fixture.shas[0]
    assert tree.is_symlink()
    trees = [p.resolve() for p in hook_fixture.trees()]
    made = [tree.resolve()]
    assert made == trees
    assert hook_fixture.trees()[0].name.startswith(f"{hook_fixture.shas[0]}.")
    head = hook_fixture.git(tree, "rev-parse", "HEAD").stdout.strip()
    assert head == hook_fixture.shas[0]
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    assert hook_fixture.statement() == hook_fixture.stated(hook_fixture.shas[0])
    assert hook_fixture.excluded() == EXCLUDED


def test_a_write_to_the_clones_two_files_does_not_reach_the_tree(
    hook_fixture: HookFixture,
) -> None:
    """A line appended to each, as `mise lock` writes them: the tree is whole.

    Fails before #3288: the two were links, and the write went through
    them into the cache every clone shares.
    """
    assert hook_fixture.hook().returncode == 0
    for rel in COPIES:
        with (hook_fixture.consumer / rel).open("a") as file:
            file.write("# written in the clone\n")
    assert not hook_fixture.changed(hook_fixture.shas[0])


def test_a_link_an_older_hook_left_is_replaced_by_a_copy(
    hook_fixture: HookFixture,
) -> None:
    """Links into the pin's own tree, the same bytes: replaced all the same."""
    assert hook_fixture.hook().returncode == 0
    hook_fixture.older_links(hook_fixture.shas[0])
    done = hook_fixture.hook()
    assert (done.returncode, done.stderr) == (0, "")
    assert (
        done.stdout == "org-belt: .config/mise holds the belt of"
        f" {OWNER_REPO}@{hook_fixture.shas[0]}\n"
    )
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    assert not hook_fixture.changed(hook_fixture.shas[0])


@pytest.mark.parametrize("rel", COPIES)
def test_a_copy_that_was_changed_is_restored(
    rel: str, hook_fixture: HookFixture
) -> None:
    """The next run restores it and says so; the run after writes nothing."""
    assert hook_fixture.hook().returncode == 0
    copy = hook_fixture.consumer / rel
    copy.write_text("# written in the clone\n")
    done = hook_fixture.hook()
    assert (done.returncode, done.stderr) == (0, "")
    assert (
        done.stdout == "org-belt: .config/mise holds the belt of"
        f" {OWNER_REPO}@{hook_fixture.shas[0]}\n"
    )
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    restored = (copy.stat().st_ino, copy.stat().st_mtime_ns)
    done = hook_fixture.hook()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert (copy.stat().st_ino, copy.stat().st_mtime_ns) == restored


def test_a_second_run_offline_changes_nothing(hook_fixture: HookFixture) -> None:
    """The remote gone: no fetch, no output, copies untouched."""
    assert hook_fixture.hook().returncode == 0
    copy = hook_fixture.consumer / ".config/mise/conf.d/belt.toml"
    stated = hook_fixture.consumer / STATEMENT
    before = (
        copy.stat().st_mtime_ns,
        stated.stat().st_mtime_ns,
        hook_fixture.cached(),
        hook_fixture.copies(),
    )
    shutil.rmtree(hook_fixture.bare)
    done = hook_fixture.hook()
    assert done.returncode == 0, done.stderr
    assert (done.stdout, done.stderr) == ("", "")
    assert (
        copy.stat().st_mtime_ns,
        stated.stat().st_mtime_ns,
        hook_fixture.cached(),
        hook_fixture.copies(),
    ) == before
    assert hook_fixture.excluded() == EXCLUDED


def test_a_changed_pin_renews_the_copies(hook_fixture: HookFixture) -> None:
    """The stub moves to the second commit: a second tree, new copies.

    The statement is replaced in one step, renamed over the old file
    (a new inode), never rewritten in place, and nothing is left beside it.
    """
    assert hook_fixture.hook().returncode == 0
    stated = hook_fixture.consumer / STATEMENT
    old = stated.stat().st_ino
    hook_fixture.pin(hook_fixture.shas[1])
    done = hook_fixture.hook()
    assert done.returncode == 0, done.stderr
    assert (
        done.stdout == "org-belt: .config/mise holds the belt of"
        f" {OWNER_REPO}@{hook_fixture.shas[1]}\n"
    )
    both = sorted(hook_fixture.shas)
    assert hook_fixture.cached() == both
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[1])
    assert hook_fixture.statement() == hook_fixture.stated(hook_fixture.shas[1])
    assert stated.stat().st_ino != old
    conf = hook_fixture.consumer / ".config" / "mise"
    left = sorted(p.name for p in [*conf.iterdir(), *(conf / "conf.d").iterdir()])
    assert left == NAMES


def test_two_runs_at_once_leave_one_whole_tree(hook_fixture: HookFixture) -> None:
    """Both succeed; one tree, nothing left over, nothing nested in it."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = list(pool.map(lambda _: hook_fixture.hook(), range(2)))
    for done in runs:
        assert done.returncode == 0, done.stderr
    first = [hook_fixture.shas[0]]
    assert hook_fixture.cached() == first
    tree = hook_fixture.cache / "org-belt" / hook_fixture.shas[0]
    trees = [p.resolve() for p in hook_fixture.trees()]
    made = [tree.resolve()]
    assert made == trees
    names = sorted(p.name for p in tree.iterdir())
    checkout = [".git", "mise"]
    assert names == checkout
    assert not hook_fixture.git(tree, "status", "--porcelain").stdout
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])


def test_fifty_pairs_racing_on_the_copies_all_succeed(
    hook_fixture: HookFixture,
) -> None:
    """Each pair finds both copies missing or stale and replaces them (#1731).

    Fifty pairs, so the race between two hooks replacing one file is
    exercised, not sampled. They start in turn with neither copy and no
    statement, with an older hook's links to the other pin's tree, and
    with the other pin's copies, the last two under its statement; every
    hook exits 0 and leaves both copies and the statement whole, with no
    temporary name beside them.
    """
    assert hook_fixture.hook().returncode == 0
    stale = hook_fixture.copied(hook_fixture.shas[1])
    want = hook_fixture.copied(hook_fixture.shas[0])
    conf = hook_fixture.consumer / ".config" / "mise"
    stated = hook_fixture.consumer / STATEMENT
    for pair in range(50):
        for rel, text in stale.items():
            (hook_fixture.consumer / rel).unlink()
            if pair % 3 == 2:
                (hook_fixture.consumer / rel).write_text(text or "")
        if pair % 3 == 1:
            hook_fixture.older_links(hook_fixture.shas[1])
        stated.unlink(missing_ok=True)
        if pair % 3:
            stated.write_text(hook_fixture.stated(hook_fixture.shas[1]))
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = list(pool.map(lambda _: hook_fixture.hook(), range(2)))
        for done in runs:
            assert (pair, done.returncode, done.stderr) == (pair, 0, "")
        assert hook_fixture.copies() == want, pair
        assert hook_fixture.statement() == hook_fixture.stated(hook_fixture.shas[0])
        left = sorted(p.name for p in [*conf.iterdir(), *(conf / "conf.d").iterdir()])
        assert left == NAMES, pair


def test_a_killed_hooks_temporary_name_is_removed(hook_fixture: HookFixture) -> None:
    """A `<file>.<pid>` whose hook is gone is removed by the next run."""
    assert hook_fixture.hook().returncode == 0
    conf = hook_fixture.consumer / ".config" / "mise"
    gone = run(
        ["sh", "-c", "echo $$"], hook_fixture.tmp, hook_fixture.env()
    ).stdout.strip()
    for rel in ("conf.d/belt.toml", "mise.lock", "conf.d/belt-dir.toml"):
        (conf / f"{rel}.{gone}").symlink_to(conf / rel)
    done = hook_fixture.hook()
    assert (done.returncode, done.stderr) == (0, "")
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    left = sorted(p.name for p in [*conf.iterdir(), *(conf / "conf.d").iterdir()])
    assert left == NAMES


def test_a_dead_hooks_link_under_this_hooks_pid_is_not_written_through(
    hook_fixture: HookFixture,
) -> None:
    """An older hook died leaving `<file>.<pid>`, and this hook has its pid.

    The shell plants the names and then becomes the hook, so the pid is
    the same. They link into the other pin's tree, which keeps its bytes.
    """
    hook_fixture.pin(hook_fixture.shas[1])
    assert hook_fixture.hook().returncode == 0
    hook_fixture.pin(hook_fixture.shas[0])
    other = hook_fixture.cache / "org-belt" / hook_fixture.shas[1]
    plant = " && ".join(
        f'ln -s "{other / source}" "{rel}.$$"' for rel, source in COPIES.items()
    )
    argv = ["sh", "-c", f'{plant} && exec sh -c "$1"', "sh", hook_command()]
    done = run(argv, hook_fixture.consumer, hook_fixture.env())
    assert (done.returncode, done.stderr) == (0, "")
    assert not hook_fixture.changed(hook_fixture.shas[1])
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    conf = hook_fixture.consumer / ".config" / "mise"
    left = sorted(p.name for p in [*conf.iterdir(), *(conf / "conf.d").iterdir()])
    assert left == NAMES


def test_a_sibling_whose_suffix_is_not_a_pid_is_left(hook_fixture: HookFixture) -> None:
    """Only `<file>.<digits>` is the hook's: `mise.lock.bak` stays."""
    assert hook_fixture.hook().returncode == 0
    conf = hook_fixture.consumer / ".config" / "mise"
    planted = [
        "belt.toml.bak",
        "belt.toml.12x",
        "belt-dir.toml.bak",
        "mise.lock.bak",
        "mise.lock.",
    ]
    for name in planted:
        where = conf / "conf.d" if name.startswith("belt") else conf
        (where / name).write_text("not the hook's\n")
    done = hook_fixture.hook()
    assert (done.returncode, done.stderr) == (0, "")
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    left = sorted(p.name for p in [*conf.iterdir(), *(conf / "conf.d").iterdir()])
    want = sorted([*NAMES, *planted])
    assert left == want


def test_an_untracked_stray_does_not_choose_the_belt(hook_fixture: HookFixture) -> None:
    """A stray pinning the second commit sorts first: the tracked pin wins.

    Fails before #2018: the glob read the untracked stray.
    """
    hook_fixture.pin(hook_fixture.shas[1], name="a-stray.yml")
    done = hook_fixture.hook()
    assert done.returncode == 0, done.stderr
    first = [hook_fixture.shas[0]]
    assert hook_fixture.cached() == first
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])


def test_a_fetch_that_is_not_the_pin_is_refused(hook_fixture: HookFixture) -> None:
    """The remote answers with another commit: red, nothing copied."""
    stubs = hook_fixture.tmp / "stubs"
    stubs.mkdir()
    (stubs / "git").write_text(WRONG_FETCH.replace("{git}", support.tool("git")))
    (stubs / "git").chmod(0o755)
    done = hook_fixture.hook(PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
    assert done.returncode == 1, done.stdout
    assert done.stderr == (
        f"org-belt: fetched {hook_fixture.shas[1]}, not the pinned "
        f"{hook_fixture.shas[0]};"
        " nothing copied\n"
    )
    assert (hook_fixture.cached(), hook_fixture.trees()) == ([], [])
    assert hook_fixture.copies() == dict.fromkeys(COPIES)
    assert hook_fixture.statement() is None


def test_a_fresh_clone_stays_clean(hook_fixture: HookFixture) -> None:
    """The copies are excluded in the clone, not by a tracked ignore."""
    hook_fixture.commit_all()
    assert hook_fixture.hook().returncode == 0
    status = hook_fixture.git(hook_fixture.consumer, "status", "--porcelain").stdout
    assert not status
    assert not (hook_fixture.consumer / ".gitignore").exists()


def test_a_new_worktree_stays_clean(hook_fixture: HookFixture) -> None:
    """A worktree has copies of its own; the exclude is the shared one, once."""
    hook_fixture.commit_all()
    assert hook_fixture.hook().returncode == 0
    worktree = hook_fixture.tmp / "worktree"
    hook_fixture.git(
        hook_fixture.consumer, "worktree", "add", "-q", "-b", "side", str(worktree)
    )
    done = run(["sh", "-c", hook_command()], worktree, hook_fixture.env())
    assert done.returncode == 0, done.stderr
    want = hook_fixture.copied(hook_fixture.shas[0])
    assert hook_fixture.copies(worktree) == want
    assert hook_fixture.statement(worktree) == hook_fixture.stated(hook_fixture.shas[0])
    assert not hook_fixture.git(worktree, "status", "--porcelain").stdout
    assert hook_fixture.excluded() == EXCLUDED


def test_git_variables_a_hook_inherits_do_not_reach_the_fetch(
    hook_fixture: HookFixture,
) -> None:
    """Under a hook git exports GIT_DIR: the cache is not the clone's."""
    git_dir = hook_fixture.consumer / ".git"
    refs_before = sorted(p.name for p in (git_dir / "refs" / "heads").iterdir())
    done = hook_fixture.hook(
        GIT_DIR=str(git_dir),
        GIT_INDEX_FILE=str(git_dir / "index"),
        GIT_WORK_TREE=str(hook_fixture.consumer),
    )
    assert done.returncode == 0, done.stderr
    tree = hook_fixture.cache / "org-belt" / hook_fixture.shas[0]
    head = hook_fixture.git(tree, "rev-parse", "HEAD").stdout.strip()
    assert head == hook_fixture.shas[0]
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    refs_after = sorted(p.name for p in (git_dir / "refs" / "heads").iterdir())
    assert refs_after == refs_before
    assert not (git_dir / "FETCH_HEAD").exists()


def test_a_clone_with_no_pin_does_nothing(hook_fixture: HookFixture) -> None:
    """No gate stub (the canon itself): no cache, no copy, no output."""
    shutil.rmtree(hook_fixture.consumer / ".github")
    done = hook_fixture.hook()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert hook_fixture.cached() == []
    assert not (hook_fixture.consumer / ".config").exists()


def test_lefthook_runs_the_job_as_written(hook_fixture: HookFixture) -> None:
    """Through lefthook itself: its templating leaves the command whole."""
    if LEFTHOOK is None:
        pytest.skip("lefthook is not installed")
    (hook_fixture.consumer / "lefthook.yml").write_text(HOOKS.read_text())
    argv = ["lefthook", "run", "post-checkout"]
    done = run(argv, hook_fixture.consumer, hook_fixture.env())
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        f"org-belt: .config/mise holds the belt of {OWNER_REPO}@{hook_fixture.shas[0]}"
        in done.stdout
    )
    assert hook_fixture.copies() == hook_fixture.copied(hook_fixture.shas[0])
    assert hook_fixture.statement() == hook_fixture.stated(hook_fixture.shas[0])


# Each belt commit's tasks: the ones the org hooks run, each recording
# which belt ran it, so a row can tell the pin's belt from another.
HOOK_TASKS = "".join(
    f'[tasks."{name}"]\nrun = \'echo {{n}}:{name} >> "$ORG_MARK"\'\n'
    for name in ("lint:typos", "lint:actions", "commits:check", "ci")
)


class EveryHookBringsTheBelt(HookFixture):
    """Each row: a hook of the real hook file, run by lefthook in a worktree (#1988).

    The consumer pins the first commit, A, and holds its belt; a
    worktree nested inside it, where the desktop app makes them, pins
    the second, B. The cache holds both trees. Every hook that runs mise
    must bring B's belt before mise runs, so its tasks are B's.
    """

    @staticmethod
    @override
    def belt_tasks() -> str:
        """Carry the hook tasks: the rows run them.

        Returns:
            HOOK_TASKS.

        """
        return HOOK_TASKS

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant the cache of A and B, the consumer on A, and the worktree."""
        super().__init__(tmp_path, env=env)
        if LEFTHOOK is None:
            pytest.skip("lefthook is not installed")
        self.commit_all()
        self.pin(self.shas[1])
        assert self.hook().returncode == 0
        self.pin(self.shas[0])
        assert self.hook().returncode == 0
        both = sorted(self.shas)
        assert self.cached() == both
        self.tree = self.consumer / ".claude" / "worktrees" / "lane"
        self.git(self.consumer, "worktree", "add", "-q", "-b", "lane", str(self.tree))
        self.pin(self.shas[1], self.tree)
        # Staged, as a commit has it: lefthook skips a pre-commit with
        # nothing staged.
        self.git(self.tree, "add", ".github")
        (self.tree / "lefthook.yml").write_text(HOOKS.read_text())
        self.mark = self.tmp / "mark"

    def link_to_a(self) -> None:
        """Give the worktree links into A's tree, as an older hook left them."""
        self.older_links(self.shas[0], self.tree)

    def lefthook(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run one hook through lefthook, in the worktree.

        Returns:
            The run.

        """
        argv = ["lefthook", "run", "--no-auto-install", *args]
        return run(argv, self.tree, self.env(ORG_MARK=str(self.mark)))

    def marks(self) -> list[str]:
        """Read which belt ran which task.

        Returns:
            The `<n>:<task>` lines, sorted; empty when none ran.

        """
        if not self.mark.exists():
            return []
        return sorted(self.mark.read_text().splitlines())

    def tasks(self) -> list[str]:
        """List the tasks mise finds in the worktree, inside the ceiling.

        Returns:
            The task names.

        """
        argv = ["mise", "tasks", "ls", "--name-only"]
        ceiling = str(self.tree.parent)
        done = run(argv, self.tree, self.env(MISE_CEILING_PATHS=ceiling))
        assert done.returncode == 0, done.stderr
        return sorted(done.stdout.split())

    def assert_ran_from_b(
        self, done: subprocess.CompletedProcess[str], *names: str
    ) -> None:
        """Assert the hook passed, brought B, and ran `names` from B."""
        assert done.returncode == 0, done.stdout + done.stderr
        assert self.copies(self.tree) == self.copied(self.shas[1])
        ran = sorted(f"2:{n}" for n in names)
        assert self.marks() == ran
        want = sorted(["ci", "commits:check", "lint:actions", "lint:typos"])
        assert self.tasks() == want


@pytest.fixture
def every_hook_brings_the_belt(
    tmp_path: Path, env: support.Env
) -> EveryHookBringsTheBelt:
    """Give each row its own EveryHookBringsTheBelt.

    Returns:
        The row's EveryHookBringsTheBelt.

    """
    return EveryHookBringsTheBelt(tmp_path, env=env)


def test_pre_commit_gives_a_worktree_with_none_its_belt(
    every_hook_brings_the_belt: EveryHookBringsTheBelt,
) -> None:
    """No .config/mise at all: pre-commit brings B, then runs B's lints."""
    assert not (every_hook_brings_the_belt.tree / ".config").exists()
    done = every_hook_brings_the_belt.lefthook("pre-commit")
    every_hook_brings_the_belt.assert_ran_from_b(done, "lint:typos", "lint:actions")


def test_pre_commit_replaces_links_to_another_pin(
    every_hook_brings_the_belt: EveryHookBringsTheBelt,
) -> None:
    """Links to A: pre-commit brings B before its lints run."""
    every_hook_brings_the_belt.link_to_a()
    done = every_hook_brings_the_belt.lefthook("pre-commit")
    every_hook_brings_the_belt.assert_ran_from_b(done, "lint:typos", "lint:actions")


def test_commit_msg_brings_the_belt_first(
    every_hook_brings_the_belt: EveryHookBringsTheBelt,
) -> None:
    """commit-msg: B's commits:check, then the sign-off check."""
    every_hook_brings_the_belt.link_to_a()
    msg = every_hook_brings_the_belt.tmp / "COMMIT_EDITMSG"
    msg.write_text(
        "fix: a subject\n\nSigned-off-by: A Person <a@example.invalid>\n",
    )
    done = every_hook_brings_the_belt.lefthook("commit-msg", str(msg))
    every_hook_brings_the_belt.assert_ran_from_b(done, "commits:check")


def test_pre_push_brings_the_belt_first(
    every_hook_brings_the_belt: EveryHookBringsTheBelt,
) -> None:
    """pre-push: B's ci."""
    every_hook_brings_the_belt.link_to_a()
    done = every_hook_brings_the_belt.lefthook("pre-push")
    every_hook_brings_the_belt.assert_ran_from_b(done, "ci")


def test_a_failed_belt_job_stops_the_hook(
    every_hook_brings_the_belt: EveryHookBringsTheBelt,
) -> None:
    """The belt job fails: no later job runs, and the hook is red."""
    every_hook_brings_the_belt.link_to_a()
    every_hook_brings_the_belt.pin("abc123", every_hook_brings_the_belt.tree)
    every_hook_brings_the_belt.git(every_hook_brings_the_belt.tree, "add", ".github")
    done = every_hook_brings_the_belt.lefthook("pre-commit")
    assert done.returncode != 0, done.stdout
    assert (
        "org-belt: the gate stub pins abc123, not a 40-hex sha; nothing copied"
        in done.stdout + done.stderr
    )
    assert every_hook_brings_the_belt.marks() == []


def belt_env() -> str:
    """Name each belt commit's `[env]`: the belt's own two lines.

    Returns:
        A TOML table: the belt's REAL ORG_BELT_DIR and ORG_BELT_REFUSED.

    """
    found = repo_support.config_lines(
        CANON / "mise" / "config.toml", "env", "ORG_BELT_DIR", "ORG_BELT_REFUSED"
    )
    return f"[env]\n{found['ORG_BELT_DIR']}\n{found['ORG_BELT_REFUSED']}\n"


class StoppedBeforeTheStatement(HookFixture):
    """The statement is written last: a job stopped before it fails closed.

    Each belt commit carries the belt's own `[env]` lines. The consumer
    holds and states the first commit, A; its stub then moves to
    the second, B, and the job runs only up to its last step, the
    statement, as a job stopped there would.
    """

    @staticmethod
    @override
    def belt_tasks() -> str:
        """Carry the belt's own `[env]` lines.

        Returns:
            belt_env()'s table.

        """
        return belt_env()

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Copy and state A, move the pin to B, and run the job up to the file."""
        super().__init__(tmp_path, env=env)
        assert self.hook().returncode == 0
        self.pin(self.shas[1])
        command = hook_command()
        if command.count(LAST_STEP) != 1:
            pytest.fail(f"the belt job has not one `{LAST_STEP}`")
        cut = command[: command.index(LAST_STEP)]
        done = run(["sh", "-c", cut], self.consumer, self.env())
        assert done.returncode == 0, done.stderr

    def refused(self) -> str:
        """Ask the real mise for ORG_BELT_REFUSED in the consumer.

        Returns:
            Its value.

        """
        done = subprocess.run(
            ["mise", "env", "--json"],
            cwd=self.consumer,
            env=self.env(),
            capture_output=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr.decode()
        loaded = decoded.as_object(decoded.load_json(done.stdout), "mise env")
        return decoded.as_str(loaded["ORG_BELT_REFUSED"], "ORG_BELT_REFUSED")


@pytest.fixture
def stopped(tmp_path: Path, env: support.Env) -> StoppedBeforeTheStatement:
    """Give each row its own StoppedBeforeTheStatement.

    Returns:
        The row's StoppedBeforeTheStatement.

    """
    return StoppedBeforeTheStatement(tmp_path, env=env)


def test_a_job_stopped_before_the_statement_is_refused(
    stopped: StoppedBeforeTheStatement,
    task_run: repo_support.TaskRunner,
) -> None:
    """New copies beside the old statement: a belt task refuses, naming A and B."""
    a, b = stopped.shas
    assert stopped.copies() == stopped.copied(b)
    assert stopped.statement() == stopped.stated(a)
    line = (
        f"the belt answering is {a}; this tree pins {b}."
        " Run: mise x lefthook -- lefthook run post-checkout"
    )
    assert stopped.refused() == line
    as_mise = task_run("lint:probe", "#!/usr/bin/env bash\necho ran\n")
    given = as_mise.env | {"ORG_BELT_REFUSED": line}
    done = run(as_mise.argv, stopped.consumer, stopped.env(**given))
    assert (done.returncode, done.stdout, done.stderr) == (1, "", f"{line}\n")


def test_the_remedy_runs_with_mise_and_git_alone(
    stopped: StoppedBeforeTheStatement,
) -> None:
    """The refusal's own remedy gives a belt to a tree that has none (#2928).

    The machine holds a lefthook as mise installs one, in mise's data
    directory, and its PATH does not. Fails before #2928: the remedy
    was a bare `lefthook`.
    """
    if LEFTHOOK is None:
        pytest.skip("lefthook is not installed")
    remedy = shlex.split(stopped.refused().partition("Run: ")[2])
    shutil.rmtree(stopped.consumer / ".config")
    (stopped.consumer / "lefthook.yml").write_text(HOOKS.read_text())
    install = stopped.tmp / "mise-data" / "installs" / "lefthook" / "1.0.0"
    install.mkdir(parents=True)
    (install / "lefthook").symlink_to(LEFTHOOK)
    tools = stopped.tmp / "tools"
    path = f"{support.git_only(tools)}:/usr/bin:/bin"
    (tools / "mise").symlink_to(support.tool("mise"))
    assert shutil.which("lefthook", path=path) is None
    done = run(remedy, stopped.consumer, stopped.env(PATH=path))
    assert done.returncode == 0, done.stdout + done.stderr
    assert stopped.copies() == stopped.copied(stopped.shas[1])
    assert stopped.statement() == stopped.stated(stopped.shas[1])


def test_the_next_hook_finishes_the_job(stopped: StoppedBeforeTheStatement) -> None:
    """The next whole run states B, and nothing is refused."""
    done = stopped.hook()
    assert done.returncode == 0, done.stderr
    assert stopped.statement() == stopped.stated(stopped.shas[1])
    assert not stopped.refused()
