"""Table tests for where ORG_BELT_DIR names the belt (#1686, #1739, #2190, #2236).

The belt works out nothing: each carrier that puts a belt in place
states its path, and the belt's `[env]` reads the statement. CI's
MISE_GLOBAL_CONFIG_FILE names the belt's config.toml; the canon's
tracked `.config/mise/conf.d/belt-dir.toml` states its own `mise/`
under every carrier, CI's included; a clone's file of that
name, which the org hooks write beside its copy of the belt, states the cache
tree's `mise/` unless CI names a file. Each row plants the carriers
it names and asserts the value a real mise renders.

Every belt planted here is a stub holding the belt's REAL ORG_BELT_DIR
line, and the canon's tree its REAL statement line, read out of the
canon's files (repo_support.config_lines); a statement is the text the hook
writes (repo_support.belt_statement). A machine belt, a belt linked from the
machine's own mise conf.d, never answers (#1739): it states nothing.
With no carrier the value is empty and mise exits 0, so every mise
command, Renovate's `mise lock` included, still runs (#569).
"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

CANON = repo_support.CANON
SHA = "a" * 40
STATEMENT = ".config/mise/conf.d/belt-dir.toml"
# A Python version no machine installs, so the belt's ORG_PYTHON can
# only come from the row's own planted install.
PYTHON = "0.0.1"


def belt_config() -> str:
    """Name the stub belt's config: the belt's own ORG_BELT_DIR line.

    Returns:
        A TOML document.

    """
    line = repo_support.config_lines(
        CANON / "mise" / "config.toml", "env", "ORG_BELT_DIR"
    )
    return f"[env]\n{line['ORG_BELT_DIR']}\n"


def canon_statement() -> str:
    """Name the canon's own tracked statement, its own line.

    Returns:
        A TOML document.

    """
    line = repo_support.config_lines(CANON / STATEMENT, "env", "ORG_BELT_DIR")
    return f"[env]\n{line['ORG_BELT_DIR']}\n"


def derived_config() -> str:
    """Name a belt stub carrying what the belt derives from ORG_BELT_DIR.

    The belt's REAL ORG_BELT_DIR, ORG_CANON_DIR, ORG_PYTHON and BASH_ENV
    lines, and a `python = ` line naming PYTHON, the version ORG_PYTHON
    reads out of the belt's file.

    Returns:
        A TOML document.

    """
    keys = ("ORG_BELT_DIR", "ORG_CANON_DIR", "ORG_PYTHON", "BASH_ENV")
    lines = repo_support.config_lines(CANON / "mise" / "config.toml", "env", *keys)
    body = "\n".join(lines[k] for k in keys)
    return f'[env]\n{body}\n[vars]\npython = "{PYTHON}"\n'


def run(
    argv: list[str], cwd: Path, env: dict[str, str], *, check: bool = False
) -> subprocess.CompletedProcess[bytes]:
    """Run one command, its output captured, within two minutes.

    Returns:
        The run.

    """
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=check,
        timeout=120,
    )


def plant_belt(tree: Path) -> Path:
    """Make `tree` a canon tree: the stub belt with clippy.toml beside it.

    Returns:
        The belt directory, `tree/mise`.

    """
    belt = tree / "mise"
    belt.mkdir(parents=True)
    (belt / "config.toml").write_text(belt_config())
    (belt / "clippy.toml").write_text("")
    return belt


class Planted:
    """A repository and one tree for each carrier; the rows are below."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a repository and one tree for each carrier."""
        self.make_env = env
        self.tmp = tmp_path
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.ci = plant_belt(self.tmp / "ci")
        self.cache = plant_belt(self.tmp / "cache" / "org-belt" / SHA)
        self.machine = plant_belt(self.tmp / "checkout")
        self.global_file: str | None = None
        self.git_vars: dict[str, str] = {}
        self.path: str | None = None
        self.unset_python = False
        run(
            ["git", "init", "-q", "."],
            self.repo,
            self.env(),
            check=True,
        )

    def env(self) -> dict[str, str]:
        """Build the row's environment, every mise directory its own.

        Returns:
            The environment.

        """
        extra = {
            "MISE_CONFIG_DIR": str(self.home / ".config" / "mise"),
            "MISE_DATA_DIR": str(self.tmp / "mise-data"),
            "MISE_CACHE_DIR": str(self.tmp / "mise-cache"),
            "MISE_STATE_DIR": str(self.tmp / "mise-state"),
            "MISE_TRUSTED_CONFIG_PATHS": str(self.tmp),
            "MISE_CEILING_PATHS": str(self.tmp),
            "MISE_OFFLINE": "1",
            "MISE_YES": "1",
        } | self.git_vars
        if self.global_file is not None:
            extra["MISE_GLOBAL_CONFIG_FILE"] = self.global_file
        if self.path is not None:
            extra["PATH"] = self.path
        if self.unset_python:
            # Not the suite's own ORG_PYTHON, which the belt's falls
            # back to: the row asserts the one the belt derives.
            extra["ORG_PYTHON"] = ""
        return self.make_env(self.home, **extra)

    def own_tree(self, tree: Path | None = None) -> Path:
        """Make a tree, the repository by default, the canon's checkout.

        Its belt, and the canon's tracked statement beside it.

        Returns:
            Its belt directory.

        """
        where = tree or self.repo
        stated = where / STATEMENT
        stated.parent.mkdir(parents=True, exist_ok=True)
        stated.write_text(canon_statement())
        return plant_belt(where)

    def link(
        self, target: str, tree: Path | None = None, *, stated: bool = True
    ) -> Path:
        """Link a tree, the repository by default, as an older hook did.

        The hook makes a copy now (#3288); a link is the harder case, a
        file whose own directory is not the belt's. `target` is the
        link's text; the statement beside it names the cache tree, unless
        `stated` is False.

        Returns:
            The tree's `.config/mise/conf.d`.

        """
        conf = (tree or self.repo) / ".config" / "mise" / "conf.d"
        conf.mkdir(parents=True, exist_ok=True)
        (conf / "belt.toml").symlink_to(target)
        if stated:
            (conf / "belt-dir.toml").write_text(
                repo_support.belt_statement(self.cache.parent, SHA)
            )
        return conf

    def machine_link(self) -> None:
        """Plant a machine belt: a link from the home's own mise conf.d.

        Named `belt.toml`, as a clone's is, so a lookup that
        follows `config_root`'s `.config/mise/conf.d/belt.toml` finds it:
        loaded from the home's conf.d, `config_root` is the home.
        """
        conf = self.home / ".config" / "mise" / "conf.d"
        conf.mkdir(parents=True)
        (conf / "belt.toml").symlink_to(self.machine / "config.toml")

    def rendered_env(self, where: Path) -> dict[str, str]:
        """Ask the real mise for the environment it renders in `where`.

        `mise env`, not a task: what `mise exec` and an activated shell
        see.

        Returns:
            `mise env --json`, decoded.

        """
        done = run([support.tool("mise"), "env", "--json"], where, self.env())
        assert done.returncode == 0, done.stderr.decode()
        loaded = decoded.as_object(decoded.load_json(done.stdout), "mise env")
        return {k: decoded.as_str(v, k) for k, v in loaded.items()}

    def rendered(self, where: Path) -> str | None:
        """Ask the real mise for ORG_BELT_DIR in `where`.

        Returns:
            Its value; None when no config defines it.

        """
        return self.rendered_env(where).get("ORG_BELT_DIR")

    def assert_defined_empty(self) -> None:
        """Assert the belt's line is loaded in the repository and renders empty."""
        found = self.rendered(self.repo)
        assert found is not None
        assert not found

    def assert_answers(self, belt: Path | None, where: Path | None = None) -> None:
        """Assert mise, run in `where` (the repository), renders `belt`.

        None is no belt: the value empty, or no config defining it.
        """
        assert (self.rendered(where or self.repo) or None) == (
            str(belt) if belt else None
        )


