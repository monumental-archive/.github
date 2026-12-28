"""Table tests for the reader of mise/gate-shards.toml (#2160, #3381).

Every refusal on a planted table, and a planted table read whole.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_table

if TYPE_CHECKING:
    from pathlib import Path

# The defaults table's own refusals, on planted tables.
TABLE = """
[shards]
platforms = ["linux-x64"]
lint = 2
ceiling = 8

[shards.images]
linux-x64 = "an-x64-image"
linux-arm64 = "an-arm-image"

[shards.mutants]
rust = 1
go = 1
python = 1
typescript = 1

[shards.deep-tests]
python = 1
typescript = 1
"""


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        (
            "typescript = 1\n",
            "typescript = 1\nzig = 1\n",
            "shards.mutants: unknown ['zig']",
        ),
    ],
    ids=["an unknown language"],
)
def test_a_table_off_its_shape_is_refused(
    old: str, new: str, error: str, tmp_path: Path
) -> None:
    """Each malformed table is a refusal naming the field."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace(old, new, 1))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_table.load(path)
    assert str(caught.value) == error


def test_a_table_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """The canon's own table, named by its path (#3116)."""
    path = tmp_path / "gate-shards.toml"
    path.write_text("[shards")
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_table.load(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )


@pytest.mark.parametrize(
    "shards",
    ["lint = 9\nceiling = 8", "lint = 0\nceiling = 8", "lint = 2\nceiling = 300"],
    ids=["above the ceiling", "zero", "a ceiling past GitHub's"],
)
def test_a_count_outside_the_ceiling_is_refused(shards: str, tmp_path: Path) -> None:
    """Every count from 1 to the ceiling, the ceiling within the matrix."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace("lint = 2\nceiling = 8", shards))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_table.load(path)
    assert str(caught.value) == (
        "shards: every count from 1 to the ceiling, and the ceiling at most 256"
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("shards = 1\n", "shards is not an object"),
        (
            TABLE.replace('["linux-x64"]', '"linux-x64"'),
            "shards.platforms is not a list",
        ),
        (
            TABLE.replace('["linux-x64"]', "[1]"),
            "shards.platforms is not a string",
        ),
        (
            TABLE.replace("[shards.images]", "[x.images]"),
            "shards.images is not an object",
        ),
        (
            TABLE.replace('"an-arm-image"', "26"),
            "shards.images.linux-arm64 is not a string",
        ),
        (TABLE.replace("lint = 2", 'lint = "2"', 1), "shards.lint is not an integer"),
        (
            TABLE.replace("ceiling = 8", "ceiling = 8.0"),
            "shards.ceiling is not an integer",
        ),
        (
            TABLE.replace("[shards.mutants]", "[x.mutants]"),
            "shards.mutants is not an object",
        ),
        (
            TABLE.replace("rust = 1\ngo", "rust = true\ngo"),
            "shards.mutants.rust is not an integer",
        ),
    ],
    ids=[
        "shards",
        "shards.platforms",
        "a platform",
        "shards.images",
        "an image",
        "shards.lint",
        "shards.ceiling",
        "a language table",
        "a language's count",
    ],
)
def test_each_field_off_its_type_is_named(
    text: str, error: str, tmp_path: Path
) -> None:
    """A field of the wrong type is refused by its dotted name."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(text)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_table.load(path)
    assert str(caught.value) == error


def test_the_table_reads_whole(tmp_path: Path) -> None:
    """Counts as written.

    The lint count at the ceiling and the ceiling at GitHub's limit are
    both in bounds.
    """
    path = tmp_path / "gate-shards.toml"
    path.write_text(TABLE.replace("lint = 2\nceiling = 8", "lint = 256\nceiling = 256"))
    want = gate_table.Costs(
        platforms=["linux-x64"],
        images={"linux-x64": "an-x64-image", "linux-arm64": "an-arm-image"},
        lint_shards=256,
        ceiling=256,
        languages={
            "mutants": {"rust": 1, "go": 1, "python": 1, "typescript": 1},
            "deep-tests": {"python": 1, "typescript": 1},
        },
    )
    assert gate_table.load(path) == want
