"""Tests for tests/support's shared helpers and the law's readers (#1514).

The helper: a variable the suite's process carries reaches a fixture
only if INHERITED or a named tool extension names it; a row's override
always does, and the home is the row's or the suite's. A tool is found
on the search path as an absolute path, its link kept, and a missing
one is red by name; a git-only path starts git and nothing else; the
`rustc` stand-in answers for its toolchain. The law's readers, each on
planted source: every way to build an environment, start a process,
copy the caller's environment, plant a tree or ask git for a plain
listing is found, and what the law allows is not. The rows that need
the canon's tree (the environment's whole allow list, task files,
`config_lines`, `tracked`, CANON, `source`, the planters, and the law
over the tracked test files) are tests/repo/test_support.py's.
"""

import contextlib
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.support import shared as support
from tests.support.laws import (
    PLANTED,
    Environments,
    copies,
    plain_listings,
    plants_from_tree,
)

if TYPE_CHECKING:
    from collections.abc import Generator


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


@contextlib.contextmanager
def on_path(path: str) -> Generator[None]:
    """Replace the suite's PATH for one block, through pytest's monkeypatch.

    Yields:
        Nothing: the block runs with PATH set, restored after it.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("PATH", path)
        yield


class Tool:
    """support.tool and support.optional_tool (#1684)."""

    def __init__(self, tmp_path: Path) -> None:
        """Set up the rows' state."""
        self.set_up_tmp(tmp_path)
        self.set_up_test_tool(tmp_path)

    def set_up_tmp(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def set_up_test_tool(self, tmp_path: Path) -> None:
        """Plant a directory holding one executable, `planted-tool`."""
        self.bin = tmp_path
        (self.bin / "planted-tool").write_text("#!/bin/sh\n")
        (self.bin / "planted-tool").chmod(0o755)


@pytest.fixture
def tool_state(tmp_path: Path) -> Tool:
    """Give each row its own Tool.

    Returns:
        The row's Tool.

    """
    return Tool(tmp_path)


def test_a_present_tool_is_its_absolute_path(tool_state: Tool) -> None:
    """Found on PATH, the path is absolute."""
    with on_path(str(tool_state.bin)):
        found = support.tool("planted-tool")
    assert str(tool_state.bin / "planted-tool") == found
    assert Path(found).is_absolute()


def test_a_relative_path_entry_still_gives_an_absolute_path(tool_state: Tool) -> None:
    """A relative PATH entry is made absolute and normal, never resolved."""
    with on_path(os.path.relpath(tool_state.bin)):
        found = support.tool("planted-tool")
    assert str(tool_state.bin / "planted-tool") == found


def test_a_link_is_not_resolved(tool_state: Tool) -> None:
    """A mise shim is a link that dispatches on its own name."""
    shims = Path(tempfile.mkdtemp(dir=tool_state.tmp)).resolve()
    (shims / "shim").symlink_to(tool_state.bin / "planted-tool")
    assert str(shims / "shim") == support.tool("shim", path=str(shims))


def test_a_missing_tool_is_red_by_name(tool_state: Tool) -> None:
    """The message names the tool, where it looked, and the remedy."""
    with (
        on_path(str(tool_state.bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("no-such-tool")
    assert str(raised.value) == (
        "support.tool: no-such-tool is not on PATH;"
        " the belt provides it: run mise install"
    )


def test_the_search_path_is_honoured(tool_state: Tool) -> None:
    """`path=` is searched instead of the suite's PATH, both ways."""
    empty = Path(tempfile.mkdtemp(dir=tool_state.tmp)).resolve()
    with on_path(str(empty)):
        found = support.tool("planted-tool", path=str(tool_state.bin))
    assert str(tool_state.bin / "planted-tool") == found
    with (
        on_path(str(tool_state.bin)),
        pytest.raises(support.MissingToolError) as raised,
    ):
        support.tool("planted-tool", path=str(empty))
    assert f"the search path {str(empty)!r}" in str(raised.value)


def test_an_optional_tool_is_none_when_absent(tool_state: Tool) -> None:
    """Absence is the row's decision: None, never a raise."""
    with on_path(str(tool_state.bin)):
        assert support.optional_tool("no-such-tool") is None
        assert str(tool_state.bin / "planted-tool") == support.optional_tool(
            "planted-tool"
        )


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


class Rustc:
    """support.rustc prints support.rustc_verbose (#1877)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@pytest.fixture
def rustc_state(tmp_path: Path) -> Rustc:
    """Give each row its own Rustc.

    Returns:
        The row's Rustc.

    """
    return Rustc(tmp_path)


def test_the_stand_in_prints_the_text_for_its_toolchain(
    rustc_state: Rustc, env: support.Env, rustc: support.Rustc
) -> None:
    """Unset is `stable`; RUSTUP_TOOLCHAIN names the release."""
    bin_dir = Path(tempfile.mkdtemp(dir=rustc_state.tmp)).resolve()
    stub = str(rustc(bin_dir))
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


def test_each_way_to_build_an_environment_is_judged() -> None:
    """Planted: hand-built environments refused by line; derived ones pass."""
    head = "import subprocess\n"
    refused = {
        "display": head + 'subprocess.run(a, env={"PATH": p})\n',
        "dict()": head + "subprocess.run(a, env=dict(PATH=p))\n",
        "a name": head + 'e = {"PATH": p}\nsubprocess.run(a, env=e)\n',
        "an attribute": head
        + 'self.env = {"A": "1"}\nsubprocess.run(a, env=self.env)\n',
        "an untyped env parameter": head
        + "def test_x(env) -> None:\n    subprocess.run(a, env=env(A='1'))\n",
        "a wrapper's parameter": head
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + 'run({"PATH": p})\n',
        "os.exec": (
            "import os\nos.execve(p, a, {'PATH': p})\nos.execvpe(p, a, env={})\n"
        ),
    }
    lines = {
        "display": [2],
        "dict()": [2],
        "a name": [3],
        "an attribute": [3],
        "an untyped env parameter": [3],
        "a wrapper's parameter": [4],
        "os.exec": [2, 3],
    }
    for name, source in refused.items():
        assert lines[name] == Environments(source).built_by_hand()

    allowed = {
        "the call": head + "subprocess.run(a, env=support.environment(A='1'))\n",
        "extended": head
        + "subprocess.run(a, env=support.environment() | {'A': '1'})\n",
        "spread": head + "subprocess.run(a, env={**support.environment(), 'A': '1'})\n",
        "a name, then edited": head
        + "e = support.environment()\ne.pop('A', None)\nsubprocess.run(a, env=e)\n",
        "a wrapper": head
        + "def clean():\n    return support.environment(A='1')\n"
        + "subprocess.run(a, env=clean())\n",
        "an alias": head + "h = support.environment\nsubprocess.run(a, env=h())\n",
        "a filter": head
        + "e = {k: v for k, v in support.environment().items() if k}\n"
        + "subprocess.run(a, env=e)\n",
        "a wrapper's parameter": head
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + "run(support.environment())\n",
        "no env": head + "subprocess.run(a)\n",
        "not a process": "f(env={'A': '1'})\n",
        "the fixture": head
        + "def test_x(env: support.Env) -> None:\n"
        + "    subprocess.run(a, env=env(A='1') | {'B': '2'})\n",
        "a state's builder": head
        + "def run(self) -> None:\n    subprocess.run(a, env=self.make_env())\n",
        "a parameter named as a class's field": head
        + "class Row:\n    env: dict[str, str] = {}\n"
        + "def run(env):\n    subprocess.run(a, env=env)\n"
        + "run(support.environment())\n",
    }
    for source in allowed.values():
        assert Environments(source).built_by_hand() == []


def test_every_spelling_of_a_process_start_is_judged() -> None:
    """Planted: each import form and each starter, refused at its line."""
    hand = "{'PATH': p}"
    refused = {
        "import as": f"import subprocess as sp\nsp.run(a, env={hand})\n",
        "from import": f"from subprocess import run\nrun(a, env={hand})\n",
        "from import as": (
            f"from subprocess import Popen as Spawn\nSpawn(a, env={hand})\n"
        ),
        "os as": f"import os as o\no.execve(p, a, {hand})\n",
        "from os": f"from os import execve\nexecve(p, a, {hand})\n",
        "posix_spawn": f"import os\nos.posix_spawn(p, a, {hand})\n",
        "posix_spawnp env=": f"import os\nos.posix_spawnp(p, a, env={hand})\n",
        "asyncio exec": (
            f"import asyncio\nasyncio.create_subprocess_exec(p, env={hand})\n"
        ),
        "asyncio shell": (
            f"from asyncio import create_subprocess_shell as sh\nsh(p, env={hand})\n"
        ),
        "conditional": (
            "import subprocess\n"
            f"subprocess.run(a, env=support.environment() if c else {hand})\n"
        ),
    }
    for source in refused.values():
        assert Environments(source).built_by_hand() == [2]
    allowed = {
        "import as": "import subprocess as sp\nsp.run(a, env=support.environment())\n",
        "posix_spawn": "import os\nos.posix_spawn(p, a, support.environment())\n",
        "a local run": "def run(a, env):\n    pass\nrun(a, env={'A': '1'})\n",
    }
    for source in allowed.values():
        assert Environments(source).built_by_hand() == []


# A state built in one file, read in another through a support module.
STATE = """\
from tests.support import shared as support


class Planted:
    def __init__(self, env: support.Env) -> None:
        self.env = env(A="1")
"""
FIELD = """\
import subprocess
from dataclasses import dataclass


@dataclass
class Run:
    argv: list[str]
    environ: dict[str, str]


def test_x(env: support.Env) -> None:
    run = Run(["true"], {held})
    subprocess.run(run.argv, env=run.environ)
"""


def test_a_dataclass_field_is_judged_by_what_builds_it() -> None:
    """The field's argument at each construction: a builder, or a copy (#2706)."""
    assert Environments(FIELD.format(held="env()")).built_by_hand() == []
    assert Environments(FIELD.format(held="dict(os.environ)")).built_by_hand() == [13]


def test_an_attribute_set_in_a_support_module_is_followed() -> None:
    """`planted.env`, set in the imported class from the `env` fixture (#2706)."""
    row = (
        "import subprocess\n"
        "from tests.support.state import Planted\n"
        "def test_x(planted: Planted) -> None:\n"
        "    subprocess.run(['true'], env=planted.env)\n"
    )

    def sources(name: str) -> str | None:
        return STATE if name == "tests.support.state" else None

    assert Environments(row, sources).built_by_hand() == []
    copied = STATE.replace('env(A="1")', "dict(os.environ)")
    assert Environments(row, lambda _: copied).built_by_hand() == [4]


def test_an_attribute_bound_nowhere_is_refused() -> None:
    """No class binds it and no module is read: built by hand, by its line."""
    row = "import subprocess\nsubprocess.run(['true'], env=planted.env)\n"
    assert Environments(row).built_by_hand() == [2]


def test_every_spelling_of_a_copy_is_found() -> None:
    """Planted: each way to read the environment whole, at its line."""
    planted = {
        "display": "import os\nenv = {**os.environ}\n",
        "multi-line display": (
            "import os\nenv = {\n    **os.environ,\n    'A': '1',\n}\n"
        ),
        "spaced display": "import os\nenv = { **os.environ }\n",
        "dict(env)": "import os\nenv = dict(os.environ)\n",
        "dict(**env)": "import os\nenv = dict(**os.environ)\n",
        "copy": "import os\nenv = os.environ.copy()\n",
        "items": "import os\nenv = dict(os.environ.items())\n",
        "keys": "import os\nnames = list(os.environ.keys())\n",
        "values": "import os\nvals = list(os.environ.values())\n",
        "or": "import os\nenv = os.environ | {'A': '1'}\n",
        "or, no space": "import os\nenv = os.environ|{'A': '1'}\n",
        "or, right": "import os\nenv = {'A': '1'} | os.environ\n",
        "or-assign": "import os\nenv = {}\nenv |= os.environ\n",
        "update": "import os\nenv = {}\nenv.update(os.environ)\n",
        "update **": "import os\nenv = {}\nenv.update(**os.environ)\n",
        "comprehension": (
            "import os\nenv = {k: v for k, v in\n    os.environ.items()}\n"
        ),
        "comprehension over keys": "import os\nenv = {k: 1 for k in os.environ}\n",
        "for": "import os\nenv = {}\nfor k in os.environ:\n    env[k] = 1\n",
        "from os import environ": "from os import environ\nenv = {**environ}\n",
        "from os import environ as e": (
            "from os import environ as e\nenv = e.copy()\n"
        ),
        "import os as x": "import os as x\nenv = dict(x.environ)\n",
        "name = os.environ": "import os\nsrc = os.environ\nenv = {**src}\n",
    }
    lines = {
        "display": [2],
        "multi-line display": [2],
        "spaced display": [2],
        "dict(env)": [2],
        "dict(**env)": [2],
        "copy": [2],
        "items": [2],
        "keys": [2],
        "values": [2],
        "or": [2],
        "or, no space": [2],
        "or, right": [2],
        "or-assign": [3],
        "update": [3],
        "update **": [3],
        "comprehension": [3],
        "comprehension over keys": [2],
        "for": [3],
        "from os import environ": [2],
        "from os import environ as e": [2],
        "import os as x": [2],
        "name = os.environ": [3],
    }
    for name, source in planted.items():
        assert lines[name] == copies(source)


def test_a_single_read_is_not_a_copy() -> None:
    """One variable, or a replacement of the whole, is allowed."""
    allowed = {
        "key": "import os\nx = os.environ['A']\n",
        "get": "import os\nx = os.environ.get('A', '')\n",
        "in": "import os\nx = 'A' in os.environ\n",
        "patch.dict": (
            "import os\nfrom unittest import mock\n"
            "with mock.patch.dict(os.environ, env, clear=True):\n    pass\n"
        ),
        "set one": "import os\nos.environ['A'] = '1'\n",
    }
    for source in allowed.values():
        assert copies(source) == []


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
