"""Tests for tests/repo/support.py and the law it holds the suite to (#1514).

The helper: the environment a fixture is given carries only what
INHERITED names and what the helper sets, ORG_CANON_DIR among them.
A task file runs under bash with the finding writer (#1934, #2189);
`config_lines` reads each key's whole line; its reader names the files
a checkout tracks (#1618), and an empty listing is red. Its CANON is
the repository git names for the directory tests/repo/support.py sits in, a
decoy's GIT_DIR in force or not (#2199, #2696); `source` reads a canon
file from git's index. The belt and canon planters link every tracked
file and stub only what a row names. The law: no test file in the
suite's discovery root builds a fixture's environment by copying the
caller's or by hand, plants the belt or the canon itself, or asks git
for a plain listing of what a tree tracks instead of calling
repo_support.tracked (#1618). The environment's other rows, the tool
lookups, the stand-ins and the law's own readers, each on planted
source, are tests/unit/test_support.py's.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from belt import decoded
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.laws import (
    PLANTED,
    Environments,
    copies,
    git,
    plain_listings,
    plants_from_tree,
)

CANON = repo_support.CANON

# The suite's one discovery root (#2177).
ROOTS = ("tests",)


def source_text(path: str) -> str:
    """Read a tracked file of the canon.

    Returns:
        The file's text.

    """
    return (CANON / path).read_text()


def support_module(name: str) -> str | None:
    """Read a tests/support module of the canon by its dotted name.

    Returns:
        Its text, or None for a name that is no such module.

    """
    path = CANON / f"{name.replace('.', '/')}.py"
    return path.read_text() if path.is_file() else None


def listed_test_files() -> list[str]:
    """Name every test file under the discovery root, in both suites.

    git's default pathspec lets `*` cross a slash, so `tests/*/test_*.py`
    reaches every depth of `tests/unit/` and `tests/repo/`.

    Returns:
        Their paths, relative to the canon.

    """
    return repo_support.tracked(
        CANON,
        *(f"{r}/*/test_*.py" for r in ROOTS),
        *(f"{r}/*/prop_*.py" for r in ROOTS),
    )


# Excepted by name: the helpers themselves, and this file's two halves,
# which plant and name the spellings it looks for.
EXCEPTED = frozenset({
    "tests/support/shared.py",
    "tests/repo/support.py",
    "tests/repo/test_support.py",
    "tests/unit/test_support.py",
})


def test_only_the_allow_list_is_inherited(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """Every inherited name is INHERITED's, or one the helper sets."""
    set_here = {
        "HOME",
        "ORG_CANON_DIR",
        "GIT_EDITOR",
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    }
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env()
    extra = set(environ) - set(support.INHERITED) - set_here
    assert extra == set()


def test_a_task_file_runs_under_bash_and_the_writer(
    task_run: repo_support.TaskRunner,
) -> None:
    """task_run: bash and the task's file, the task's name, the writer."""
    writer = repo_support.CANON / "mise" / "findings.sh"
    run = task_run("lint:dco")
    assert run.env == {"MISE_TASK_NAME": "lint:dco", "BASH_ENV": str(writer)}
    bash: str = support.tool("bash")
    file = repo_support.MISE / "tasks" / "lint" / "dco"
    assert [bash, str(file)] == run.argv
    assert writer.is_file()
    assert file.is_file()


def test_a_group_task_runs_its_default_file(task_run: repo_support.TaskRunner) -> None:
    """`ci` is also a group: its file is `ci/_default` (#2189)."""
    assert task_run("ci").argv[-1] == str(
        repo_support.MISE / "tasks" / "ci" / "_default"
    )


def test_edited_source_runs_from_a_file_of_its_own(
    task_run: repo_support.TaskRunner,
) -> None:
    """A row's own text is written to an executable file, never the belt's."""
    run = task_run("lint:dco", "#!/usr/bin/env bash\ntrue\n")
    path = Path(run.argv[-1])
    assert path != repo_support.MISE / "tasks" / "lint" / "dco"
    assert path.read_text() == "#!/usr/bin/env bash\ntrue\n"
    assert path.stat().st_mode & 0o111


def test_config_lines_are_each_keys_whole_line(tmp_path: Path) -> None:
    """Each key to its one line, as the file holds it."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\nA = "é"\nB = 1\n[other]\nC = 2\n')
    lines = repo_support.config_lines(config, "env", "A", "B")
    assert lines == {"A": 'A = "é"', "B": "B = 1"}


def test_a_key_on_no_line_is_red_by_name(tmp_path: Path) -> None:
    """A key the table does not hold on a line of its own is never planted."""
    config = tmp_path / "config.toml"
    config.write_text("[env]\nA = 1\n")
    with pytest.raises(AssertionError) as raised:
        repo_support.config_lines(config, "env", "A", "B")
    assert str(raised.value) == "config.toml holds 0 `B = ` lines, not one"


def test_a_value_split_over_lines_is_the_loaders_refusal(tmp_path: Path) -> None:
    """The first line of a split value is no document: never planted half."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\nA = [\n  "x",\n]\n')
    with pytest.raises(decoded.UndecodableError) as raised:
        repo_support.config_lines(config, "env", "A")
    with pytest.raises(decoded.UndecodableError) as loader:
        decoded.load_toml(b"A = [")
    assert str(raised.value) == str(loader.value)


