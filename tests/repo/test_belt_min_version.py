"""Table tests for the belt's `min_version` (#2414).

The belt's mise/include/base.toml states the mise that may read it, equal
to the one the gate's workflows install, so an older mise is refused by
mise itself before it rewrites a tracked lock. Two things hold that:

- mise reads the line from an included file and refuses by name: a row
  runs the real mise in a repository that includes a belt whose line is
  above it, and one in a repository that includes the canon's own.
- the line is the gate's version, the mise-action `version:` of the canon
  action, which installs it in every job of the gate's (#3550): a row
  compares the canon's two files, and a row planting a different value
  shows the comparison tells them apart.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from belt import decoded
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

CONFIG = repo_support.MISE / "include" / "base.toml"
ACTION = repo_support.CANON / ".github" / "actions" / "canon" / "action.yml"
STEP = re.compile(r"uses: jdx/mise-action@")
PIN = re.compile(r"^[ \t\r\f\v]+version:")


def min_version(config: Path) -> str:
    """Read a belt config's `min_version`.

    Returns:
        Its value.

    """
    loaded = decoded.load_toml(config.read_bytes())
    return decoded.as_str(loaded["min_version"], "min_version")


def gate_version() -> str:
    """Read the mise the gate installs.

    Returns:
        The second word of the canon action's first `version:` line after
        its mise-action step.

    Raises:
        AssertionError: the action pins no mise-action version.

    """
    seen = False
    for line in ACTION.read_text().splitlines():
        seen = seen or STEP.search(line) is not None
        if seen and PIN.search(line):
            return line.split()[1]
    raise AssertionError(f"no mise-action version pin in {ACTION}")


def running() -> str:
    """Read the running mise's version.

    Returns:
        The first word of `mise --version`.

    """
    done = subprocess.run(
        ["mise", "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return done.stdout.split()[0]


def mise_env(tmp_path: Path, env: support.Env, belt_dir: Path) -> tuple[int, str]:
    """Run the real mise in a repository that includes the belt in `belt_dir`.

    Returns:
        `mise env --json`'s status and stderr.

    """
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "mise.toml").write_text(repo_support.delivered(belt=belt_dir))
    home = tmp_path / "home"
    home.mkdir()
    done = subprocess.run(
        ["mise", "env", "--json"],
        cwd=repo,
        env=repo_support.mise_env(
            tmp_path,
            env=env,
            HOME=str(home),
            MISE_DATA_DIR=str(tmp_path / "mise-data"),
            MISE_CACHE_DIR=str(tmp_path / "mise-cache"),
            MISE_STATE_DIR=str(tmp_path / "mise-state"),
        ),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done.returncode, done.stderr


def stated(tmp_path: Path, belt: repo_support.Belt, version: str) -> Path:
    """Plant the belt with another `min_version`.

    Returns:
        The planted `mise/` directory.

    """
    text = CONFIG.read_text()
    line = f'min_version = "{min_version(CONFIG)}"\n'
    assert text.count(line) == 1
    stub = text.replace(line, f'min_version = "{version}"\n')
    return belt(tmp_path / "tree", stubs={"include/base.toml": stub})


def test_a_min_version_above_this_mise_is_refused(
    tmp_path: Path, env: support.Env, belt: repo_support.Belt
) -> None:
    """An included `min_version` above the running mise: refused, by name."""
    have = running()
    above = f"{int(have.split('.', 1)[0]) + 1}.1.0"
    status, err = mise_env(tmp_path, env, stated(tmp_path, belt, above))
    assert status != 0
    assert f"mise version {above} is required, but you are using {have}\n" in err
    assert "Run `mise self-update` to update mise\n" in err


def test_the_belt_as_it_is_loads(tmp_path: Path, env: support.Env) -> None:
    """The canon's own line, which the running mise meets: mise runs."""
    assert mise_env(tmp_path, env, repo_support.MISE) == (0, "")


def test_the_delivered_min_version_is_the_gates() -> None:
    """The belt's `min_version` is the version the gate's jobs install."""
    assert min_version(CONFIG) == gate_version()


def test_a_different_min_version_is_told_apart(
    tmp_path: Path, belt: repo_support.Belt
) -> None:
    """A planted belt whose `min_version` is not the gate's differs from it."""
    planted = stated(tmp_path, belt, "2026.1.1")
    assert min_version(planted / "include" / "base.toml") != gate_version()
