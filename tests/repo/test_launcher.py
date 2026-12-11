"""The launcher run as a process (#2177).

Only a real process shows that the tree is the application (#2743),
that `-I` keeps a planted `belt` out, and that a command's status
reaches the shell; and the venv command's file is read from the tree.
The launcher's in-process rows are tests/unit/test_launcher.py's.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from belt import launcher
from belt.testing import property_runner
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.launcher import REFUSED_STATUS, TYPES_REFUSED, USAGE

if TYPE_CHECKING:
    from pathlib import Path

PYTHON = os.environ.get("ORG_PYTHON") or sys.executable
# A command module planted in a tree: its own words and status, so only
# that tree's package can be the one that answered.
PLANTED_COMMAND = (
    f"def main(argv):\n    print('planted', argv)\n    return {REFUSED_STATUS}\n"
)


def run(
    *argv: str, make_env: support.Env, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run the launcher as the call sites do.

    Returns:
        The finished process.

    """
    return subprocess.run(
        [PYTHON, "-I", str(repo_support.CANON), *argv],
        env=make_env(**env),
        capture_output=True,
        text=True,
    )


def test_the_tree_is_the_application(
    tmp_path: Path, belt: repo_support.Belt, env: support.Env
) -> None:
    """`-I <tree> <command>`: the tree's own package answers (#2743).

    The planted tree's `testing-adoption` is a stand-in, so its words
    and status are the tree's, not the canon's.
    """
    tree = belt(
        tmp_path / "tree", stubs={"belt/testing_adoption.py": PLANTED_COMMAND}
    ).parent
    done = subprocess.run(
        [PYTHON, "-I", str(tree), "testing-adoption", "x"],
        env=env(),
        capture_output=True,
        text=True,
    )
    assert (done.stdout, done.stderr) == ("planted ['x']\n", "")
    assert done.returncode == REFUSED_STATUS


def test_the_package_is_no_application(
    tmp_path: Path, belt: repo_support.Belt, env: support.Env
) -> None:
    """`-I <tree>/belt`: Python's own refusal, one way to start the belt."""
    package = belt(tmp_path / "tree").parent / "belt"
    done = subprocess.run(
        [PYTHON, "-I", str(package), "testing-adoption"],
        env=env(),
        capture_output=True,
        text=True,
    )
    said = f"{PYTHON}: can't find '__main__' module in {str(package)!r}\n"
    assert (done.stdout, done.stderr) == ("", said)
    assert done.returncode == 1


def test_a_planted_belt_on_pythonpath_never_answers(
    tmp_path: Path, env: support.Env
) -> None:
    """-I: a `belt` package on PYTHONPATH is not the one that runs."""
    planted = tmp_path / "belt"
    planted.mkdir()
    (planted / "__init__.py").write_text("")
    (planted / "testing_adoption.py").write_text(
        "def main(argv):\n    print('planted')\n    return 0\n"
    )
    done = run(
        "testing-adoption", "--no-such-flag", PYTHONPATH=str(tmp_path), make_env=env
    )
    assert "planted" not in done.stdout
    assert done.stderr == (
        "usage: belt testing-adoption [-h]\n"
        "belt testing-adoption: error: unrecognized arguments: --no-such-flag\n"
    )
    assert done.returncode == support.USAGE


def test_an_unknown_command_exits_2_with_its_message(env: support.Env) -> None:
    """A name no module has: 2, the usage line."""
    done = run("no-such-command", make_env=env)
    assert done.returncode == support.USAGE
    assert done.stderr == (f"{USAGE}belt: error: unknown command 'no-such-command'\n")
    assert not done.stdout


def test_a_commands_status_reaches_the_shell(env: support.Env) -> None:
    """`python-types` with a flag it lacks is its usage error, 2, through the shell."""
    done = subprocess.run(
        [
            "bash",
            "-c",
            (
                f'"{PYTHON}" -I "{repo_support.CANON}" python-types --no-such-flag;'
                ' echo "status $?"'
            ),
        ],
        env=env(),
        capture_output=True,
        text=True,
    )
    assert done.stdout == "status 2\n"
    assert done.stderr == TYPES_REFUSED


def test_a_venv_command_is_found_in_belt_testing() -> None:
    """`property-runner` is one command name from its testing package (#2229)."""
    assert launcher.found("property-runner") is property_runner
    assert repo_support.command_module("property-runner") == (
        repo_support.PACKAGE / "testing" / "property_runner.py"
    )
