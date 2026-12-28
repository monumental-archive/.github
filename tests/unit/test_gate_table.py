"""Table tests for the reader of the hosted images (#3381).

The planted table read whole, and each refusal by its words.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_table

if TYPE_CHECKING:
    from pathlib import Path

# Planted labels, never the delivered table's (#2940).
IMAGES = """
[shards.images]
linux-x64 = "an-x64-image"
linux-arm64 = "an-arm-image"
"""


def test_the_images_read_in_the_tables_order(tmp_path: Path) -> None:
    """Each platform and its label, as written."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(IMAGES)
    assert [*gate_table.images(path).items()] == [
        ("linux-x64", "an-x64-image"),
        ("linux-arm64", "an-arm-image"),
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("shards = 1\n", "shards is not an object"),
        ("[shards]\nlint = 2\n", "shards.images is not an object"),
        (
            IMAGES.replace('"an-arm-image"', "26"),
            "shards.images.linux-arm64 is not a string",
        ),
        (
            IMAGES.replace("an-arm-image", ""),
            "shards.images.linux-arm64 names no image",
        ),
    ],
    ids=["shards", "no images", "a label that is no string", "no image"],
)
def test_each_wrong_shape_is_refused_by_name(
    text: str, error: str, tmp_path: Path
) -> None:
    """The refusal names the table, or the platform."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(text)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_table.images(path)
    assert str(caught.value) == error


def test_a_file_that_does_not_decode_carries_its_path(tmp_path: Path) -> None:
    """The refusal's subject is the file (#3116)."""
    path = tmp_path / "gate-shards.toml"
    path.write_text("[shards")
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_table.images(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )
