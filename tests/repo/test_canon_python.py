"""The belt's Python as ORG_PYTHON: its install, and its refusal (#1543).

`.github/actions/canon/python.sh` is the canon action's last step: it
installs the belt's pinned, locked Python and exports its path as
ORG_PYTHON, the interpreter every helper a workflow starts runs under.
Each row plants a canon tree, copies the shipped script into the tree's
`.github/actions/canon/`, and runs it under bash with a stub `mise` first
on PATH that records how it was called.

Then the other half of the contract: every tracked shell script that
starts a helper as `"${ORG_PYTHON}"` refuses an unset or empty one by
name, never falling back to the runner's python3.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pathlib
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

CANON = repo_support.CANON
VERSION = "3.15.2"
# No apostrophe in it: bash removes one inside `${VAR:?...}`, even
# within double quotes (measured: "belt's" printed as "belts").
REFUSAL = (
    "ORG_PYTHON: unset — the belt Python (CI: the canon action; local: the belt [env])"
)

# The stub: logs each call with the environment the script gave it, then
# answers `install` with STUB_INSTALL's status and runs what `exec` is
# given after its `--` in the install, STUB_WHERE.
STUB = """#!/usr/bin/env bash
{
  echo "args: $*"
  echo "cwd: $(pwd)"
  echo "MISE_LOCKED=${MISE_LOCKED:-}"
  echo "MISE_GLOBAL_CONFIG_FILE=${MISE_GLOBAL_CONFIG_FILE:-}"
  echo "MISE_TRUSTED_CONFIG_PATHS=${MISE_TRUSTED_CONFIG_PATHS:-}"
  echo "MISE_DATA_DIR=${MISE_DATA_DIR:-}"
} >> "${STUB_LOG}"
case "$1" in
  install) exit "${STUB_INSTALL:-0}" ;;
  exec) shift 3 && PATH="${STUB_WHERE}" exec "$@" ;;
  *) exit 2 ;;