@pytest.fixture
def planted(tmp_path: Path, env: support.Env) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env)


def test_the_canons_tree_wins_over_all_three(planted: Planted) -> None:
    """MISE_GLOBAL_CONFIG_FILE, a link and a machine belt: the tree answers.

    The canon's tree states itself unconditionally (#2236).
    """
    own = planted.own_tree()
    planted.link(str(planted.cache / "config.toml"), stated=False)
    planted.machine_link()
    planted.global_file = str(planted.ci / "config.toml")
    planted.assert_answers(own)


def test_the_canons_own_file_wins_over_the_ci_carrier(planted: Planted) -> None:
    """The canon's checkout under CI's file: its own tree answers (#2236).

    From the top and from below it, so another tree's belt named by
    MISE_GLOBAL_CONFIG_FILE answers no task here.
    """
    own = planted.own_tree()
    planted.global_file = str(planted.ci / "config.toml")
    planted.assert_answers(own)
    below = planted.repo / "src"
    below.mkdir()
    planted.assert_answers(own, below)


def test_the_ci_carrier_wins_over_a_link(planted: Planted) -> None:
    """A clone under CI: the file CI names answers, not the clone's belt."""
    planted.link(str(planted.cache / "config.toml"))
    planted.machine_link()
    planted.global_file = str(planted.ci / "config.toml")
    planted.assert_answers(planted.ci)


