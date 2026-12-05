"""Table tests for the belt's `min_version` (#2414).

The belt's mise/config.toml states the mise that may read it, equal to
the one the gate's workflows install, so an older mise is refused by
mise itself before it rewrites a tracked lock. Two things hold that:

- mise reads the line from a config beside the delivered belt and
  refuses by name: a row runs the real mise in a clone linked to the
  canon's own config.toml, once with a scratch `min_version` above it
  planted beside the link and once without.
- the line is the gate's version, as belt/belt_current.py reads it out
  of ci.yml: a row compares the canon's two files, and a row planting a
  different value shows the comparison tells them apart.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from belt import belt_current, decoded
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = support.CANON / "mise" / "config.toml"
CI = support.CANON / ".github" / "workflows" / "ci.yml"


def min_version(config: Path) -> str:
    """Read a belt config's `min_version`.

    Returns:
        Its value.

    """
    loaded = decoded.load_toml(config.read_text(encoding="utf-8"))
    return decoded.as_str(loaded["min_version"], "min_version")


def gate_version() -> str:
    """Read the mise the gate installs, as lint:belt-current does.

    Returns:
        ci.yml's first mise-action `version:`.

    """
    return belt_current.wanted(CI.read_text(encoding="utf-8"))


def mise_env(
    tmp_path: Path, env: support.Env, belt: support.Belt, scratch: str | None
) -> tuple[int, str]:
    """Run the real mise in a clone linked to a planted canon belt.

    `scratch`, when given, is a config planted beside the link, as a
    repository's own conf.d file sits beside the hook's.

    Returns:
        `mise env --json`'s status and stderr.

    """
    repo = tmp_path / "repo"
    conf = repo / ".config" / "mise" / "conf.d"
    conf.mkdir(parents=True)
    (conf / "belt.toml").symlink_to(belt(tmp_path / "tree") / "config.toml")
    if scratch is not None:
        (conf / "scratch.toml").write_text(scratch, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    environ = env(
        home,
        MISE_CONFIG_DIR=str(home / ".config" / "mise"),
        MISE_DATA_DIR=str(tmp_path / "mise-data"),
        MISE_CACHE_DIR=str(tmp_path / "mise-cache"),
        MISE_STATE_DIR=str(tmp_path / "mise-state"),
        MISE_TRUSTED_CONFIG_PATHS=str(tmp_path),
        MISE_CEILING_PATHS=str(tmp_path),
        MISE_OFFLINE="1",
        MISE_YES="1",
    )
    done = subprocess.run(
        [support.tool("mise"), "env", "--json"],
        cwd=repo,
        env=environ,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    return done.returncode, done.stderr


def test_a_min_version_above_this_mise_is_refused(
    tmp_path: Path, env: support.Env, belt: support.Belt
) -> None:
    """A scratch `min_version` above the running mise: mise refuses, by name."""
    have = belt_current.running()
    above = f"{int(have.split('.', 1)[0]) + 1}.1.0"
    status, err = mise_env(tmp_path, env, belt, f'min_version = "{above}"\n')
    assert status != 0
    assert err.splitlines()[:2] == [
        f"mise ERROR mise version {above} is required, but you are using {have}",
        "Run `mise self-update` to update mise",
    ]


def test_without_the_scratch_line_the_belt_loads(
    tmp_path: Path, env: support.Env, belt: support.Belt
) -> None:
    """The delivered belt alone, its own `min_version` the gate's: mise runs."""
    status, err = mise_env(tmp_path, env, belt, None)
    assert (status, err) == (0, "")


def test_the_delivered_min_version_is_the_gates() -> None:
    """The belt's `min_version` is the version ci.yml installs."""
    assert min_version(CONFIG) == gate_version()


def test_a_different_min_version_is_told_apart(
    tmp_path: Path, belt: support.Belt
) -> None:
    """A planted belt whose `min_version` is not the gate's differs from it."""
    gate = gate_version()
    text = CONFIG.read_text(encoding="utf-8")
    line = f'min_version = "{gate}"\n'
    assert text.count(line) == 1
    stub = text.replace(line, 'min_version = "2026.1.1"\n')
    planted = belt(tmp_path / "tree", stubs={"config.toml": stub})
    assert min_version(planted / "config.toml") != gate
