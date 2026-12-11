"""The canon's own scaffold stub resolves with tsc (#2133, #2191).

The canon tracks `scaffold/tsconfig.json` alone, so its `include`
matches nothing, and it must still resolve. The resolver's other rows
are tests/unit/test_tsconfig.py's.
"""

from typing import TYPE_CHECKING

from belt import tsconfig
from tests.repo import support as repo_support
from tests.unit.test_tsconfig import STRICT, options

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

SCAFFOLD = repo_support.CANON / "scaffold" / "tsconfig.json"


def test_the_scaffold_stub_resolves_with_no_source_beside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The canon tracks the stub alone; its `include` matches nothing."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tsconfig.json").write_bytes(SCAFFOLD.read_bytes())
    assert options(tsconfig.resolve("tsconfig.json"))["strict"] == STRICT