def test_the_canons_tree_states_its_own_belt(planted: Planted) -> None:
    """The canon's checkout alone: its tracked statement answers."""
    own = planted.own_tree()
    planted.assert_answers(own)
    below = planted.repo / "src"
    below.mkdir()
    planted.assert_answers(own, below)


def test_the_canons_tree_derives_everything_under_mise_env(
    planted: Planted,
) -> None:
    """`mise env`, not a task, at the top and below it: all four are set.

    The statement must exist before the belt's `[env]` derives
    ORG_CANON_DIR, ORG_PYTHON and BASH_ENV from it. Red at 770c8ee0,
    whose statement was the root mise.toml, which mise reads after
    mise/config.toml: ORG_BELT_DIR was set and the other three empty.
    """
    planted.own_tree()
    belt = planted.repo / "mise"
    (belt / "config.toml").write_text(derived_config())
    python = planted.tmp / "mise-data" / "installs" / "python" / PYTHON / "bin"
    python.mkdir(parents=True)
    (python / "python3").write_text("#!/bin/sh\n")
    (python / "python3").chmod(0o755)
    planted.unset_python = True
    want = {
        "ORG_BELT_DIR": str(belt),
        "ORG_CANON_DIR": str(planted.repo),
        "ORG_PYTHON": str(python / "python3"),
        "BASH_ENV": str(belt / "findings.sh"),
    }
    below = planted.repo / "src"
    below.mkdir()
    for where in (planted.repo, below):
        rendered = planted.rendered_env(where)
        assert {k: rendered.get(k) for k in want} == want, where


def test_the_canons_tree_wins_over_a_link(planted: Planted) -> None:
    """The canon's own tree, with a link and a machine belt present.

    The hook writes nothing in the canon (it pins no canon), so the
    link has no statement of its own: the canon's tracked one answers.
    """
    own = planted.own_tree()
    planted.link(str(planted.cache / "config.toml"), stated=False)
    planted.machine_link()
    planted.assert_answers(own)


def test_the_link_answers_with_a_machine_belt_present(planted: Planted) -> None:
    """A consumer's stated link to its pin's cache tree, machine belt present."""
    planted.link(str(planted.cache / "config.toml"))
    planted.machine_link()
    planted.assert_answers(planted.cache)


def test_the_link_answers_from_a_subdirectory(planted: Planted) -> None:
    """Invoked below the top: the clone's statement still answers."""
    planted.link(str(planted.cache / "config.toml"))
    below = planted.repo / "src" / "it's here"
    below.mkdir(parents=True)
    planted.assert_answers(planted.cache, below)


def test_a_machine_belt_is_not_followed(planted: Planted) -> None:
    """No link: the machine belt loads, states nothing, answers nothing (#1739).

    It is the case a lookup following `config_root`'s conf.d link would
    answer: loaded from the machine's conf.d, that is the machine belt.
    """
    planted.machine_link()
    planted.assert_defined_empty()


def test_a_relative_link_is_read_from_its_own_directory(planted: Planted) -> None:
    """A link written relative loads from conf.d, and its statement answers."""
    planted.link(
        os.path.relpath(
            planted.cache / "config.toml", planted.repo / ".config/mise/conf.d"
        )
    )
    planted.assert_answers(planted.cache)


def test_a_link_to_a_tree_that_is_no_belt_answers_nothing(planted: Planted) -> None:
    """A link to a config that is no belt, unstated: no belt, machine unread."""
    other = planted.tmp / "other"
    other.mkdir()
    (other / "config.toml").write_text("[tools]\n")
    planted.link(str(other / "config.toml"), stated=False)
    planted.machine_link()
    planted.assert_answers(None)