esac
"""


class InstallTheBeltsPython:
    """Each row: the planted tree and stub, and what the step did."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        canon: repo_support.Canon,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Give each row a canon tree, a stub mise and a runner's files."""
        self.plant_canon = canon
        self.make_env = env
        self.tmp = tmp_path
        self.root = self.tmp / "_actions" / "example-org" / ".github" / "v1.0.0"
        # The belt config and lock are the row's own: plant() rewrites them.
        self.plant_canon(
            self.root,
            ".github/actions/canon",
            stubs={"mise/config.toml": "", "mise/mise.lock": ""},
        )
        self.script = self.root / ".github" / "actions" / "canon" / "python.sh"
        self.plant(config=VERSION, lock=VERSION)
        stubs = self.tmp / "stubs"
        store.plant(stubs / "mise", STUB)
        self.path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
        self.log = self.tmp / "mise.log"
        self.env_file = self.tmp / "github-env"
        self.env_file.write_text("")
        self.workspace = self.tmp / "work"
        self.runner_temp = self.tmp / "runner-temp"
        self.runner_temp.mkdir()
        self.where = self.tmp / "installs" / "python" / VERSION
        self.where.mkdir(parents=True)
        # At the install's top, where Windows has it, and no `bin/`.
        self.python = self.where / "python"
        self.python.symlink_to(sys.executable)

    def plant(self, *, config: str | None, lock: str) -> None:
        """Write the tree's belt config and lock, pinning the given versions."""
        pin = f'python = "{config}"\n' if config is not None else ""
        (self.root / "mise" / "config.toml").write_text(
            f'[tools]\n"aqua:astral-sh/uv" = "0.13.7"\n{pin}'
        )
        (self.root / "mise" / "mise.lock").write_text(
            '[[tools."aqua:astral-sh/uv"]]\nversion = "0.13.7"\n\n'
            f'[[tools.python]]\nversion = "{lock}"\nbackend = "core:python"\n',
        )

    def install(
        self, *, status: int = 0, workspace: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the planted script as the action does.

        Returns:
            The run.

        """
        return subprocess.run(
            ["bash", str(self.script)],
            env=self.make_env(
                PATH=self.path,
                HOME=str(self.tmp),
                GITHUB_ENV=str(self.env_file),
                GITHUB_WORKSPACE=(
                    str(self.workspace) if workspace is None else workspace
                ),
                RUNNER_TEMP=str(self.runner_temp),
                STUB_LOG=str(self.log),
                STUB_INSTALL=str(status),
                STUB_WHERE=str(self.where),
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self) -> str:
        """Read the stub's log.

        Returns:
            Every call, or "" when mise was never run.

        """
        return self.log.read_text() if self.log.exists() else ""


@pytest.fixture
def install_the_belts_python(
    tmp_path: Path,
    canon: repo_support.Canon,
    env: support.Env,
    store: standins.Store,
) -> InstallTheBeltsPython:
    """Give each row its own InstallTheBeltsPython.

    Returns:
        The row's InstallTheBeltsPython.

    """
    return InstallTheBeltsPython(tmp_path, canon=canon, env=env, store=store)


def test_the_interpreter_is_the_path_the_installed_python_reports(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """Locked, from the belt's config, out of the caller's tree (#3303)."""
    done = install_the_belts_python.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.stdout
        == f"the belt's python {VERSION}: {install_the_belts_python.python}\n"
    )
    assert install_the_belts_python.env_file.read_text() == (
        f"ORG_PYTHON={install_the_belts_python.python}\n"
        f"ORG_CANON_DIR={install_the_belts_python.workspace / '.org-canon'}\n"
    )
    work = install_the_belts_python.runner_temp / "org-python"
    call = (
        f"cwd: {work / 'cwd'}\n"
        "MISE_LOCKED=1\n"
        "MISE_GLOBAL_CONFIG_FILE="
        f"{install_the_belts_python.root / 'mise' / 'config.toml'}\n"
        f"MISE_TRUSTED_CONFIG_PATHS={install_the_belts_python.root}\n"
        f"MISE_DATA_DIR={work / 'data'}\n"
    )
    assert (
        install_the_belts_python.calls()
        == f"args: install python\n{call}args: exec python@{VERSION} -- python -I"
        f" -c import sys; sys.stdout.write(sys.executable)\n{call}"
    )


# The belt starts one way in a workflow as in a task (#2191):
# `"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" <command>`, so the step
# that exports the one name exports the other, the workspace's link.
def test_the_canon_tree_is_exported_beside_the_interpreter(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """ORG_CANON_DIR is the workspace's `.org-canon`, the action's path."""
    done = install_the_belts_python.install()
    assert done.returncode == 0, done.stdout + done.stderr
    exported = install_the_belts_python.env_file.read_text().splitlines()
    assert f"ORG_CANON_DIR={install_the_belts_python.workspace}/.org-canon" in exported


def test_no_workspace_exports_nothing(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """An unset GITHUB_WORKSPACE is refused before mise is run."""
    done = install_the_belts_python.install(workspace="")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "GITHUB_WORKSPACE" in done.stderr
    assert not install_the_belts_python.calls()
    assert not install_the_belts_python.env_file.read_text()


def test_a_failed_install_is_red_by_name(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """Nothing is exported, and the message names the version and lock."""
    done = install_the_belts_python.install(status=1)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"::error::python.sh: mise could not install python {VERSION}"
        f" from {install_the_belts_python.root / 'mise' / 'mise.lock'}\n"
    )
    assert not install_the_belts_python.env_file.read_text()


def test_a_lock_without_the_version_is_red_by_name(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """The config pins a version the lock does not hold: mise never runs."""
    install_the_belts_python.plant(config=VERSION, lock="3.15.1")
    done = install_the_belts_python.install()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        "::error::python.sh: "
        f"{install_the_belts_python.root / 'mise' / 'mise.lock'} does"
        f" not hold python {VERSION} (it holds '3.15.1'), so the install"
        " cannot be checked\n"
    )
    assert not install_the_belts_python.calls()
    assert not install_the_belts_python.env_file.read_text()


def test_a_config_without_a_python_pin_is_red_by_name(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """No pin: nothing to install, and nothing is guessed."""
    install_the_belts_python.plant(config=None, lock=VERSION)
    done = install_the_belts_python.install()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"::error::python.sh: {install_the_belts_python.root / 'mise' / 'config.toml'}"
        " does not pin exactly one python version\n"
    )
    assert not install_the_belts_python.calls()


def test_an_install_with_no_interpreter_is_red_by_name(
    install_the_belts_python: InstallTheBeltsPython,
) -> None:
    """The install holds no Python to ask."""
    install_the_belts_python.python.unlink()
    done = install_the_belts_python.install()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.endswith(
        f"::error::python.sh: mise installed python {VERSION} but cannot run it\n"
    )
    assert not install_the_belts_python.env_file.read_text()


def test_a_reported_path_that_is_no_interpreter_is_red_by_name(
    install_the_belts_python: InstallTheBeltsPython, store: standins.Store
) -> None:
    """The installed Python answers, and nothing executable is there."""
    store.plant(install_the_belts_python.python, "#!/bin/sh\nprintf /nowhere/python\n")
    done = install_the_belts_python.install()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        "::error::python.sh: /nowhere/python is not an executable interpreter\n"
    )
    assert not install_the_belts_python.env_file.read_text()


@pytest.mark.usefixtures("install_the_belts_python")
def test_the_shipped_pin_is_in_the_shipped_lock() -> None:
    """The real belt: the script's own two checks pass on it."""
    config = (CANON / "mise" / "config.toml").read_text()
    lock = (CANON / "mise" / "mise.lock").read_text()
    pins = [ln for ln in config.splitlines() if ln.startswith('python = "')]
    assert len(pins) == 1, pins
    version = pins[0].split('"')[1]
    assert f'[[tools.python]]\nversion = "{version}"\n' in lock


def starters(root: pathlib.Path = CANON) -> list[pathlib.Path]:
    """Name every tracked shell script that starts a helper as ORG_PYTHON.

    `root` is the tree read: the canon's, unless a row plants one.

    Returns:
        Their paths, sorted.

    """
    paths = [root / p for p in repo_support.tracked(root, "*.sh")]
    return sorted(p for p in paths if starts_helpers(p.read_text()))


def starts_helpers(text: str) -> bool:
    """Say whether a script's code, not its comments, names ORG_PYTHON.

    Returns:
        True when a line that is not a comment carries `"${ORG_PYTHON}"`.

    """
    return any(
        '"${ORG_PYTHON}"' in ln
        for ln in text.splitlines()
        if not ln.lstrip().startswith("#")
    )


def run_without(
    argv: list[str], value: str | None, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run `argv` in an empty directory, ORG_PYTHON absent or `value`.

    Returns:
        The run.

    """
    with tempfile.TemporaryDirectory() as tmp:
        environ = env(tmp)
        # The row decides ORG_PYTHON: unset, or the value it names.
        environ.pop("ORG_PYTHON", None)
        if value is not None:
            environ["ORG_PYTHON"] = value
        return subprocess.run(
            argv,
            cwd=tmp,
            env=environ,
            capture_output=True,
            text=True,
            timeout=60,
        )


# A script that starts a helper names ORG_PYTHON when it is missing.
def test_the_scripts_are_found(tmp_path: Path, env: support.Env) -> None:
    """Not vacuous: a planted tree's starter is found, and only it.

    Of three tracked scripts, one starts "${ORG_PYTHON}" in its code,
    one names it only in a comment, and one does not name it.
    """
    scripts = {
        "starts.sh": '#!/usr/bin/env bash\n"${ORG_PYTHON}" -I . run\n',
        "comment.sh": '#!/usr/bin/env bash\n# "${ORG_PYTHON}" -I . run\necho\n',
        "plain.sh": "#!/usr/bin/env bash\necho plain\n",
    }
    for name, text in scripts.items():
        (tmp_path / name).write_text(text)
    for argv in (["init", "-q"], ["add", "--", *scripts]):
        subprocess.run(
            ["git", *argv], cwd=tmp_path, env=env(), check=True, capture_output=True
        )
    assert starters(tmp_path) == [tmp_path / "starts.sh"]


def test_every_script_refuses_an_unset_or_empty_org_python(env: support.Env) -> None:
    """Run each one: red, with ORG_PYTHON named, before anything else."""
    for script in starters():
        for value in (None, ""):
            done = run_without(["bash", str(script)], value, env=env)
            assert done.returncode != 0, done.stdout
            assert REFUSAL in done.stderr
            assert not done.stdout
