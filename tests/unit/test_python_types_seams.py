"""Tests for python_types_seams.py, the seams a file holds (#1604).

The rows call `findings` in this process on one planted file.
"""

from typing import TYPE_CHECKING

import pytest

from belt import python_types_seams

if TYPE_CHECKING:
    from pathlib import Path


def test_a_file_that_is_not_utf8_is_named_with_the_reader_s_reason(
    tmp_path: Path,
) -> None:
    """Line 0, and decoded's own words for the byte that did not decode."""
    path = tmp_path / "a.py"
    path.write_bytes(b"X = 1\n# \xff\n")
    assert python_types_seams.findings(path) == [
        (0, "not UTF-8: byte 8 cannot be decoded")
    ]


@pytest.mark.parametrize(
    ("deep", "error"),
    [
        pytest.param("-" * 20_000 + "1", "MemoryError", id="parser"),
        pytest.param("x = a" + ".a" * 400_000, "RecursionError", id="tree"),
    ],
)
def test_a_file_nested_past_the_parser_cannot_be_read(
    deep: str, error: str, tmp_path: Path
) -> None:
    """Neither stack's end is a `SyntaxError` (#3658)."""
    path = tmp_path / "a.py"
    path.write_text(f"{deep}\n")
    assert python_types_seams.findings(path) == [(0, f"cannot be read: {error}")]


def test_a_file_that_cannot_be_read_is_named_with_the_error_s_kind(
    tmp_path: Path,
) -> None:
    """Line 0, and the system's own kind of error (#3712)."""
    assert python_types_seams.findings(tmp_path / "gone.py") == [
        (0, "cannot be read: FileNotFoundError")
    ]