def test_a_link_with_no_statement_is_empty_and_exit_zero(planted: Planted) -> None:
    """The belt loaded with nothing stated: empty, and mise exits 0 (#569)."""
    planted.link(str(planted.cache / "config.toml"), stated=False)
    planted.assert_defined_empty()


def test_no_carrier_is_empty_and_exit_zero(planted: Planted) -> None:
    """Nothing anywhere: no value, and mise exits 0 (#569)."""
    planted.assert_answers(None)


def test_no_git_gives_the_right_value(planted: Planted) -> None:
    """Without git on PATH (Renovate's container): the statement answers."""
    planted.link(str(planted.cache / "config.toml"))
    planted.machine_link()
    bare = planted.tmp / "bin"
    bare.mkdir()
    sh = support.tool("sh")
    (bare / "sh").symlink_to(sh)
    planted.path = str(bare)
    planted.assert_answers(planted.cache)


class UnderAHook(Planted):
    """The same question with git's own variables exported (#1744).

    git hands a hook GIT_DIR, and in a linked worktree no GIT_WORK_TREE
    beside it; the answer must not depend on either.
    """

    def worktree(self) -> Path:
        """Add a linked worktree with its own stated link, as a lane has.

        Returns:
            The worktree.

        """
        run(
            ["git", "commit", "-q", "--allow-empty", "-m", "c"],
            self.repo,
            self.env(),
            check=True,
        )
        tree = self.tmp / "lane"
        argv = ["git", "worktree", "add", "-q", str(tree)]
        run(argv, self.repo, self.env(), check=True)
        self.link(str(self.cache / "config.toml"), tree)
        return tree

    def hook_git_dir(self, tree: Path) -> str:
        """Name the git directory a hook in that worktree is handed.

        Returns:
            The worktree's own git directory, absolute.

        """
        done = run(
            ["git", "rev-parse", "--absolute-git-dir"],
            tree,
            self.env(),
            check=True,
        )
        return done.stdout.decode().strip()


@pytest.fixture
def under_a_hook(tmp_path: Path, env: support.Env) -> UnderAHook:
    """Give each row its own UnderAHook.

    Returns:
        The row's UnderAHook.

    """
    return UnderAHook(tmp_path, env=env)


def test_a_hook_in_a_linked_worktree_reads_its_statement(
    under_a_hook: UnderAHook,
) -> None:
    """GIT_DIR with no work tree, as git hands a hook there (#1744)."""
    tree = under_a_hook.worktree()
    under_a_hook.machine_link()
    under_a_hook.git_vars = {"GIT_DIR": under_a_hook.hook_git_dir(tree)}
    under_a_hook.assert_answers(under_a_hook.cache, tree)


def test_a_hook_that_names_its_work_tree_reads_its_statement(
    under_a_hook: UnderAHook,
) -> None:
    """GIT_DIR and GIT_WORK_TREE both exported: the same answer."""
    tree = under_a_hook.worktree()
    under_a_hook.machine_link()
    under_a_hook.git_vars = {
        "GIT_DIR": under_a_hook.hook_git_dir(tree),
        "GIT_WORK_TREE": str(tree),
    }
    under_a_hook.assert_answers(under_a_hook.cache, tree)


def test_a_hook_with_its_own_index_reads_its_statement(
    under_a_hook: UnderAHook,
) -> None:
    """GIT_INDEX_FILE beside GIT_DIR, as a commit hook is handed."""
    tree = under_a_hook.worktree()
    under_a_hook.machine_link()
    git_dir = under_a_hook.hook_git_dir(tree)
    under_a_hook.git_vars = {"GIT_DIR": git_dir, "GIT_INDEX_FILE": f"{git_dir}/index"}
    under_a_hook.assert_answers(under_a_hook.cache, tree)


def test_a_foreign_git_dir_does_not_move_the_canon_tree(
    under_a_hook: UnderAHook,
) -> None:
    """The canon's tree under a hook: its own statement still answers."""
    own = under_a_hook.own_tree()
    under_a_hook.machine_link()
    under_a_hook.git_vars = {"GIT_DIR": str(under_a_hook.repo / ".git")}
    under_a_hook.assert_answers(own)
