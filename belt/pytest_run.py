"""The arguments every pytest run the belt makes carries (#2401).

One list, taken by each of the belt's pytest runs: a repository's
`test` through `measured` (appended after the command's own, so the
belt's `-c` is the one pytest reads whatever the command names; pytest
reads the last), a shard's collection listing (shard_runner.py) and the
properties (belt/testing/property_runner.py).

- `-c`: the belt's one pytest configuration, `mise/pytest.toml`,
  delivered (#2177), so pytest reads no other config file;
- `--rootdir`: the working directory, the repository's top, so every
  test is named from there;
- `-o pythonpath=`: the tree the belt package sits in, the one the
  belt is started as (`-I "${ORG_CANON_DIR:?}"`, #2743), so a
  repository's test file imports the belt's typed helpers with one line
  (`from belt.testing.typed_pytest import fixture`). pytest puts it at
  the HEAD of the path, which is why mutmut's run takes the config and
  not this list: there the tree goes to the end of the path instead,
  behind the mutated copy (mutants_python.py's bootstrap).
"""

from pathlib import Path

from belt.tree import MISE, ROOT

# The belt's one pytest configuration, delivered (#2177).
CONFIG = MISE / "pytest.toml"


def arguments() -> list[str]:
    """Name the configuration, the root and the tree, as pytest's options.

    Returns:
        `-c <config> --rootdir <working directory> -o pythonpath=<tree>`.

    """
    return [
        *("-c", str(CONFIG)),
        *("--rootdir", str(Path.cwd())),
        *("-o", f"pythonpath={ROOT}"),
    ]
