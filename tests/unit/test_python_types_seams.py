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


@pytest.mark.parametrize(
    "above",
    [
        pytest.param(b"import typing\nA = 1\rB = 2\n", id="alone"),
        pytest.param(b"import typing\nA = 1\r\r\n", id="before a CRLF"),
    ],
)
def test_a_name_below_a_lone_carriage_return_is_on_gits_line(
    above: bytes, tmp_path: Path
) -> None:
    """Python ends a line at one, and git does not (#3698)."""
    path = tmp_path / "a.py"
    path.write_bytes(above + b"X = typing.no_type_check\n")
    assert python_types_seams.findings(path) == [
        (3, "`no_type_check` skips type checking")
    ]


@pytest.mark.parametrize(
    ("first", "reason"),
    [
        pytest.param(
            b"a = 1\r# mypy: ignore-errors\n",
            "an inline `# mypy:` comment sets options for its file",
            id="inline config",
        ),
        pytest.param(
            b"# c\r# type: ignore\n", python_types_seams.IGNORED, id="type ignore"
        ),
    ],
)
def test_a_comment_after_a_lone_carriage_return_is_a_seam(
    first: bytes, reason: str, tmp_path: Path
) -> None:
    """Mypy reads one there and obeys it (#3834)."""
    path = tmp_path / "a.py"
    path.write_bytes(first + b'x: int = "s"\n')
    assert python_types_seams.findings(path) == [(1, reason)]


def test_a_file_that_cannot_be_read_is_named_with_the_error_s_kind(
    tmp_path: Path,
) -> None:
    """Line 0, and the system's own kind of error (#3712)."""
    assert python_types_seams.findings(tmp_path / "gone.py") == [
        (0, "cannot be read: FileNotFoundError")
    ]
