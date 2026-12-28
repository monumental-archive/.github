"""toolbelt_lock's helpers, shared by both suites (#2706).

tests/unit/test_toolbelt_lock.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

TASK = "lint:toolbelt-lock"
# Two tools whose backends lock no download, so that a lock entry is a
# version alone and mise asks nothing more of it.
CONFIG = """\
[tools]
"cargo:cargo-mutants" = "27.1.0"
rust = [
  { version = "1.97.1", components = "clippy" },
  "nightly-2026-11-01",
]
"""
LOCK = """\
[[tools."cargo:cargo-mutants"]]
version = "27.1.0"
backend = "cargo:cargo-mutants"

[[tools."rust"]]
version = "1.97.1"
backend = "core:rust"

[tools."rust".options]
components = "clippy"

[[tools."rust"]]
version = "nightly-2026-11-01"
backend = "core:rust"
"""


def mise_env(home: Path) -> dict[str, str]:
    """Name what the real mise needs on a planted tree, all of it in `home`.

    Returns:
        The variables: every config trusted, and nothing of this machine's.

    """
    return {
        "MISE_CACHE_DIR": str(home / "cache"),
        "MISE_CONFIG_DIR": str(home / "config"),
        "MISE_DATA_DIR": str(home / "data"),
        "MISE_STATE_DIR": str(home / "state"),
        "MISE_TRUSTED_CONFIG_PATHS": "/",
    }
