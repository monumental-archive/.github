"""plpgsql_coverage's helpers, shared by both suites (#2706).

tests/unit/test_plpgsql_coverage.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import os
from typing import TYPE_CHECKING

from belt import launcher
from belt import plpgsql_coverage as pc

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


# The task that runs the helper, whose name its findings carry (#1934).
TASK = "leg"


def as_the_child(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], cwd: Path
) -> None:
    """Give the helper's in-process call the environment a child had (#1711).

    The environment a script row handed the child is this process's for
    the call, cleared and set, so the helper starts the stub psql it
    finds on that PATH, as the child did.
    """
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(cwd)


def totals(reports: Path) -> int:
    """Total the reports as the leg does, ended as the launcher ends it.

    Returns:
        The command's status; a refusal's words written (#2675).

    """
    return launcher.ended(lambda: pc.main(["totals", "leg", str(reports)]))
