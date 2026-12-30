"""Table tests for belt/property_seed.py, the one reader of a seed (#3774).

A row for each answer: the number given, a drawn one, and the refusal's
words and status. The rows over each audit that reads a seed are its own
module's; the properties are `prop_property_seed.py`'s.
"""

import random

import pytest

from belt import findings, property_seed

BOUND = 2**31


@pytest.mark.parametrize(
    ("given", "seed"),
    [
        ("0", 0),
        ("7", 7),
        ("2147483647", 2**31 - 1),
        ("007", 7),
        ("0" * 5000 + "7", 7),
        ("0" * 5000, 0),
    ],
    ids=["zero", "digit", "last", "padded", "long padding", "long zero"],
)
def test_a_number_below_the_bound_is_the_seed(given: str, seed: int) -> None:
    """Read whole, zeros before it aside, however many (#3774)."""
    assert property_seed.read({"ORG_PROPERTY_SEED": given}, BOUND) == seed


@pytest.mark.parametrize(
    "environ", [{}, {"ORG_PROPERTY_SEED": ""}], ids=["unset", "empty"]
)
def test_with_no_seed_given_one_is_drawn_below_the_bound(
    environ: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset or empty: `random.randrange`'s own answer for the bound."""
    asked: list[int] = []

    def drawn(bound: int) -> int:
        asked.append(bound)
        return 42

    monkeypatch.setattr(random, "randrange", drawn)
    assert property_seed.read(environ, BOUND) == 42
    assert asked == [BOUND]


@pytest.mark.parametrize(
    "given",
    [
        "seven",
        "-7",
        "7 7",
        "0x1F",
        "\u0667",
        "²",
        "2147483648",
        "9999999999",
        "9" * 5000,
    ],
    ids=[
        "word",
        "sign",
        "space",
        "hex",
        "script",
        "superscript",
        "bound",
        "above",
        "long",
    ],
)
def test_any_other_value_is_a_usage_error(given: str) -> None:
    """The variable, the range and the value named, at status 2."""
    with pytest.raises(findings.RefusedError) as refused:
        property_seed.read({"ORG_PROPERTY_SEED": given}, BOUND)
    got = refused.value
    assert (str(got), got.status) == (
        f"ORG_PROPERTY_SEED must be an integer from 0 to 2147483647, got '{given}'",
        2,
    )


def test_a_line_end_after_a_number_is_refused_on_one_line() -> None:
    """A number with one is no number, and the finding shows it as written."""
    with pytest.raises(findings.RefusedError) as refused:
        property_seed.read({"ORG_PROPERTY_SEED": "7\n"}, BOUND)
    assert str(refused.value) == (
        "ORG_PROPERTY_SEED must be an integer from 0 to 2147483647, got '7\\n'"
    )
