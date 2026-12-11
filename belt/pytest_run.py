"""The arguments every pytest run the belt makes carries (#2401).

One list, taken by each of the belt's pytest runs: a repository's
`test` through `measured` (appended after the command's own, so the
belt's `-c` is the one pytest reads whatever the command names; pytest
reads the last), a shard's collection listing (shard_runner.py) and the
properties (belt/testing/property_runner.py).

- `-c`: the belt's one pytest configuration, `mise/pytest.toml`,
  delivered (#2177), so pytest reads no other config file;
- `--rootdir`: the working directory, the repository's top, so every
  test is named from there.

Nothing of the belt's tree goes on pytest's path: a repository's tests
import pytest, Hypothesis and functools as those document, never the
belt (#2706). The property runner alone names the tree, for its own
plugin (belt/testing/property_runner.py).
"""

from pathlib import Path

from belt.tree import MISE

# The belt's one pytest configuration, delivered (#2177).
CONFIG = MISE / "pytest.toml"


def arguments() -> list[str]:
    """Name the configuration and the root, as pytest's options.

    Returns:
        `-c <config> --rootdir <working directory>`.

    """
    return [*("-c", str(CONFIG)), *("--rootdir", str(Path.cwd()))]