def test_a_line_that_is_not_the_tables_value_is_red_by_name(tmp_path: Path) -> None:
    """The one `A = ` line is another table's: not the value the table holds."""
    config = tmp_path / "config.toml"
    config.write_text('[env]\n"A" = 2\n[other]\nA = 1\n')
    with pytest.raises(AssertionError) as raised:
        repo_support.config_lines(config, "env", "A")
    assert str(raised.value) == "the `A = ` line of config.toml is not the whole value"


class Tracked:
    """repo_support.tracked, in a checkout (#1618)."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Plant a repository with tracked files in and out of `vendor/`."""
        self.make_env = env
        self.root = tmp_path
        for name in ("a.py", "pkg/b.py", "pkg/c.sh", "vendor/v.py", "d.py"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("x\n")
        self.git("init", "-q")
        self.git("add", ".")

    def git(self, *args: str) -> None:
        """Run git in the planted repository."""
        subprocess.run(["git", *args], cwd=self.root, env=self.make_env(), check=True)


@pytest.fixture
def tracked_state(tmp_path: Path, env: support.Env) -> Tracked:
    """Give each row its own Tracked.

    Returns:
        The row's Tracked.

    """
    return Tracked(tmp_path, env=env)


def test_a_checkout_lists_what_git_tracks(tracked_state: Tracked) -> None:
    """The pathspecs select from the tracked files, excludes kept."""
    specs = (":!vendor/**", "*.py", "*.sh")
    assert repo_support.tracked(tracked_state.root, *specs) == [
        "a.py",
        "d.py",
        "pkg/b.py",
        "pkg/c.sh",
    ]


def test_an_empty_listing_is_red_by_name(tracked_state: Tracked) -> None:
    """Files asked for and none listed is never a pass."""
    with pytest.raises(RuntimeError) as raised:
        repo_support.tracked(tracked_state.root, "*.rs")
    assert str(raised.value) == (
        f"repo_support.tracked: git lists no tracked file under {tracked_state.root} "
        "for ['*.rs']"
    )


# Import the planted copy ahead of the suite's own tests package, the
# belt beside it, and print what it named.
IMPORT_COPY = (
    "import sys; sys.path[:0] = sys.argv[1:];"
    " from tests.repo import support as repo_support;"
    " print(repo_support.CANON); print(repo_support.MISE)"
)


def imported_copy(tests: Path, env: support.Env, **overrides: str) -> str:
    """Import a copy of the support modules planted in `tests`, wherever.

    The copy is imported in a process of its own, ahead of the suite's
    own `tests` package, under the row's overrides.

    Returns:
        What the import printed: its CANON and MISE, or its error.

    """
    for package in (tests, tests / "repo"):
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("")
    for name in ("support/__init__.py", "support/shared.py", "repo/support.py"):
        (tests / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(repo_support.CANON / "tests" / name, tests / name)
    ran = subprocess.run(
        [sys.executable, "-I", "-c", IMPORT_COPY, str(tests.parent), str(CANON)],
        env=env(**overrides),
        capture_output=True,
        text=True,
    )
    return ran.stdout + ran.stderr


def test_canon_is_the_repository_around_it_whatever_git_dir_names(
    tmp_path: Path, track: support.Track, env: support.Env
) -> None:
    """Untracked in a repository, with GIT_DIR at another: CANON is the first."""
    repo, other = tmp_path / "repo", tmp_path / "other"
    for tree in (repo, other):
        tree.mkdir()
        (tree / "README.md").write_text("A tree.\n")
        track(tree)
    said = imported_copy(repo / "nested" / "tests", env, GIT_DIR=str(other / ".git"))
    top = repo.resolve()
    assert said == f"{top}\n{top / 'mise'}\n"


def test_canon_in_no_repository_is_red_by_name(
    tmp_path: Path, env: support.Env
) -> None:
    """A copy in no repository names repo_support.CANON and the directory."""
    tests = tmp_path / "tests"
    said = imported_copy(tests, env)
    assert (
        "RuntimeError: repo_support.CANON:"
        f" {(tests / 'repo').resolve()} is in no git repository: " in said
    )


class Belt:
    """support.belt and support.canon (#1714)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give each row a scratch directory."""
        self.tmp = tmp_path


@pytest.fixture
def belt_state(tmp_path: Path) -> Belt:
    """Give each row its own Belt.

    Returns:
        The row's Belt.

    """
    return Belt(tmp_path)


def test_every_tracked_belt_file_is_a_link_to_it(
    belt_state: Belt, belt: repo_support.Belt
) -> None:
    """The whole belt, nothing more, each file the real one by link."""
    belt_dir = belt(belt_state.tmp / "belt")
    names = {n.removeprefix("mise/") for n in repo_support.tracked(CANON, "mise/")}
    planted = {
        str(p.relative_to(belt_dir)) for p in belt_dir.rglob("*") if not p.is_dir()
    }
    assert names == planted
    unlinked = [
        n
        for n in sorted(names)
        if not (belt_dir / n).is_symlink()
        or (belt_dir / n).resolve() != (CANON / "mise" / n).resolve()
    ]
    assert unlinked == []


def test_a_stub_replaces_its_link_and_keeps_the_mode(
    belt_state: Belt, belt: repo_support.Belt
) -> None:
    """A stub is a file of its own, executable where the real one is."""
    name = "tasks/lint/zizmor"
    real = CANON / "mise" / name
    mode = real.stat().st_mode & 0o7777
    assert mode & 0o100, f"{name} is not executable in the belt"
    belt_dir = belt(belt_state.tmp / "belt", stubs={name: "stub\n", "new.txt": "new\n"})
    assert not (belt_dir / name).is_symlink()
    assert (belt_dir / name).read_text() == "stub\n"
    assert mode == (belt_dir / name).stat().st_mode & 0o7777
    assert real.read_text() != "stub\n"
    assert (belt_dir / "new.txt").read_text() == "new\n"


def test_a_stub_never_writes_the_canon(
    belt_state: Belt, plant: repo_support.Plant
) -> None:
    """The stub is in the planted file; the canon's file is untouched (#1869)."""
    real = CANON / "mise" / "config.toml"
    before = real.read_bytes()
    dest = plant(
        belt_state.tmp / "belt", ["mise/config.toml"], {"mise/config.toml": "stub\n"}
    )
    assert dest != CANON
    assert not (dest / "mise" / "config.toml").is_symlink()
    assert (dest / "mise" / "config.toml").read_text() == "stub\n"
    assert before == real.read_bytes()


def test_a_file_added_to_the_belt_appears_unasked(
    belt_state: Belt,
    belt: repo_support.Belt,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new helper, or a new sibling a script starts, needs no row change."""
    scratch = belt_state.tmp / "canon"
    (scratch / "mise").mkdir(parents=True)
    (scratch / "mise" / "a.py").write_text("x\n")
    git(scratch, "init", "-q", env=env)
    git(scratch, "add", ".", env=env)
    monkeypatch.setattr(repo_support, "CANON", scratch)
    before = belt(belt_state.tmp / "before")
    (scratch / "mise" / "sub").mkdir()
    (scratch / "mise" / "sub" / "b.sh").write_text("x\n")
    git(scratch, "add", ".", env=env)
    after = belt(belt_state.tmp / "after")
    assert sorted(str(p.relative_to(before)) for p in before.rglob("*.*")) == ["a.py"]
    assert sorted(str(p.relative_to(after)) for p in after.rglob("*.*")) == [
        "a.py",
        "sub/b.sh",
    ]
    assert scratch / "mise" / "sub" / "b.sh" == (after / "sub" / "b.sh").readlink()


def test_a_canon_holds_mise_release_and_what_the_row_names(
    belt_state: Belt, canon: repo_support.Canon
) -> None:
    """`mise/` and `release/` always; anything else only when named."""
    tree = canon(
        belt_state.tmp / "canon",
        "security/identity.toml",
        stubs={"release/planted.py": "x\n"},
    )
    for name in (
        "belt/findings.py",
        "release/pgrx/build-root.sh",
        "security/identity.toml",
    ):
        assert CANON / name == (tree / name).readlink()
    assert not (tree / "slsa").exists()
    assert not (tree / "release" / "planted.py").is_symlink()


# No test file copies the caller's environment (#1514 item 3).
def test_no_test_file_copies_the_callers_environment() -> None:
    """Every fixture environment is built through repo_support.environment."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in copies(source_text(path))
    ]
    assert offenders == []


def test_no_test_builds_a_child_environment_by_hand() -> None:
    """Every child environment starts from repo_support.environment (#1542)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in Environments(source_text(path), support_module).built_by_hand()
    ]
    assert offenders == []


def test_no_test_file_plants_the_belt_or_canon_itself() -> None:
    """Every planted belt or canon is support.belt or support.canon (#1714)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        if path not in EXCEPTED
        for line in plants_from_tree(source_text(path))
    ]
    assert offenders == []


def test_no_test_file_asks_git_for_a_plain_listing() -> None:
    """Every listing of what a tree tracks goes through tracked (#1618)."""
    offenders = [
        f"{path}:{line}"
        for path in listed_test_files()
        for line in plain_listings(source_text(path))
    ]
    assert offenders == []
