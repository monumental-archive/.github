"""Tests for tests/support's shared helpers and the law's readers (#1514).

The helper: a variable the suite's process carries reaches a fixture
only if INHERITED or a named tool extension names it; a row's override
always does, and the home is the row's or the suite's. A mise that a row
starts writes its shims in the run's directory, never the machine's
(#3815). A tool is found on the search path as an absolute path, its
link kept, and a missing one is red by name; a git-only path starts git
and nothing else; the `rustc` stand-in answers for its toolchain. What a
machine lacks, a user that is refused or a git with an option, is red by
name (#4022). The
law's readers, each on planted source: every way to plant a tree or ask
git for a plain listing is found, and what the law allows is not. The
rows that need the canon's tree (the environment's whole allow list,
task files, `config_lines`, `tracked`, CANON, `source`, the planters,
and the law over the tracked test files) are tests/repo/test_support.py's.
"""

import contextlib
import os
import stat
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests.support import machine
from tests.support import shared as support
from tests.support.laws import (
    PLANTED,
    plain_listings,
    plants_from_tree,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from tests.support import standins

    type GitOf = Callable[[str], dict[str, str]]


# What support.environment lets through.
def test_planted_variables_do_not_reach_a_fixture(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """The job's inputs and git's own variables stay with the suite."""
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env("/fixture-home")
    reached = sorted(set(PLANTED) & set(environ))
    assert reached == []


def test_a_rows_override_reaches_the_fixture(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A row states its own input, and that wins over the suite's."""
    for name, value in PLANTED.items():
        monkeypatch.setenv(name, value)
    environ = env("/fixture-home", VERSION="2.0.0")
    assert environ["VERSION"] == "2.0.0"


def test_home_is_the_fixtures_or_the_suites(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A given home wins; without one the suite's HOME is kept."""
    monkeypatch.setenv("HOME", "/suite-home")
    assert env("/fixture-home")["HOME"] == "/fixture-home"
    assert env()["HOME"] == "/suite-home"


def test_each_tool_adds_exactly_its_names(
    monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """A tool extension adds its variables and nothing else."""
    every = {n for names in support.TOOLS.values() for n in names}
    planted = dict.fromkeys(every | set(support.INHERITED), "x")
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    base = set(env())
    for tool, names in support.TOOLS.items():
        assert set(names) - base == set(env(tools=(tool,))) - base


def test_an_unknown_tool_is_refused(env: support.Env) -> None:
    """A tool nobody measured has no extension to borrow."""
    with pytest.raises(KeyError):
        env(tools=("no-such-tool",))


@pytest.mark.parametrize("child", [False, True], ids=["the suite's own", "a child's"])
def test_mise_writes_its_shims_in_the_runs_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env, *, child: bool
) -> None:
    """Never the machine's own, which a stand-in would take over (#3815).

    mise is asked for its directories alone: `doctor` ends 1 where it has
    advice for the machine, and its answer is whole either way.
    """
    monkeypatch.setenv("MISE_OFFLINE", "1")
    done = subprocess.run(
        ["mise", "doctor", "-J"],
        cwd=tmp_path,
        env=env(MISE_OFFLINE="1") if child else os.environ,
        capture_output=True,
        check=False,
    )
    said = decoded.as_object(decoded.load_json(done.stdout), "mise doctor")
    named = decoded.as_object(said["dirs"], "dirs")
    assert named["shims"] == os.environ["MISE_SHIMS_DIR"]
    assert named["shims"] != str(decoded.as_path(named["data"], "data") / "shims")


@contextlib.contextmanager
def on_path(path: str) -> Generator[None]:
    """Replace the suite's PATH for one block, through pytest's monkeypatch.

    Yields:
        Nothing: the block runs with PATH set, restored after it.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("PATH", path)
        yield


# support.tool (#1684).
@pytest.fixture
def planted_bin(tmp_path: Path, store: standins.Store) -> Path:
    """Plant a directory holding one executable, `planted-tool`.

    Returns:
        The directory.

    """
    return store.plant(tmp_path / "bin" / "planted-tool", "#!/bin/sh\n").parent


def test_a_present_tool_is_its_absolute_path(planted_bin: Path) -> None:
    """Found on PATH, the path is absolute."""
    with on_path(str(planted_bin)):
        found = support.tool("planted-tool")
    assert str(planted_bin / "planted-tool") == found
    assert Path(found).is_absolute()


def test_a_relative_path_entry_still_gives_an_absolute_path(planted_bin: Path) -> None:
    """A relative PATH entry is made absolute and normal, never resolved."""
    with on_path(os.path.relpath(planted_bin)):
        found = support.tool("planted-tool")
    assert str(planted_bin / "planted-tool") == found


def test_a_link_is_not_resolved(planted_bin: Path, tmp_path: Path) -> None:
    """A mise shim is a link that dispatches on its own name."""
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "shim").symlink_to(planted_bin / "planted-tool")
    assert str(shims / "shim") == support.tool("shim", path=str(shims))


def test_a_missing_tool_is_red_by_name(planted_bin: Path) -> None:
    """The message names the tool, where it looked, and the remedy."""
    with (
        on_path(str(planted_bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("no-such-tool")
    assert str(raised.value) == (
        "support.tool: no-such-tool is not on PATH, and this row needs it:"
        " run mise install for a tool the belt pins, or install it"
    )


def test_the_search_path_is_honoured(planted_bin: Path, tmp_path: Path) -> None:
    """`path=` is searched instead of the suite's PATH, both ways."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with on_path(str(empty)):
        found = support.tool("planted-tool", path=str(planted_bin))
    assert str(planted_bin / "planted-tool") == found
    with (
        on_path(str(planted_bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("planted-tool", path=str(empty))
    assert f"the search path {str(empty)!r}" in str(raised.value)


def test_a_git_only_path_starts_git_and_nothing_else(tmp_path: Path) -> None:
    """The directory is made, holds the suite's git, and is the whole PATH."""
    bare = tmp_path / "bare"
    path = support.git_only(bare)
    assert path == str(bare)
    assert list(bare.iterdir()) == [bare / "git"]
    done = subprocess.run(
        ["git", "--version"], env={"PATH": path}, capture_output=True, check=True
    )
    assert done.stdout.startswith(b"git version ")


# tests/support/machine.py (#4022).
@pytest.fixture
def given(tmp_path: Path) -> Path:
    """Write a file anyone may read.

    Returns:
        The file.

    """
    path = tmp_path / "given"
    path.write_text("x")
    path.chmod(0o644)
    return path


def held(path: Path) -> int:
    """Read a path's permissions.

    Returns:
        The mode, the file's type left out.

    """
    return stat.S_IMODE(path.stat().st_mode)


def test_a_sealed_file_is_refused_to_the_row(
    given: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It has no permission left, or those named; whoever runs the suite."""
    monkeypatch.setattr(os, "geteuid", lambda: 501)
    machine.seal(given)
    assert held(given) == 0
    machine.seal(given, 0o500)
    assert held(given) == 0o500


def test_a_path_is_sealed_for_a_block_and_given_back(
    given: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No permission unless one is named, and what it had after."""
    monkeypatch.setattr(os, "geteuid", lambda: 501)
    with machine.sealed(given):
        assert held(given) == 0
    assert held(given) == 0o644
    with machine.sealed(given, 0o400):
        assert held(given) == 0o400
    assert held(given) == 0o644


def test_a_path_is_given_back_where_the_block_raises(
    given: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row's own error is what is raised."""
    monkeypatch.setattr(os, "geteuid", lambda: 501)
    with pytest.raises(LookupError, match=r"^the row's$"), machine.sealed(given):
        raise LookupError("the row's")
    assert held(given) == 0o644


def test_nothing_is_sealed_from_root(
    given: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root is refused nothing: the row is red by name, and the file untouched."""
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    said = r"^root reads every file, so this row cannot run as root$"
    with pytest.raises(machine.LackingError, match=said):
        machine.seal(given)
    with pytest.raises(machine.LackingError, match=said), machine.sealed(given):
        pytest.fail("the block ran")
    assert held(given) == 0o644


@pytest.fixture
def standing_git(tmp_path: Path, env: support.Env, store: standins.Store) -> GitOf:
    """Give a row a git of a version, which writes down how it was called.

    Returns:
        A function from what `git version` prints to the environment that has
        it, its calls to go in `calls` beside it.

    """

    def standing(version: str) -> dict[str, str]:
        text = '#!/bin/sh\n[ "$1" = version ] && echo "${SAID}" && exit\n'
        store.plant(tmp_path / "bin" / "git", f'{text}echo "$PWD $*" >> "${{CALLS}}"\n')
        return env(
            PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}",
            SAID=version,
            CALLS=str(tmp_path / "calls"),
        )

    return standing


@pytest.mark.parametrize(
    "version", ["git version 2.48.0", "git version 3.0.1 (Apple Git-1)"]
)
def test_a_worktree_is_added_with_its_link_as_named(
    version: str, tmp_path: Path, standing_git: GitOf
) -> None:
    """In the repository, by a git that has the option."""
    linked = tmp_path / "linked"
    machine.linked_worktree(
        tmp_path, linked, standing_git(version), "--no-relative-paths"
    )
    assert (tmp_path / "calls").read_text() == (
        f"{tmp_path.resolve()} worktree add -q --no-relative-paths {linked}\n"
    )


@pytest.mark.parametrize("version", ["git version 2.43.0", "no version"])
def test_a_git_that_cannot_write_a_relative_link_is_red_by_name(
    version: str, tmp_path: Path, standing_git: GitOf
) -> None:
    """The git it needs and the machine's, and no worktree is asked for."""
    with pytest.raises(machine.LackingError) as raised:
        machine.linked_worktree(
            tmp_path, tmp_path / "linked", standing_git(version), "--relative-paths"
        )
    assert str(raised.value) == (
        "git worktree add takes --relative-paths from git 2.48 on, and this row"
        f" needs it: this machine has {version}"
    )
    assert not (tmp_path / "calls").exists()


# support.rustc prints support.rustc_verbose (#1877).
def test_the_stand_in_prints_the_text_for_its_toolchain(
    tmp_path: Path, env: support.Env, rustc: support.Rustc
) -> None:
    """Unset is `stable`; RUSTUP_TOOLCHAIN names the release."""
    stub = str(rustc(tmp_path))
    rows = (("", "stable"), ("nightly-2026-07-20", "nightly-2026-07-20"))
    for given, toolchain in rows:
        environ = env()
        environ.pop("RUSTUP_TOOLCHAIN", None)
        if given:
            environ["RUSTUP_TOOLCHAIN"] = given
        done = subprocess.run(
            [stub, "-vV"], env=environ, capture_output=True, text=True, check=True
        )
        assert support.rustc_verbose(toolchain) == done.stdout


def test_every_spelling_of_a_plant_is_found() -> None:
    """Planted: each way to link or copy the tree, at its line."""
    head = "import shutil\nfrom pathlib import Path\nBELT = repo_support.MISE\n"
    planted = {
        "symlink_to": (head + "Path('x').symlink_to(BELT / 'a.py')\n", [4]),
        "hardlink_to": (head + "Path('x').hardlink_to(BELT / 'a.py')\n", [4]),
        "copy": (head + "shutil.copy(BELT / 'a.py', 'x')\n", [4]),
        "copy2": (head + "shutil.copy2(BELT / 'a.py', 'x')\n", [4]),
        "copyfile": (head + "shutil.copyfile(BELT / 'a.py', 'x')\n", [4]),
        "copytree": (head + "shutil.copytree(BELT, 'x')\n", [4]),
        "src=": (head + "shutil.copy(src=BELT / 'a', dst='x')\n", [4]),
        "os.symlink": (head + "import os\nos.symlink(BELT / 'a', 'x')\n", [5]),
        "from shutil import copy as c": (
            (
                "from shutil import copy as c\nfrom pathlib import Path\n"
                "HERE = repo_support.MISE\nc(HERE / 'a', 'x')\n"
            ),
            [4],
        ),
        "a constant": (head + "S = BELT / 'a.sh'\nshutil.copy2(S, 'x')\n", [5]),
        "a local in a row": (
            head + "def f():\n    canon = repo_support.CANON\n"
            "    shutil.copyfile(canon / 'REUSE.toml', 'x')\n",
            [6],
        ),
        "a loop over the tree": (
            head + "def f():\n    for p in BELT.iterdir():\n"
            "        Path('x').symlink_to(p)\n",
            [6],
        ),
    }
    for source, lines in planted.values():
        assert lines == plants_from_tree(source)


def test_the_fixture_and_the_tests_own_files_are_allowed() -> None:
    """The fixture's planting, a file the row wrote, a fixture, a tool."""
    head = "import shutil\nfrom pathlib import Path\nBELT = repo_support.MISE\n"
    allowed = {
        "belt": head
        + "def test_x(belt: repo_support.Belt) -> None:\n    belt('x', stubs={})\n",
        "a file the row wrote": (
            head + "def f(tmp):\n    src = tmp / 'a'\n    src.write_text('x')\n"
            "    shutil.copy(src, tmp / 'b')\n"
        ),
        "a fixture": (
            head + "DATA = BELT / 'testdata' / 'x'\nshutil.copy(DATA / 'a', 'y')\n"
        ),
        "a tool": head
        + "from tests import support\nPath('x').symlink_to(support.tool('git'))\n",
        "a local of the same name": (
            head + "def f(tmp):\n    BELT = tmp\n    shutil.copy(BELT / 'a', 'x')\n"
        ),
    }
    for source in allowed.values():
        assert plants_from_tree(source) == []


def test_each_plain_listing_is_refused_whatever_the_root() -> None:
    """Planted: the parameter that leaked, cwd=, -C, a scratch tree, a wrapper."""
    refused = {
        "a parameter": (
            "def judge(root):\n"
            '    run([GIT, "-C", str(root), "ls-files", "--", "*.py"])\n'
        ),
        "cwd": 'run([GIT, "ls-files"], cwd=CANON)\n',
        "-C": 'run([GIT, "-C", str(CANON), "ls-files", "-z", "*.sh"])\n',
        "a scratch tree": 'tree = make()\nrun([GIT, "ls-files"], cwd=tree)\n',
        "a wrapper": 'files = git(["ls-files"], linked, home)\n',
        "a name": 'argv = (GIT, "ls-files", "--full-name")\nrun(argv)\n',
    }
    lines = {"a parameter": [2], "a scratch tree": [2]}
    for name, source in refused.items():
        assert lines.get(name, [1]) == plain_listings(source)
    allowed = {
        "another question": (
            'run([GIT, "ls-files", "--others", "--modified", "--exclude-standard"])\n'
        ),
        "the index": 'run([GIT, "ls-files", "--stage", "a"])\n',
        "tracked": 'repo_support.tracked(tree, "*.py")\n',
        "text": 'X = "git ls-files"\n',
    }
    for source in allowed.values():
        assert plain_listings(source) == []
