"""What a search's record is read over, shared by two suites (#3926).

`tests/unit/test_property_runner.py` reads a record over a database the row
writes, `tests/fuzzer/test_real_fuzzer.py` over one the real fuzzer left, and
`tests/unit/test_property_profiles.py` over one in memory. The fixtures they
share, `storage` and `plugin`, are tests/conftest.py's.
"""

from __future__ import annotations

import subprocess
import types
from pathlib import Path
from typing import TYPE_CHECKING

from belt.testing import property_runner

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

PLANTED = Path("prop_planted.py")
# One failing property twice: Hypothesis's own run keys the plain one
# otherwise than the fuzzer does, and the parametrized one the same.
FAILING = """\
import pytest
from hypothesis import given, strategies as st


@given(st.integers())
def test_plain(n):
    assert n < 1000


@pytest.mark.parametrize("top", [1000])
@given(n=st.integers())
def test_parametrized(n, top):
    assert n < top
"""
FAILED = (
    "the search found an input that fails it — commit it as an @example row with"
    " its fix:"
)


def in_this_process(
    monkeypatch: pytest.MonkeyPatch, record: Callable[[list[str]], None]
) -> None:
    """Stand in for the process that reads a search's record."""

    def here(argv: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        record(argv[4:])
        return subprocess.CompletedProcess(argv, 0, b"")

    own = types.SimpleNamespace(run=here, PIPE=None, STDOUT=None)
    monkeypatch.setattr(property_runner, "subprocess", own)


def account(
    representation: str, reason: str = "AssertionError", traceback: str | None = None
) -> dict[str, object]:
    """Write what HypoFuzz saves of a failing input beside its choices.

    Returns:
        The observation's fields.

    """
    return {
        "type": "test_case",
        "status": "failed",
        "status_reason": reason,
        "representation": representation,
        "arguments": {},
        "how_generated": "",
        "features": {},
        "timing": {},
        "metadata": {
            "traceback": traceback,
            "reproduction_decorator": None,
            "predicates": {},
            "backend": {},
            "sys_argv": [],
            "os_getpid": 0,
            "imported_at": 0.0,
            "data_status": 3,
        },
        "property": "",
        "run_start": 0.0,
        "stability": None,
    }
