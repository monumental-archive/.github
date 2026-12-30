"""Rows for belt/pg_major.py, the one reader of a Postgres major's digits (#3666)."""

import pytest

from belt import decoded, pg_major


@pytest.mark.parametrize(
    ("text", "major"), [("18", 18), ("0", 0), ("018", 18), ("214748", 214_748)]
)
def test_a_major_is_its_digits(text: str, major: int) -> None:
    """214748 is the largest Postgres can give in `server_version_num`."""
    assert pg_major.major(text, "it") == major


@pytest.mark.parametrize(
    "text",
    [
        "",
        "lts",
        "-1",
        pytest.param("\u00b2", id="a superscript"),
        pytest.param("\u0663", id="a digit that is not ASCII"),
        pytest.param("214749", id="past the largest"),
        pytest.param("0000018", id="longer than the largest"),
        pytest.param("9" * 4301, id="more than int() takes"),
    ],
)
def test_what_is_no_major_is_refused_with_what_held_it(text: str) -> None:
    """In the words of the version or the feature, never a ValueError."""
    with pytest.raises(decoded.UndecodableError) as refused:
        pg_major.major(text, f"pg{text}")
    assert str(refused.value) == f"{f'pg{text}'!r} names no Postgres major"


@pytest.mark.parametrize(
    ("text", "is_one"),
    [
        ("18", True),
        ("", False),
        ("1a", False),
        ("\u0661\u0667", False),
        ("\u00b2", False),
    ],
)
def test_digits_are_ascii_and_nothing_else(text: str, *, is_one: bool) -> None:
    """`str.isdecimal` alone takes the digits of every script (#1555)."""
    assert pg_major.digits(text) is is_one


@pytest.mark.parametrize(
    ("version", "major"),
    [("18.7.0", 18), ("17", 17), ("100.1", 100), ("214748.1", 214_748)],
)
def test_a_versions_major_is_its_first_number(version: str, major: int) -> None:
    """The number before the first dot, or the whole of one with none."""
    assert pg_major.major_of(version) == major


@pytest.mark.parametrize(
    "version",
    [
        *("", "latest", ".7", "015.1", "0.1", "-18", "²", "214749.1"),
        pytest.param(f"{'9' * 4301}.1", id="more than int() takes"),
    ],
)
def test_a_version_with_no_major_is_refused(version: str) -> None:
    """No canonical number in front: named as written, never guessed."""
    with pytest.raises(decoded.UndecodableError) as refused:
        pg_major.major_of(version)
    assert str(refused.value) == f"{version!r} names no Postgres major"
